# Outline: managing Claude Managed Agents config as code

Working title: **Who owns your agent's config?** (alternatives: *Terraform, GitOps or the Console*;
*Your agent is infrastructure now*)

Parked from *Letting someone else run your agent* (the Tally on CMA post), which uses `ant apply` only.
Same agent (Tally: one agent, one environment, one skill), set up three ways.

Status: outline only, nothing built for it yet. Facts checked 6 Dec 2026 against the Claude docs
(`cli-sdks-libraries/sdks/terraform` and its `behavior`, `authentication`, `operations` pages), the
`anthropics/terraform-provider-anthropic` repo (`docs/`, `examples/`, release v0.1.0) and `ant apply --help`
(ant 2.16.0). Anything marked **unverified** still needs a run.

## Correction to the parked notes

`docs/findings.md` says "v0.1.0 ships no Windows build (WSL needed here)". That's wrong as of 6 Dec: the
v0.1.0 GitHub release has `windows_386`, `windows_amd64` and `windows_arm64` zips (uploaded with the release
on 3 Dec), and the Registry's version API lists all three platforms. **Listed, not yet run here**: the first
demo-prep step is a native `terraform init` on Windows, with WSL as the fallback if it fails.
(`findings.md` is left as it is; fix it when this article starts.)

## The angle

An agent on CMA is a handful of API objects: an agent (versioned), an environment (not versioned), skills
(versioned), maybe vaults, memory stores and deployments. Something has to create them, keep them in step
with what you meant, and tell your code which IDs and versions to use. Three ways to do that, and the
difference isn't syntax, it's **where the truth lives**:

| | Console / SDK | `ant apply` | Terraform provider |
|---|---|---|---|
| Truth lives in | the platform | your files + `claude-lock.json` (in git) | your `.tf` files + Terraform state (a backend) |
| Record of what exists | none of your own | lockfile: IDs, versions, hashes | state: every attribute, in plain text |
| Scope | anything the UI/API does | workspace resources: agents, skills, environments, memory stores, vaults, deployments | the same, plus org plumbing: workspaces, members, service accounts, federation, telemetry destinations, RBAC, spend limits, webhooks... |
| Drift | you are the drift | `apply` won't overwrite outside changes unless `--force` (from `--help`; **unverified** in a run) | `plan` shows it; `plan -refresh-only` to accept it |
| Deletion | click/call | only with `--prune` | `destroy`, blocked by `deletion_protection = true` (default) |
| Format | forms / code | Markdown + YAML, close to the API | HCL, with union fields nested by type |

Thesis to test: for one team's agents, `ant apply` in a repo with CI on merge is the sweet spot. Terraform
earns its keep when the agent is one resource among many that a platform team already manages (workspaces,
service accounts, federation, telemetry), or when the org already runs everything through Terraform. The
Console is for finding out what you want, not for keeping it.

## Sections

### 1. Why this is a question at all
- In *Letting someone else run your agent*, Tally's whole deployable is three files of config. Config that
  is the product needs the same care as code: review, history, rollback, one source of truth.
- CMA makes versioning concrete: every agent change publishes a new version, and a session either names a
  version or gets the latest. Whoever writes the version number down controls what production runs.
- The three options, one line each, and the table above.

### 2. Clicking it together: the Console and the SDK
- The Console agent builder sets model, prompt, tools, MCP servers and skills, shows the equivalent API
  request, and has a test runner. Great for the first hour.
- SDK/`ant beta:agents create` in a script: reproducible, but a script that creates is not a script that
  updates. Running it twice presumably makes two agents (**unverified**; `ant beta:agents` has create,
  retrieve, update, list, archive, so nothing upserts by name).
- The failure mode: IDs pasted into code, no record of why version 7 differs from version 6, nobody knows
  which environment is the real one. An API-created environment without `networking` gets **unrestricted**
  egress (the Console form defaults to limited), which is the kind of default only config review catches.
- Where it still belongs: prototyping, then export the shape into files.

**Demo A:** create Tally's agent in the Console (or one `ant beta:agents create` call), change the prompt
twice, then try to answer "what changed and when?" from the platform alone (`beta:agents:versions` lists
versions; is there a diff?). **Creates a throwaway agent in a scratch workspace.**

### 3. Files plus a lockfile: `ant apply`
- What Tally already uses: `agents/tally/agent.md` (frontmatter = model, tools, custom tool schemas, skills;
  body = system prompt), `environment.yaml`, `skills/money/`, and `claude-lock.json` written by `ant apply`.
- How reconciliation works (from `ant apply --help`): with no paths it reconciles everything in the lockfile;
  naming a path adds it and everything it references. Nothing changes until you approve the plan.
  `--dry-run` shows the plan, `--force` applies over outside changes, `--prune` removes what's gone from disk,
  `--upgrade` re-resolves skills referenced by URL.
- The lockfile: the organisation and workspace IDs, then per resource its ID, a local hash and a version or
  timestamp stamp (the agent also has a version and a remote hash; the skill has no remote hash; the
  environment has no version). No prompt text, no secrets. Fine to commit to a private repo; in a public one
  it exposes org and workspace IDs. It's how the client pins the agent version (`client.py` reads it).
- Prompt edits read like prose: a one-line prompt change showed as a word diff in `--dry-run` and made
  agent version 2 (from the build).
- The GitOps loop: PR runs `ant apply --dry-run` and posts the plan; merge to `main` runs `ant apply --yes`;
  the commit that bumps the lockfile is the deploy record. The client deploys with the lockfile, so code and
  agent version move together.
- Limits: workspace resources only. No org-level resources, no modules, no cross-resource expressions
  beyond the file references it resolves itself.

**Demo B (done once, not captured):** `ant apply --dry-run` on a prompt edit, the word diff, `apply`, the
lockfile diff in git. It happened during the Tally build (agent version 2) but no output was saved and the
repo has no commits, so there's no lockfile diff yet. **A re-run publishes a new agent version.**

**Demo C (to build):** the CI loop in GitHub Actions: dry-run as a PR comment, apply on merge, lockfile
committed back (or the merge fails if it's stale). The CMA repo has no commits and no workflows yet. CI auth
is an open question (below). **Changes live resources on merge.**

**Demo D (to build):** drift. Edit the agent's prompt in the Console, run `ant apply`, see it stop; then
`--force`. Then delete a file and compare `apply` with `apply --prune`. **Changes and deletes live resources:
scratch workspace only.**

### 4. Terraform: the `anthropics/anthropic` provider
Facts (docs + repo, 6 Dec 2026):
- Public beta, v0.1.0, released 3 Dec 2026. "Resource types and their arguments can change during the beta."
- Terraform version: the platform docs say 1.11 or later; the provider's own `docs/index.md` says 1.0 or later,
  1.11 for write-only secrets. Use 1.11+ and mention the discrepancy only if it still exists at writing time.
- Also needs the `ant` CLI. The docs use it for sign-in profiles (`ant auth login`, `--scope org:admin`,
  `ant auth status` for the org ID) and give no other reason; whether the provider shells out to it is
  **unverified**.
- Managed Agents resources: `anthropic_beta_agent`, `anthropic_beta_environment`, `anthropic_skill` /
  `anthropic_beta_skill`, `anthropic_beta_vault`, `anthropic_beta_vault_credential`,
  `anthropic_beta_memory_store`, `anthropic_beta_memory`, `anthropic_beta_deployment`; Bedrock variants on
  `platform = "bedrock"`.
- Org resources: workspaces and members, service accounts, federation issuers/rules, external keys,
  telemetry destinations, compliance settings, RBAC groups, spend limits, organization webhooks, MCP tunnels,
  Claude Tag targets. Not covered: Developer API keys, invites, usage reports ("call it directly").
- Auth: lookup order is block (`api_key`/`auth_token`/`profile`) > `ANTHROPIC_API_KEY` >
  `ANTHROPIC_AUTH_TOKEN` > `ANTHROPIC_PROFILE` > federation env vars > active `ant` profile. Managed Agents
  resources need a workspace API key or profile; workspaces/telemetry need an Admin key or `org:admin`
  profile; service accounts and federation need an `org:admin` profile. An Admin key can't manage agents, and
  a workspace key can't manage the org. It follows from that table that an "agent plus its telemetry
  destination" stack needs two credentials, so two provider blocks (`alias`); the repo's
  `examples/managed-agents/multiple-identities` shows the alias pattern, though with other resources. `organization_id` is checked before any plan; `workspace_id` only checks, the
  credential decides the workspace. In CI, use a workload identity federation profile, not the federation env
  vars ("or `terraform apply` fails on GitHub Actions").
- State: plain text, and it holds what you configure: system prompts, custom tool schemas, memory content,
  inline skill files, MCP server URLs. Skill files given as `source` store only a SHA-256. Vault credential
  secrets and a deployment's GitHub token are write-only (`*_wo` plus a `*_wo_version` you bump to resend).
  `sensitive` hides from plan output but still stores in state.
- Lifecycle: every agent change publishes a new version; `version` is a read-only attribute you can output
  and feed to a deployment or to your client. `deletion_protection` defaults to true on agents and skills;
  destroying an agent archives it (and its deployments). Changing a skill's `display_name` replaces it and
  deletes every published version. Sessions aren't resources (use a scheduled deployment).
- Import: `import` blocks or `terraform import` with the resource ID, and `plan -generate-config-out` to write
  the HCL. Secrets, skill files and URLs don't come back on import.
- Shape: union fields nest by type, e.g.
  `config = { cloud = { networking = { limited = {} } } }` and
  `tools = [{ agent_toolset_20260401 = { configs = [{ web_search = { enabled = false } }] } }]`.
  Custom tools are `{ custom = { name, description, input_schema } }` where `input_schema` is a **JSON
  string**, so Tally's schemas become `jsonencode({...})` or `file("schemas/record_ledger.json")`.
- Skills: one `file` block per file with `content` or `source`; the docs' pattern is a `dynamic "file"` over
  `fileset(path.module, "money/**")`. Declare every file: a new version contains only declared files.

**Demo E (to build):** Tally in HCL. `anthropic_beta_environment` (limited networking),
`anthropic_skill` from `skills/money` via `fileset`, `anthropic_beta_agent` with the toolset, three custom
tools via `jsonencode`, the skill by `skill_id`, `system = file("prompt.md")`. Show the plan, the version
output, and the state file with the prompt sitting in it. Start from `examples/managed-agents/quickstart`.
**Creates a parallel copy of Tally in a scratch workspace; never point it at the `ant apply`-managed IDs.**

**Demo F (to build):** what only Terraform does. Add a workspace and a telemetry destination (Logfire, as
`findings.md` describes) in the same config with an aliased `org:admin` provider, and wire the agent's
output into them. **Needs org admin; creates org-level resources.** (Deployments are not Terraform-only:
`ant apply` reconciles them too. And a scheduled Tally deployment would stall, because every turn ends in a
custom tool only the client answers. If deployments get a demo, it needs a different agent.)

**Demo G (to build):** import. Take an agent created in Demo A and bring it under Terraform with an `import`
block plus `-generate-config-out`. What comes back clean, what has to be retyped.

**Demo H (to build):** `terraform destroy` hitting deletion protection, then the two-step (apply
`deletion_protection = false`, then destroy).

### 5. Side by side
One table built from the demos, same Tally config each way:
- lines of config, and how readable a prompt diff is in review (Markdown word diff vs a changed string in a
  plan)
- what has to be stored and where (lockfile in git vs state backend with locking)
- what a reviewer sees on a PR
- secrets: where a vault credential lives in each
- blast radius of the CI credential
- drift detection and recovery
- what happens when the beta changes a field

### 6. Mixing them
- Terraform for the org and workspace plumbing (owned by a platform team), `ant apply` for the agents
  (owned by the team that writes the prompt). The workspace boundary is the handover.
- Don't manage the same resource with both: whether one can adopt the other's resources is undocumented
  (see open questions).
- Console as a scratchpad that never touches the production workspace.

### 7. When to pick which
- Console/SDK: exploring, demos, one-off agents nobody depends on.
- `ant apply` + CI: a team shipping its own agents; prompts reviewed like code; no Terraform estate.
- Terraform: the agent sits in an org that already runs Terraform; you need workspaces, service accounts,
  federation, telemetry and spend limits managed with it; you want modules for many similar agents.
- Things that push either way: beta churn (both are beta-tracking), plain-text state, which credential CI
  holds.

## Open questions
- **Windows:** does `terraform init` + `plan` work natively with v0.1.0 on this machine? (Registry lists
  `windows_amd64`; not run.)
- **Co-management / migration:** can Terraform import resources `ant apply` created, and what does `ant apply`
  do afterwards if the lockfile still lists them (outside change → stop unless `--force`)? Neither tool's docs
  mention the other. Is there an `ant` command that exports existing resources to files?
- **CI auth for `ant apply`:** does `ant` honour the same workload identity federation profile the Terraform
  docs describe for GitHub Actions, or does CI need a workspace API key secret?
- **Lockfile in CI:** should CI commit the updated `claude-lock.json` back, or should PRs carry it (apply
  locally, CI verifies `--dry-run` is empty)? Which one keeps the client's pinned version honest?
- **Environments:** environments aren't versioned. What does an in-place environment change do to running
  sessions in each tool, and does either tool replace instead of update for some fields?
- **Skill reference by version:** `ant apply` pins the skill version in the lockfile; in HCL, pass
  `latest_version_id` into the agent's `skills.custom.version`, or leave it on latest?
- **`.terraform.lock.hcl`:** this repo's `.gitignore` ignores it, but the provider docs say to commit it
  (least-privilege advice). Fix the ignore before Demo E.
- **Console:** can the Console show a version diff, author custom tools, or export an agent to `agent.md`?
  (Console still not opened; same gap as in `findings.md`.)
- **Terraform version floor:** 1.0 (provider docs) or 1.11 (platform docs)?
- **State backend for a blog demo:** local state is fine for the demo, but the article should say where real
  state goes (encrypted remote backend) given prompts sit in it.

## Demo safety
- Every demo that creates resources runs in a **scratch workspace**, never against the IDs in
  `claude-lock.json`, and never against the workspace the Tally post's agent lives in.
- Don't paste real organisation, workspace or agent IDs from `claude-lock.json` into the article; use
  placeholders.
- Demos that publish versions, change or delete resources: A, B (if re-run), C, D, E, F, G, H. Tear down with
  `deletion_protection = false` then `destroy` (Terraform) and `ant apply --prune` (ant).

## Repo layout (planned)
```
terraform/tally/main.tf         provider, environment, skill, agent
terraform/tally/schemas/*.json  custom tool input schemas (or jsonencode in main.tf)
terraform/org/main.tf           workspace and telemetry destination (Demo F)
.github/workflows/agents.yml    ant apply: dry-run on PR, apply on merge (Demo C)
docs/terraform-runs/            plan output, state excerpts, CI logs
```
