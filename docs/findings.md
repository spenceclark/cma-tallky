# Findings

Checked 6 Dec 2026 against platform.claude.com docs, release notes and GitHub. Run numbers are added
below as the build produces them.

## Platform facts

### Console (low-code)
- The Console agent builder (beta) sets model, system prompt, MCP servers, the built-in toolset and
  skills, and shows the equivalent API request. A test runner starts a session and shows the event stream.
  (managed-agents/onboarding)
- Production still needs code: you copy the agent and environment IDs into the code that creates
  sessions. (The two bullets above are from the docs; everything below was checked in the Console.)
- **Checked in the Console (6 Dec):**
  - *Create* opens with "What do you want to build?": a free-text box ("Describe your agent") and 12
    templates (Deep researcher, Structured extractor, Field monitor, Support agent, Incident commander,
    Contract tracker, Sprint retro facilitator, Support-to-eng escalator, Data analyst, Bug hunter, Stock
    watchlist scanner, Video explainer maker), tagged Outcome-optimizing / Recurring / Dynamic workflow.
  - "Start from a blank agent" is a chat-driven builder: you describe the agent, the config takes shape,
    then four steps (create agent, configure environment, start session, integrate) and "Export as code".
  - An agent's page shows the config as a form (Rendered / Raw), with a version picker. It lists Tally's
    three custom tools with their definitions and has **"Add custom tool"**: the docs-only finding that the
    Console can't author custom tools was wrong. What the Console can't do is *answer* them; that still
    takes code.
  - Editing an `ant apply`-managed agent in the Console would make the next `ant apply` refuse to run
    (per the CLI docs), so pick one source of truth.
  - Observability tab per agent: sessions, error rate, tokens, turns, active time, tool usage, stop
    reasons, grouped by version. "Updated approximately every 3 hours": empty an hour after the runs.
  - Session viewer: transcript grouped by model request, tool calls with durations (the bash call that
    read SKILL.md, `record_ledger`, `write /tmp/s.py`, `bash python3 /tmp/s.py`, `submit_settlement`),
    cost chart against the $0.50 budget, token and cache totals. Screenshot:
    `docs/screenshots/console-session-viewer.jpg`.
  - **Builder test:** described Tally in one paragraph (no prompt engineering). In ~20s it drafted
    "Expense Splitter": Opus 5.5 at low effort, `auto` permissions, web tools off, and a 14-line prompt
    that covers asking, listing guesses, Decimal maths in bash, penny remainders and greedy settlement.
    Saved as `docs/console-builder-draft.yaml` (not created). Gaps against Tally: no structured output or
    custom tools, so nothing checks the answer; it asks before guessing where Tally guesses and lists the
    guess; "whole cents" (US wording); no ledger rules for shares, journeys or "each".
  - **Console session on the real Tally agent:** Create session dialog takes a title, environment,
    vaults, a budget and resources. Sent "Alice paid £10 for snacks for Alice, Bob and Cara." The agent
    read the skill, called `record_ledger`, and the viewer showed "Waiting for the result". Expanding the
    call shows its input; there is no way to answer a custom tool from the Console.
    (`docs/screenshots/console-waiting-for-custom-tool.jpg`)
  - **Hand-off:** `tally-cma resume` on that Console-started session answered the pending call and the
    turn finished (Bob and Cara pay Alice £3.33 each; Alice absorbs the penny). The Console then showed
    the whole turn, with `record_ledger` at 35.9s, which was the wait for my client.
    (`docs/screenshots/console-after-client-resume.jpg`, `docs/console-handoff-resume.txt`)
  - Takeaway for the article: the Console gets you an agent that behaves well in under a minute, and it
    can declare the custom tools that make answers checkable, but it can't run them. Checked answers, a
    product UI and evals are where the code comes back.

### Pricing
- Tokens at normal rates, plus session runtime at **$0.08 per session-hour**, metered to the millisecond.
  Billed only while the session is `running`; idle time (waiting for the user or a tool result) is free.
  (about-claude/pricing#claude-managed-agents-pricing)
- No per-session fee and no separate container charge. `inference_geo: "us"` costs 1.1x on tokens.

### Telemetry
- OpenTelemetry trace destinations cover Managed Agents turns, model requests and tool spans. Set them
  up in Console > Settings > OpenTelemetry (admin) or the Admin API (`telemetry-destinations-2026-08-11`).
- Pydantic Logfire is a listed partner: Provider "Custom", endpoint `https://logfire-eu.pydantic.dev`,
  header `authorization: <write token>` (no `Bearer`). Spans arrive with `service.name=claude-platform`.
- Content mode: metadata only by default; full content (prompts, replies, tool inputs and results) is
  opt-in.
- **Set up and checked (6 Dec):** one `ant beta:organization:telemetry-destinations create` with the
  admin profile (`ant auth login --profile admin`, org:admin scope; destinations are org-level, and I
  didn't try a workspace API key).
  Endpoint, the `authorization` header, `traces.content_mode: content`, workspaces
  `{type: include, workspace_ids: [default]}`. Reads never return header values (only `header_names`)
  and don't echo the workspace list either; `list --workspace-id` confirms coverage. `test` sends one
  `anthropic.test` span: it showed in Logfire within seconds.
- **What one `settle` session looks like in Logfire** (one `tally-cma settle` run), spans within
  seconds of the run:
  - SDK calls as their own root spans: `anthropic.sessions.create`, `.events.stream`, `.events.send`
    (x3), `.sessions.retrieve`.
  - Each `events.send` starts a **new trace**: the user message, then each custom tool result. Under it,
    an `anthropic.session.turn` span, with `anthropic.model_request` spans (model, input/output and
    cache-read tokens) and `anthropic.tool_use read|write|bash` spans (permission decision and the full
    tool result, e.g. SKILL.md's text) as children.
  - Three traces for one answer: turns 1 and 2 end `requires_action` (the agent called
    `record_ledger`, then `submit_settlement`), turn 3 ends `end_turn`. What ties them together is
    `anthropic.session.id` / `gen_ai.conversation.id`, not the trace.
  - With full content, turn spans carry `gen_ai.input.messages` / `gen_ai.output.messages`: the user's
    message, the agent's tool calls with their input, and my validator's verdict ("Accepted.") as the
    next turn's input.
  - **My client's work is invisible:** the custom tools run in my process, so validation shows only as
    the gap between one turn ending and the next `events.send`. To see it, the client would emit its
    own spans (Logfire SDK) tagged with the session ID. Compare Tally, where one trace holds the whole
    request, validators included.
  - Workspace scoping is per destination and covers every session in the workspace, so the eval runs
    and Console sessions in the default workspace export too.

### Cloud container
- Ubuntu 24.04, up to 8 GB RAM, 10 GB disk. Python 3.10–3.13 with pip/uv, NumPy, pandas and more
  preinstalled; Node, Go, Rust, Java, Postgres and Redis present.
  (managed-agents/cloud-sandboxes-reference)
- **An environment created through the API without `networking` gets `unrestricted` egress.** The
  Console form defaults to `limited`. Tally's environment sets `limited` explicitly.
- `config.packages` pins apt/pip/npm/... packages; under `limited` it needs `allow_package_managers`.
- Fresh container per session; environments aren't versioned.
- Not documented: idle timeout, maximum session lifetime, CPU allocation.

### Data residency and retention
- Storage: workspace geo `us` only, fixed at workspace creation. No EU option.
- Inference: `inference_geo` `global` (default) or `us`, set on the agent's model, overridable per session.
- Sessions are kept until you delete them; deletion removes events, sandbox and output files. Flagged
  content can be kept up to 2 years.
- Not eligible for ZDR or HIPAA (except self-hosted Managed Agents under legacy ZDR).
- No residency changes in the Oct–Dec release notes. Self-hosted launched 12 Nov; Managed Agents on
  Bedrock 1 Dec.

### Structured output
- No output schema on agents, sessions or outcomes. Custom tools take `name`, `description`,
  `input_schema` only (no `strict`). Using a custom tool's input as the answer is my pattern, not a
  documented one, and the schema isn't enforced: the client must validate.

### Parked for a later article: Terraform
- `anthropics/anthropic` provider, public beta v0.1.0 on 3 Dec 2026. Needs Terraform 1.11+ and `ant`.
- Covers agents, environments, vaults and credentials, skills, memory stores, deployments, plus
  workspaces, service accounts, federation, telemetry destinations and more. Not API keys or invites.
- v0.1.0 does ship Windows builds (386, amd64, arm64). An earlier note here said it didn't; that was wrong.
- Union fields nest by type: `config = { cloud = { networking = { limited = {...} } } }`.

## Build notes

- `ant` 2.16.0. `ant apply` uploaded the `money` skill, created the environment and agent, and wrote
  `claude-lock.json`. Three files of config: `agent.md` (prompt and tool schemas), `environment.yaml`,
  `skills/money/`.
- The tool schemas in `agent.md` repeat Tally's Pydantic models by hand. The models still run on the
  client to validate what the agent sends.
- Monty's `money` module became a skill: the same functions, uploaded as files the agent imports in its
  container.

## Run numbers (6 Dec 2026, Sonnet 5.5 for the agent, Haiku 5.5 as judge in both)

| | Tally (roll your own) | Tally on CMA, agent v2 |
|---|---|---|
| Eval cases passing (13) | 13 | 13 |
| Validator rejections | (not counted) | 0 |
| Avg duration per case | 10.0s | 13.4s (11.5s of it `running`) |
| Avg cost per case | $0.0177 | $0.0183 |
| of which session runtime | n/a | ~$0.0003 (11.5s at $0.08/h) |
| Total for 13 cases | $0.23 | $0.24 |

Costs on both sides are tokens at list price (cache reads and writes priced separately); CMA adds
runtime. The difference is within run-to-run noise. The platform's own `usage.list_cost` is rounded to
the cent, so the CMA figures are priced from the session's token counts instead.

Cold vs warm prompt cache (the platform's 5-minute cache): a one-off session after a quiet spell wrote
~11,000 cache tokens and priced at ~$0.042 (11,151 writes; the Console hand-off session
11,023). A session started shortly after another wrote ~1,570 and priced at ~$0.018 (the crash-test
session), in line with the eval average. Whether Tally's baseline run had a warm cache wasn't checked. Run 1 (agent v1,
`docs/eval-run-1.txt`) also passed 13/13. Raw reports: `docs/eval-run-2.txt`, `docs/tally-baseline-run.txt`.

The agent used the money skill: in the sessions inspected it read `/workspace/skills/money/SKILL.md`,
wrote a program that does `import money` and `money.split_by_shares`, and ran it with `python3`. The two
"ask a question" cases ran no code, as intended.

The rejection path works offline (ungrounded amount, unbalanced transfers, paying yourself all rejected
with Tally's messages) but never triggered in a live run.

Size (not like for like: Tally includes a web app, DBOS and online evals; this build is CLI only):

| | Tally | Tally on CMA |
|---|---|---|
| Python | 1,549 lines (`src/`) | ~800 lines, of which ~475 copied from Tally (models, money, eval cases) |
| New code written | all of it | ~320 lines: `client.py` and `cli.py` |
| Config | Dockerfile, Actions workflow, pyproject | `agent.md` (156, mostly prompt and tool schemas), `environment.yaml` (6), money skill (60) |
| Moving parts I deploy | container, volume, Logfire project | none yet (the client runs where I run it) |

Crash test (`docs/crash-1-*.txt`): killed the client 6s into a turn. The agent had already called
`record_ledger`; the session went idle with `requires_action` and waited, unbilled. `tally-cma resume`
rebuilt the client's state from the session's event history, answered the pending call, and the turn
finished with the right transfers. No journal, no database on my side: the vendor's event log is the
conversation store. (Tally needed DBOS for the same result.)
**Caveat:** every answer goes through a custom tool my client runs, so a turn can't finish without the
client. The loop isn't in my process, but my process is still in the loop. What survives a crash is the
state, not the progress.

Versioning: a one-line prompt change showed as a word diff in `ant apply --dry-run`; applying it made
agent version 2. The client pins the version from `claude-lock.json`, so a session runs the version the
repo last applied.

Observations to keep:
- Follow-up "who owes the most?" was answered from the settlement, no new ledger, no sandbox.
- The agent still lists "currency is GBP" as an assumption when the message uses £. Tally's prompt says
  not to; same prompt, same model, same slip.
- The work happened before the investigation report came back (ran in parallel). Nothing in the report
  changed the design; it did change one default to watch: API-created environments are `unrestricted`
  unless you say otherwise.
