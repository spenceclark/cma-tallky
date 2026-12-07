# Tally on Claude Managed Agents

Tally, the bill splitter from [Rolling your own agent](https://spencerclark.dev/blog/roll-your-own-agent/), rebuilt at the other end of the scale: Anthropic
runs the agent loop, the sessions, the container the agent's code runs in, and the model. This repo holds
the config and a thin client.

The write-up is [Your agent, their infrastructure](https://spencerclark.dev/blog/your-agent-their-infrastructure/).

```
agents/tally/agent.md          the agent: model, tools, tool schemas, system prompt
agents/tally/environment.yaml  the container: cloud, no network
skills/money/                  penny-exact splitting, uploaded as a skill
claude-lock.json               IDs written by `ant apply`
src/tally_cma/client.py        one session per conversation; validates the agent's structured answers
src/tally_cma/cli.py           chat, settle, resume, eval
src/tally_cma/evals.py         Tally's 13 eval cases against the managed agent
docs/                          outline, findings, run outputs
```

## Run it

Needs the [`ant` CLI](https://github.com/anthropics/anthropic-cli) and [uv](https://docs.astral.sh/uv/).
Put `ANTHROPIC_API_KEY=...` in `.env` (gitignored), or sign in with `ant auth login`.

```sh
set -a; . ./.env; set +a
ant apply --dry-run          # show what would change
ant apply                    # create or update the agent, environment and skill
uv run tally-cma chat
uv run tally-cma settle "Alice paid £60 for dinner for Alice, Bob and Cara."
uv run tally-cma eval
uv run tally-cma resume sesn_...   # pick up a session after the client died mid-turn
```

Each session has a hard $0.50 budget, enforced by the platform.
