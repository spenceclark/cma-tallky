"""Chat with Tally in the terminal.

    tally-cma chat                 start a conversation
    tally-cma settle "message"     one message, print the structured answer
    tally-cma resume SESSION_ID    reconnect to a session mid-turn
    tally-cma eval                 run the 13 eval cases against the managed agent
"""

import argparse
import sys

import logfire

from tally_cma.client import Conversation, Turn


def _print(text: str) -> None:
    print(text, end="", flush=True)


def _summary(convo: Conversation, turn: Turn) -> None:
    print()
    if turn.rejections:
        print(f"[rejected and retried: {turn.rejections}]")
    u = convo.usage()
    print(
        f"[{turn.stop_reason} | sandbox: {turn.used_sandbox} | ${u.priced_usd():.4f} | "
        f"{u.input_tokens + u.cache_read_tokens + u.cache_write_tokens} in / {u.output_tokens} out | "
        f"{u.active_seconds:.0f}s running]"
    )
    print(f"[{convo.console_url}]")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    # Sends the client's spans when LOGFIRE_TOKEN is set. Point the platform's trace export at the same
    # project and each turn is one trace: client, SDK calls and the agent's own spans.
    logfire.configure(service_name="tally-cma", send_to_logfire="if-token-present", console=False)
    parser = argparse.ArgumentParser(prog="tally-cma")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("chat")
    settle = sub.add_parser("settle")
    settle.add_argument("message")
    resume = sub.add_parser("resume")
    resume.add_argument("session_id")
    sub.add_parser("eval")
    args = parser.parse_args()

    if args.command == "eval":
        from tally_cma.evals import main as run_evals

        run_evals()
    elif args.command == "settle":
        convo = Conversation.start(title="tally-cma settle")
        print(f"[session {convo.session_id}]", flush=True)
        turn = convo.send(args.message, on_text=_print)
        _summary(convo, turn)
        if turn.output is not None:
            print(turn.output.model_dump_json(indent=2))
    elif args.command == "resume":
        convo = Conversation(args.session_id)
        turn = convo.resume()  # the whole turn's reply, including text from before the crash
        print(turn.reply, end="")
        _summary(convo, turn)
    else:
        convo = Conversation.start(title="tally-cma chat")
        print(f"Session {convo.session_id}. Empty line to quit.")
        while (text := input("\n> ").strip()):
            turn = convo.send(text, on_text=_print)
            _summary(convo, turn)
