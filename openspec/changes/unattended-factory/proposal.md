# Proposal

## Why

Today the factory stops working the moment a PR is marked ready, and it only runs while a person keeps an interactive Claude Code session open.
A PR with red CI or an unanswered review comment waits for a human to notice, and nothing can start a run except typing `/kollifactory run`.
Comparable factories (SuperPlane, Render software-factory) keep working until CI is green and comments are answered, start from events, and run on a server.
This change closes that gap while keeping what makes Kollifactory different: files as state, python3 only, no database, and a person always does the merge.

## What Changes

**After the PR opens**

- The gate rejects unsafe changes: forbidden paths (including newly added files), symlinks, submodules and oversized diffs.
- The approver writes a merge-confidence report (risk, performance, security, drift, reversibility) that is posted on the PR and published as a commit status.
- Each job has a dollar budget; a job that reaches it goes to a human instead of starting more work.
- A new `ci` stage waits for the PR's remote checks after the final push; a red check sends the failed log back to the builder.
- Review comments on the PR from trusted people and allow-listed bots start another build round.

**Running unattended**

- **BREAKING**: the pipeline moves out of `.claude/skills/kollifactory/SKILL.md` into a deterministic runner script, `factory/bin/run`, which starts each agent as its own headless Claude Code process.
  The skill stays as a thin front-end that calls the runner and the job scripts.
- Only one runner works on a checkout at a time, enforced by a run lease.
- Every state change, refusal, gate result and agent start or finish is appended to a per-job event log, and each agent's output is saved in the job folder.
- **BREAKING**: job cost comes from what each agent process reports, not from scanning Claude Code's transcript folder.

**Watching and triggering**

- **BREAKING**: `python3 -m http.server` is replaced by `factory/bin/serve`, a stdlib-only server that serves the dashboard, a JSON API, a live event stream and action endpoints.
- The dashboard shows a timeline per job, live agent output, the queue, CI and budget state, and lets the operator give feedback, reject a job, start a run and start or stop a preview.
- A run can be started from the CLI, the `/kollifactory` skill, a schedule, a Jira webhook, a GitHub webhook, the dashboard and an authenticated HTTP call.

**Deploying**

- A container recipe runs the server, the runner and Claude Code for one project on an always-on machine, with state on a volume and credentials from the environment.
  It is self-hosted and single-operator: one shared secret token protects the dashboard and API.
- **BREAKING**: pushing, opening the PR and every ticket or PR comment are done by the scripts in every mode, so agents and branch code never hold the GitHub or Jira credentials.

**Not in this change**

- Merging PRs, multi-repo jobs, non-Claude agents, a user-configurable pipeline, multi-tenant hosting, RBAC and SSO.
- A database: state stays in `factory/jobs/`.

## Capabilities

### New Capabilities

- `publish-safety`: what the gate refuses to let a job branch publish, beyond failing checks.
- `merge-confidence`: the approver's scored assessment of a change and how it reaches the PR.
- `job-budget`: the spending limit of a job and what happens when it is reached.
- `ci-repair`: waiting for the PR's remote checks and repairing failures.
- `pr-feedback`: turning trusted PR review comments into build rounds.
- `job-runner`: the deterministic orchestrator, how it runs agents, and the run lease.
- `event-log`: the append-only history of a job and the saved output of its agents.
- `dashboard`: the server, its API, the live view of jobs and the actions an operator can take.
- `run-triggers`: the ways a run can be started and how each is authenticated.
- `deployment`: running the factory for one project on an always-on machine.

### Modified Capabilities

None.
The project has no specs yet, so every capability above is new.

## Impact

- **Scripts**: `factory/bin/job` (new `ci` stage, PR feedback, budget, event log, cost source, push and PR creation), `factory/bin/gate` (publish checks), new `factory/bin/run` and `factory/bin/serve`.
- **Agents**: `approver.md` (merge-confidence sections), `builder.md` (commits only, no longer pushes or opens the PR, answers PR comments; its stop hook finds the job through the subagent transcript today and must find it another way once the builder is its own process), all agents run with `claude -p --agent`.
- **Skill**: `.claude/skills/kollifactory/SKILL.md` shrinks to a front-end; `init-kollifactory` and `check-kollifactory` learn the new settings.
- **Dashboard**: `factory/dashboard.html` is rebuilt against the JSON API instead of scraping a directory listing.
- **Config**: `factory/config.json` gains budget, publish limits, CI, PR feedback, trigger and server settings.
- **Docs**: `README.md`, `INSTALL.md` and `DESIGN.md` change; `DESIGN.md` is already stale against the README and is brought in line.
- **Dependencies**: still python3 stdlib, `git`, `gh` and Claude Code; Docker only for the deploy recipe.
- **Requires**: a Claude Code version with `-p`, `--agent`, `--resume`, `--output-format stream-json` and `--max-budget-usd` (present in 2.1.334).
- **Risk**: the runner depends on headless agent behavior that has not been tried yet with these agent files; a spike comes first.
