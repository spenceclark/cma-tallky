# Outline: Tally on Claude Managed Agents

Working title: **Letting someone else run your agent**

The follow-up to *Rolling your own agent*. Same app (Tally, the bill splitter), same eval cases, built at the
other end of the scale from *Who runs your agent*: low code, the vendor's model, the vendor's machines.

Status: draft outline. Build done; numbers and checked facts are in `docs/findings.md`.

## The premise

The roll-your-own post owned all six planes: harness, sessions, memory, sandbox, inference, telemetry.
This one hands every plane to Anthropic and asks what's left for me to write, what it costs, and what I can
no longer do.

Rules for the build, so the comparison stays honest:

1. Same job: turn a message about shared spending into the fewest transfers that settle it, or ask when
   something that changes the numbers is missing.
2. Same 13 eval cases, scored by the same deterministic check (net balances match to the penny).
3. Config before code. Anything the platform can do, it does. I write code only where a product needs it
   (a backend that holds the key) or where the comparison needs it (the eval runner).
4. Count what I own: lines of config, lines of code, moving parts I deploy.

## Platform choice

- **Claude Managed Agents, cloud environment (fully hosted).** Anthropic runs the loop, the session store,
  the container where tools run, memory and the model. It's the closest inverse of Tally.
- **OpenAI Agents API as a sidebar, not a second build.** It's code-first, and OpenAI shut its low-code
  Agent Builder and Evals down on 30 Nov 2026. That's a short section about vendor risk.
- **Infrastructure as code:** `ant apply` only (agent, environment and skill as files, IDs in
  `claude-lock.json`). Anthropic's new Terraform provider is parked for a separate article
  (Terraform vs GitOps vs the rest).

## Sections

### 1. Why let someone else run it
- What the roll-your-own build cost: about 1,500 lines of Python, Docker, CI, a SQLite volume, a durable
  workflow engine, a tracing account.
- Who this end suits: a team without platform engineers, a prototype that needs to survive restarts on day
  one, a job where Claude-only and US storage are fine.

### 2. What the vendor runs
The six planes again, this time with the vendor's name in every row.

| Plane | Roll your own | Managed |
|---|---|---|
| Harness | Pydantic AI, three agents | Anthropic's loop, one agent config |
| Sessions | SQLite conversation store | Sessions, kept by Anthropic until deleted |
| Memory | Ledger in deps, DBOS journal | Session history; memory stores if needed |
| Sandbox | Monty, in-process | A Linux container per session |
| Inference | Any model via Pydantic AI | Claude only |
| Telemetry | Logfire | Console session viewer; OpenTelemetry export (Logfire is a listed destination) |

Figure: the inverse of the architecture diagram. My box shrinks to a thin backend; the vendor box holds
everything else, and the arrows show what crosses.

### 3. What's fixed
- Model: Claude only. The Haiku-grades-Sonnet split becomes "Claude grades Claude".
- Storage region and retention: US-only storage, transcripts kept until deleted. No change as of 6 Dec.
- Not eligible for zero data retention or HIPAA.
- Beta: shapes can change; the agent has a version, my code pins it.
- Billing: tokens plus session runtime at $0.08 per running hour; idle is free.

### 4. The build
- **Agent file** (`agents/tally/agent.md`): model, tools, system prompt. One agent replaces assistant,
  extractor and settler. Prompt adapted from Tally's three.
- **Environment** (`environment.yaml`): cloud container, networking locked down (no web, no packages
  unless the maths needs them).
- **Structured answers**: a custom tool (`submit_settlement` / `ask_questions`) whose input schema is the
  answer. The agent "calls" it; my client validates with the same Pydantic models and returns an error if
  the balances don't add up. Tally's output validators move from inside the harness to the client.
  CMA has no native output schema, and custom tool schemas aren't enforced (no `strict`).
- **Maths**: the agent writes and runs Python in its container instead of Monty. Bigger, less locked down,
  nothing to configure.
- **Thin backend**: a small client that creates a session per conversation, streams events and answers the
  custom tool calls. The browser can't hold the API key.
- **Session budget**: a hard dollar cap per session, the managed version of Tally's usage limits.

What each Tally part became:

| Tally part | Managed version |
|---|---|
| `models.py` (Pydantic) | Same models, used client-side to validate tool input |
| Three Pydantic AI agents | One agent file |
| Monty | The session container |
| Conversation store | Sessions |
| DBOS | Nothing: the loop isn't in my process |
| Logfire | Console session viewer, plus OTel export to the same Logfire project (one trace per turn; client-side validation needs its own spans) |
| pydantic-evals | Same dataset, task function calls a session |
| FastAPI + page | Thin client (CLI first; web page optional) |
| Docker + Actions | `ant apply` in CI |

### 5. Walkthrough with snippets and screenshots
- The agent file, in full (it's short).
- `ant apply --dry-run` plan output.
- A conversation in the Console session viewer: transcript, the Python the agent ran, cost per session.
- The client's custom-tool handler, showing a validator rejection and the agent's retry.
- Crash test: kill the client mid-turn, reconnect, the session carries on. Compare with the DBOS demo.

### 6. Evals
- Same 13 cases via pydantic-evals, with the task function swapped for a CMA session.
- Report: pass rate, cost per case (tokens + runtime), duration. Side by side with Tally's numbers.
- What the platform offers instead: outcomes (a grader per deliverable), not a regression suite. Evals stay
  my job.

### 7. Config as code: `ant apply`
- Files, plan, lock file, CI on push. One paragraph pointing at the Terraform provider as another route,
  without a demo.

### 8. What you can't do
- Export session history in a standard format.
- Store data in the EU.
- Swap the model or run offline.
- Read the vault's secrets back (write-only).
- Control the harness: context management, retries and tool loop behaviour are the vendor's.

### 9. The scorecard
| | Roll your own | Managed |
|---|---|---|
| Code I own | ~1,500 lines Python | **[measure]** |
| Config | pyproject, Dockerfile, workflow | **[measure]** |
| Time to first working version | **[estimate]** | **[measure]** |
| Eval pass rate (13 cases) | **[from Tally run]** | **[measure]** |
| Cost per conversation | **[from Tally run]** | **[measure]** |
| Survives a crash | With DBOS | By default |
| Model choice | Any | Claude |
| Where data lives | My volume + Anthropic + Logfire | Anthropic |

### 10. When to pick which
Short, concrete closing: the conditions under which each end wins. No recap.

## Investigations (before the build)

1. (Parked) Terraform provider: noted in findings for a later article.
2. Console: how much can be built and tested with no code at all.
3. Pricing: session runtime billing, idle time.
4. Telemetry: OTel trace destinations for sessions; can they point at Logfire. (Yes: set up and checked, see findings.)
5. Cloud container: preinstalled Python and packages, `packages` field, limits, idle timeout.
6. Data residency and retention: any change since 30 Nov 2026; `inference_geo` options.
7. Structured output: native output schema, or the custom-tool pattern.

## Repo layout (planned)

```
agents/tally/agent.md          agent config + system prompt (ant apply)
agents/tally/environment.yaml  cloud environment
skills/money/                  the penny-exact split, as a skill (Monty's money module, managed)
claude-lock.json               written by ant apply
src/tally_cma/models.py        copied from Tally: Ledger, Settlement, ...
src/tally_cma/client.py        session per conversation, custom tool handling
src/tally_cma/cli.py           chat in the terminal
src/tally_cma/evals.py         Tally's 13 cases, task = a CMA session
docs/outline.md                this file
docs/findings.md               investigation results and run numbers
```
