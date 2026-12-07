"""The thin client: one Managed Agents session per conversation.

Anthropic runs the loop, the container and the conversation history. This file does three things:

1. Creates a session for the agent and environment that `ant apply` made (IDs from claude-lock.json).
2. Sends the user's messages and streams the agent's replies.
3. Answers the agent's custom tool calls. Their inputs are structured answers, so this is where Tally's
   Pydantic models and output validators live now: a bad ledger or settlement goes back to the agent
   as the tool result, and the agent fixes it.

There is no conversation store. Everything here can be rebuilt from the session's event history, which
is how `Conversation.resume` picks up after the client dies mid-turn.
"""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
from opentelemetry import trace
from pydantic import ValidationError

from tally_cma.models import Ledger, NeedsClarification, Settlement

LOCK_FILE = Path(__file__).resolve().parents[2] / "claude-lock.json"
MAX_REJECTIONS = 3  # per tool per turn, like Tally's output retries
BUDGET_CENTS = "50"  # checked between model requests, so one in-flight request can take it slightly over

# One span per turn. The SDK sends its context as `traceparent` with every request, so the platform's
# spans for the turn (model requests, bash, the custom tool calls) nest under it, next to the validators.
tracer = trace.get_tracer("tally_cma")


def lock_ids() -> tuple[dict[str, Any], str]:
    """The agent (pinned to the version `ant apply` last made) and the environment ID."""
    resources = json.loads(LOCK_FILE.read_text())["resources"]
    agent = resources["./agents/tally/agent.md"]
    pinned = {"type": "agent", "id": agent["id"], "version": int(agent["version"])}
    return pinned, resources["./agents/tally/environment.yaml"]["id"]


@dataclass
class Turn:
    """What one user message produced."""

    reply: str = ""
    output: Settlement | NeedsClarification | None = None
    used_sandbox: bool = False
    rejections: list[str] = field(default_factory=list)
    stop_reason: str = ""


@dataclass
class Usage:
    cost_usd: Decimal  # the platform's list cost, rounded to the cent
    input_tokens: int  # uncached
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    active_seconds: float

    def priced_usd(self) -> Decimal:
        """Tokens at Sonnet 5.5 list prices plus session runtime at $0.08 an hour, unrounded."""
        per_m = Decimal(1_000_000)
        return (
            self.input_tokens * Decimal(2) / per_m
            + self.cache_read_tokens * Decimal("0.10") / per_m
            + self.cache_write_tokens * Decimal("2.50") / per_m
            + self.output_tokens * Decimal(10) / per_m
            + Decimal(str(self.active_seconds)) * Decimal("0.08") / 3600
        )


class Conversation:
    """A conversation with Tally, backed by one session."""

    def __init__(self, session_id: str, client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic()
        self.session_id = session_id
        self.ledger: Ledger | None = None
        self.output: Settlement | NeedsClarification | None = None
        self._user_texts: list[str] = []
        self._seen: set[str] = set()
        self._answered: set[str] = set()

    @classmethod
    def start(cls, title: str = "Tally", client: anthropic.Anthropic | None = None) -> "Conversation":
        client = client or anthropic.Anthropic()
        agent_id, environment_id = lock_ids()
        session = client.beta.sessions.create(
            agent=agent_id,
            environment_id=environment_id,
            title=title,
            budget={"type": "limit", "max_list_cost": {"amount": BUDGET_CENTS, "currency": "USD"}},
        )
        return cls(session.id, client)

    @property
    def console_url(self) -> str:
        workspace = json.loads(LOCK_FILE.read_text())["origin"]["workspace_id"]
        return f"https://platform.claude.com/workspaces/{workspace}/sessions/{self.session_id}"

    def send(self, text: str, on_text: Callable[[str], None] = lambda _: None) -> Turn:
        """Send a message and run the turn to the end, answering tool calls on the way."""
        self._user_texts.append(text)
        with (
            tracer.start_as_current_span("tally turn", attributes={"anthropic.session.id": self.session_id}),
            self.client.beta.sessions.events.stream(session_id=self.session_id) as stream,
        ):
            sent = self.client.beta.sessions.events.send(
                session_id=self.session_id,
                events=[{"type": "user.message", "content": [{"type": "text", "text": text}]}],
            )
            self._seen.update(e.id for e in getattr(sent, "data", []) or [])
            return self._drive(stream, on_text)

    def resume(self, on_text: Callable[[str], None] = lambda _: None) -> Turn:
        """Reconnect to a session mid-turn: rebuild state from its history, answer anything
        still waiting on us, then follow the live stream until the turn ends."""
        with (
            tracer.start_as_current_span("tally resume", attributes={"anthropic.session.id": self.session_id}),
            self.client.beta.sessions.events.stream(session_id=self.session_id) as stream,
        ):
            history = list(self.client.beta.sessions.events.list(session_id=self.session_id))
            turn = Turn()
            for event in history:  # first pass: what's already answered
                if event.type == "user.custom_tool_result":
                    self._answered.add(event.custom_tool_use_id)
            for event in history:
                self._seen.add(event.id)
                if event.type == "user.message":
                    self._user_texts.append(_text(event.content))
                    turn = Turn()  # a new turn starts with each user message
                self._handle(event, turn, on_text, replay=True)
            if self._turn_over(history):
                return turn
            return self._drive(stream, on_text, turn)

    def usage(self) -> Usage:
        u = self.client.beta.sessions.retrieve(self.session_id).usage
        writes = getattr(u, "cache_creation", None)
        return Usage(
            cost_usd=Decimal(u.list_cost.amount) / 100,
            input_tokens=u.input_tokens or 0,
            cache_read_tokens=u.cache_read_input_tokens or 0,
            cache_write_tokens=(getattr(writes, "ephemeral_5m_input_tokens", 0) or 0)
            + (getattr(writes, "ephemeral_1h_input_tokens", 0) or 0),
            output_tokens=u.output_tokens or 0,
            active_seconds=float(u.active_seconds or 0),
        )

    # The event loop

    def _drive(self, stream: Iterable[Any], on_text: Callable[[str], None], turn: Turn | None = None) -> Turn:
        turn = turn or Turn()
        for event in stream:
            if event.id not in self._seen:
                self._seen.add(event.id)
                self._handle(event, turn, on_text, replay=False)
            if event.type == "session.status_terminated":
                turn.stop_reason = "terminated"
                break
            if event.type == "session.status_idle" and event.stop_reason.type != "requires_action":
                turn.stop_reason = event.stop_reason.type
                break
        return turn

    def _handle(self, event: Any, turn: Turn, on_text: Callable[[str], None], *, replay: bool) -> None:
        if event.type == "agent.message":
            text = _text(event.content)
            turn.reply += text
            if not replay:
                on_text(text)
        elif event.type == "agent.tool_use" and event.name == "bash":
            turn.used_sandbox = True
        elif event.type == "agent.custom_tool_use":
            result = self._check(event.name, event.input, turn)
            if not replay or event.id not in self._answered:
                self.client.beta.sessions.events.send(
                    session_id=self.session_id,
                    events=[
                        {
                            "type": "user.custom_tool_result",
                            "custom_tool_use_id": event.id,
                            "content": [{"type": "text", "text": result}],
                        }
                    ],
                )
                self._answered.add(event.id)
        elif event.type == "session.error":
            turn.rejections.append(f"session error: {getattr(event, 'error', event)}")

    def _turn_over(self, history: list[Any]) -> bool:
        for event in reversed(history):
            if event.type == "session.status_idle":
                return event.stop_reason.type != "requires_action"
            if event.type == "session.status_terminated":
                return True
            if event.type.startswith(("agent.", "user.", "span.")):
                return False
        return False

    # Tally's validators, now on the client side

    def _check(self, name: str, data: dict[str, Any], turn: Turn) -> str:
        with tracer.start_as_current_span(f"validate {name}") as span:
            result = self._validate(name, data, turn)
            span.set_attribute("tally.result", result)
            return result

    def _validate(self, name: str, data: dict[str, Any], turn: Turn) -> str:
        if sum(r.startswith(name) for r in turn.rejections) >= MAX_REJECTIONS:
            return f"Rejected {MAX_REJECTIONS} times. Stop, and tell the user you couldn't settle this reliably."
        try:
            problem = {
                "record_ledger": self._record_ledger,
                "submit_settlement": self._submit_settlement,
                "ask_questions": self._ask_questions,
            }[name](data, turn)
        except ValidationError as e:
            problem = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        if problem:
            turn.rejections.append(f"{name}: {problem}")
            return f"Rejected: {problem}"
        return "Accepted."

    def _record_ledger(self, data: dict[str, Any], turn: Turn) -> str | None:
        ledger = Ledger.model_validate(data)
        allowed = allowed_amounts(" ".join(self._user_texts))
        for expense in ledger.expenses:
            if expense.amount not in allowed:
                return (
                    f"{expense.amount} isn't in the message. Record each amount as written, or as "
                    "quantity * unit price; never add separate amounts together."
                )
        self.ledger = ledger
        return None

    def _submit_settlement(self, data: dict[str, Any], turn: Turn) -> str | None:
        if self.ledger is None:
            return "No ledger recorded yet. Call record_ledger first."
        settlement = Settlement.model_validate(data)
        expected, actual = self.ledger.net_balances(), settlement.net_balances()
        if actual != expected:
            wrong = [
                f"{name} should be {expected.get(name, Decimal(0))} "
                f"but your transfers give {actual.get(name, Decimal(0))}"
                for name in sorted(expected.keys() | actual.keys())
                if expected.get(name, Decimal(0)) != actual.get(name, Decimal(0))
            ]
            return "Balances don't match the ledger: " + "; ".join(wrong)
        self.output = turn.output = settlement
        return None

    def _ask_questions(self, data: dict[str, Any], turn: Turn) -> str | None:
        self.ledger = None
        self.output = turn.output = NeedsClarification.model_validate(data)
        return None


def _text(content: Any) -> str:
    return "".join(block.text for block in content or [] if getattr(block, "type", "") == "text")


def allowed_amounts(text: str) -> set[Decimal]:
    """Amounts written in the text, plus quantity * price ('50 litres at £1.92' -> 96.00)."""
    numbers = {Decimal(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    return numbers | {(a * b).quantize(Decimal("0.01")) for a in numbers for b in numbers}
