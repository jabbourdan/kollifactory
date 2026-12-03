# Design

## Context

See `proposal.md` for the motivation.
The parts of the current system that shape this design:

- The orchestrator is a Claude Code session following `.claude/skills/kollifactory/SKILL.md`.
  Its steps are already deterministic ("when X returns, run Y"), and it spawns the eight agents as background subagents.
- `factory/bin/job` is the only writer of `job.json`, owns the `TRANSITIONS` table, and refuses illegal moves.
  It takes a per-job `flock`, but only for the life of one script call.
- `factory/bin/gate` runs the main checkout's `checks.sh` inside the job's worktree and fails on changes to `protected_paths`.
  Newly added files pass that check.
- The builder pushes and opens the PR itself, through `factory/bin/with-env`, which loads `.env` into its environment.
- Cost is computed by scanning `~/.claude/projects/.../subagents/*.jsonl`, an undocumented format, and pricing tokens from `prices_usd_per_mtok`.
- `job.json` holds only the current state; there is no history.
- The dashboard is a static page served by `python3 -m http.server` that discovers files by parsing directory listings.
- `job queue` already polls Jira for replies on `needs-info` jobs and for merged PRs.
  That "the queue is the poller" pattern is reused below.
- The installed Claude Code (2.1.334) offers `-p`, `--agent`, `--resume`, `--session-id`, `--output-format stream-json`, `--max-budget-usd`, `--permission-mode`, `--allowedTools` and `--settings`.

Constraints kept: python3 standard library only, no database, files as state, one install prompt, the factory never merges.

## Goals / Non-Goals

**Goals:**

- One implementation of the pipeline, used by every trigger and by the skill.
- Every process that can change state goes through `factory/bin/job`, as today.
- A run that dies at any point resumes from files alone.
- The same code runs on a laptop and in the container; deployment adds packaging, not a second mode.

**Non-Goals:**

- Sandboxing agents at the operating-system level.
- Proxying job previews through the server.
- Supporting CI providers beyond what `gh` reports for a PR.
- Keeping the LLM-orchestrated path alive next to the runner.

## Decisions

### D1. A script runner replaces the LLM orchestrator

`factory/bin/run` holds the pipeline as code.
For each job it reads the stage, the first line of the relevant file, and script exit codes, and decides the next step with a plain `step(job)` function.
The skill shrinks to: start the runner, report its output, and keep the conversational commands (`feedback`, `reject`, `answer`, `ticket`) that already call `job`.

*Why:* nothing in the orchestration needs judgment, and an LLM following instructions is the least reliable part once nobody watches it.
It also removes the orchestrator's own token cost and context limits.

*Alternatives:* start a headless Claude session that follows `SKILL.md` (less rewriting, but no per-agent logs, cost still scraped, behavior of background subagents under `-p` unverified); keep both orchestrators (two implementations of one pipeline drift apart).

### D2. Each agent is one `claude -p --agent` process

The runner starts an agent with its existing definition file, the job header as the prompt, the routed model, `--output-format stream-json`, and `--max-budget-usd` set to the job's remaining budget.
The working directory is the main checkout, so `.claude/agents/` resolves and agents keep using the absolute worktree path from the header.
The builder gets a session id on its first round and `--resume` on later rounds.
The id is recorded in the job's event log (`agent.started`), not in `job.json`, so `job` stays the only writer of that file.
The final `result` line of the stream supplies cost, duration and success.

The runner is one loop over child processes: start what can start, reap what finished, call `step` again.
Each child has a small thread that copies its output to the saved file, redacting as it goes; the loop itself is single-threaded and needs no async framework for at most a dozen children.

Agents never prompt: tool limits come from each agent's `tools:` frontmatter, and a factory-owned settings file passed with `--settings` holds the permission rules.

A timeout kills the agent's process group after `agents.timeout_minutes`.

*Alternatives:* the Claude Agent SDK (adds a pip dependency, and the factory's promise is "python3 only"); subagents of one headless session (same problems as D1's first alternative).

*Fallback if `--agent` does not behave headless as needed:* the runner reads the agent file itself and passes its body with `--append-system-prompt` and its tools with `--allowedTools`.
The specs do not change either way.

**Spike result (Claude Code 2.1.334, task group 1): the fallback is not needed.**
The command that works for every agent:

```
claude -p "<header + instruction>" --agent <name> --model <model> \
  --output-format stream-json --verbose \
  --permission-prompts none --setting-sources project \
  --settings <factory agent settings> \
  [--session-id <uuid> | --resume <uuid>] [--max-budget-usd <remaining>]
```

- `--agent` applies the agent file's prompt and its `tools:` list: `intake` ran with exactly `Read, Write, Grep, Glob` and no shell.
- `--setting-sources project` keeps the operator's personal plugins, hooks and `CLAUDE.md` out of agent runs; only built-in plugins load.
- `--permission-prompts none` denies anything that would prompt instead of waiting.
  In the default permission mode that includes `Write`, so the factory settings file must allow the tools agents use (`Read`, `Write`, `Edit`, `Grep`, `Glob`, `Bash`).
  `deny` rules in the same file are enforced, which the factory uses to deny `git push` and `gh` as a second line behind D5.
- `--session-id` on round one and `--resume` on later rounds keep the builder's conversation; a resumed builder recalled its earlier work without reading anything.
- The stream's last line has `type: "result"` with `subtype`, `is_error`, `duration_ms`, `num_turns`, `result` (the agent's reply), `session_id`, `permission_denials`, `terminal_reason`, `total_cost_usd` and `model_usage_since_last_result`.
- The exit code is 0 even when the agent could not write its file, so the runner checks the file, not the exit code.
- The keys of the result line come in no fixed order, so the runner parses any line that mentions `"result"` and checks its `type`.
- A stored login (macOS keychain) is looked up by the `USER` environment variable.
  With `USER` unset, as under cron, a logged-in machine fails with "OAuth session expired and could not be refreshed", so the scrubbed environment always sets `USER`.
  Found by running one ticket through the runner with the real CLI; the stub alone did not show it.
- Costs are reported at list price (`costBasis: "list"`) on a subscription too.
- Frontmatter hooks of a main-thread agent are skipped unless the folder has been trusted interactively, which a container never has.
  The builder's stop hook therefore cannot be relied on, and its job moves into the runner: after a builder reports ready, the runner runs the checks once and, on failure, resumes the builder with the log inside the same round before the gate decides.

### D3. The run lease is a held file lock

The runner opens `factory/jobs/.run.lock` and holds an exclusive `flock` for its whole life.
The file's content (pid, trigger, start time) is for display only.
The kernel releases the lock when the process dies, so a stale lease cannot exist and no heartbeat is needed.

A trigger that finds the lock held touches `factory/jobs/.run.again` and exits successfully.
The runner checks for that file whenever it has nothing left to do, removes it, and reads the queue again before exiting.

*Alternative:* a pid file with heartbeats (needs staleness rules and a clock; `flock` needs neither).

### D4. State machine changes

```
approve --> finalizing --(remote)--> ci --green--> ready
                |                     |
                |(local)              +--red, rounds left--> build
                v                     +--red, last round---> needs-human
              ready                   +--timeout-----------> needs-human

ready / needs-human --operator feedback or trusted PR comments--> build
```

- `TRANSITIONS` gains `ci`; `finalizing` may go to `ci`, `ready` or `needs-human`.
- `ci` is a holding stage: it does not count against `concurrency`, like the waiting stages, and `ci -> build` requires a free slot.
- `build -> gate` now performs the push and, on the first round, opens the draft PR, where today it only verifies that the builder did.
- `job ci <job>` is one poll: it reads `gh pr checks`, writes `round-N/ci.md` starting with `CI: PASS`, `FAIL`, `PENDING` or `NONE`, and on failure saves failing logs with `gh run view --log-failed`.
  The runner calls it every `ci.poll_seconds` while a job is in `ci`.
- `job pr-feedback <job>` collects new comments through `gh api`, keeps the ids it has seen in `job.json`, applies the quiet window and the automatic-round cap, and writes the same `feedback-<k>.md` family the operator's feedback uses, with a `source` line.
- `job queue` reports jobs with collectable PR comments as `resume`, the same way it reports answered `needs-info` jobs.
- The builder answers each collected comment in a `## Replies` section of `build.md`, keyed by comment id.
  `build -> gate` refuses when a collected comment has no entry, and `job` posts the replies after the push.
  This keeps the rule that an agent writes exactly one file.

### D5. Scripts hold credentials; children get a scrubbed environment

`run` and `gate` build each child's environment from an allow-list: `PATH`, `HOME`, locale and temp variables, the Claude credential (agents only), and names listed in `env_passthrough`.
`.env` is loaded only inside `job`.
`factory/bin/with-env` is deleted, and `builder.md` loses its push and PR instructions.

*Why:* branch code runs inside agents and inside `checks.sh`; on a server that reacts to webhooks, it must not be able to push or to edit tickets.

*Alternative:* keep agent pushes and rely on prompts (a prompt is not a boundary).

### D6. The event log is the source of history and cost

- `factory/jobs/<id>/events.jsonl`: one JSON object per line, appended with `O_APPEND` under a lock on the log file itself, never rewritten.
  The job's own lock cannot be used: `job ready` holds it while it runs the gate as a child, and the gate writes events too.
- `factory/jobs/factory.jsonl`: runs and events that belong to no job.
- Writers: `job` (stage changes, refusals, operator actions, CI polls that change state, comment batches), `gate` (results), `run` (agent start and finish, budget stops).
- Agent output: the runner reads each child's stream line by line, redacts credential values by exact match, and writes `round-N/<agent>-<attempt>.jsonl`.
- A job's cost is the sum of `cost` over its `agent.finished` events; the day's cost is the same fold over all jobs.
  `prices_usd_per_mtok` and the transcript scan are removed.

Shared helpers (event append, redaction, config, lease) live in one module, `factory/bin/common.py`, imported by the four scripts.

*Alternative:* SQLite or Postgres (queryable, but adds a store to migrate and back up; the log is small, per job, and the dashboard only ever reads one job or the tail).

### D7. Budget enforcement in two places

`run` compares cost with `budget_usd` before starting any agent, and passes the remainder as `--max-budget-usd` so a single agent cannot overshoot.
`job feedback` refuses a budget-stopped job until `job budget <job> <usd>` has raised it.
The daily budget is checked at the same point as the per-job one.

**Spike result:**

- A capped run ends with exit code 1 and a result line with `subtype: "error_max_budget_usd"`, `is_error: true`, `terminal_reason: "budget_exhausted"` and `errors: ["Reached maximum budget ($X)"]`.
  The runner treats `terminal_reason == "budget_exhausted"` as a budget stop, not as an agent failure to retry.
- The cap is checked between turns, so a run can overshoot by one turn (0.0017 against a cap of 0.001 in the spike).
- The cap applies to one invocation, not to the session: a resumed session whose total was already above the cap ran normally.
- `total_cost_usd` is cumulative across a resumed session.
  The cost of one run is the sum of `costUSD` over `model_usage_since_last_result`, which matched the difference between consecutive totals.

### D8. Merge confidence lives in the decision header

`decision.md` keeps `APPROVE` or `ESCALATE` on its first line, followed by header lines the existing `header()` helper can parse: `CONFIDENCE:` and one line per dimension with level and reason.
`approve -> finalizing` refuses an approval with a `high` dimension or `low` confidence, or with a missing field.
`job ready` publishes the commit status with `gh api` after the final push, before the CI wait, and the CI wait ignores that status by name.

### D9. Publish checks extend the gate

`gate` reads `git diff --raw` against the base once and derives all publish violations from it: forbidden paths (any status), mode `120000` symlinks, mode `160000` submodules, changed-file count, and blob sizes.
Violations are listed in `checks.md` under their own heading and make the verdict FAIL.
Config is read from the main checkout, as the gate does today.

### D10. One stdlib server

`factory/bin/serve` uses `http.server.ThreadingHTTPServer`.

| Path | Purpose |
|---|---|
| `GET /` | the dashboard page |
| `GET /api/state` | jobs, queue, run status |
| `GET /api/jobs/<id>/events`, `/files`, `/file` | timeline and files of one job |
| `GET /api/stream` | server-sent events: new log entries, resumable with `Last-Event-ID` |
| `GET /api/jobs/<id>/agents/<run>/stream` | one agent's output, live or saved |
| `POST /api/run`, `/api/stop`, `/api/jobs/<id>/<action>` | actions |
| `POST /hooks/jira`, `/hooks/github` | webhooks |
| `GET /healthz` | health |

- The server never changes state itself: every action runs `factory/bin/job` or `factory/bin/run` as a child and returns its output, so refusals are identical to the command line.
- Live updates tail the log files by polling their size twice a second; no file-watching dependency.
- The queue view needs Jira, so `job queue --json` results are cached for a short time.
- Auth: a bearer token for API clients, and for the browser a login form that exchanges the token for an `HttpOnly`, `SameSite=Strict` cookie, because `EventSource` cannot send headers.
  State-changing requests also check `Origin`, and loopback mode checks `Host` to block DNS rebinding.
- File serving resolves every path and refuses anything outside `factory/jobs/`.

*Alternatives:* WebSockets or a web framework (dependencies); keeping the static server and adding more polling (no actions, no auth, no webhooks).

### D11. Triggers are nudges

Every trigger ends in the same call: `factory/bin/run --trigger <name> [KEY]`.
Webhook handlers verify the secret, log the delivery, call that, and return; they parse nothing from the payload beyond what is needed to verify it.
The schedule is a thread in the server; without a server, a documented cron line does the same.
Duplicates and replays are harmless because of D3.

### D12. The dashboard stays one file

`factory/dashboard.html` remains a single file of vanilla HTML, CSS and JavaScript with no build step, rewritten against the API.
The existing markdown renderer and summary-first file view are kept.
All untrusted text is inserted as text nodes or through the existing escaping path.

*Why:* installation is "copy these files"; a bundler or framework would add a toolchain to every project that installs the factory.

### D13. Deployment is packaging plus base tracking

- `deploy/Dockerfile`: python3, git, `gh`, Claude Code, a non-root user, and one marked block where the operator installs the project's toolchain.
- `deploy/compose.yml`: the factory service and a TLS-terminating proxy; only the proxy publishes a port.
- Volumes: the work directory (clone, `factory/jobs/`, `.worktrees/`) and the Claude Code data directory (builder sessions).
- Entry point: clone the repository if absent, run `factory/bin/check`, start `serve`; `serve` nudges a run on boot when any job is unfinished.
- When `deploy.track_base` is true, the runner fast-forwards the main checkout to `origin/<base>` at the start of each run.
  On a laptop the main checkout is the operator's and is left alone; on a server nobody else updates it, and the gate reads `checks.sh` and config from it.
- The Claude credential is an API key or a long-lived token from the environment.
  **Spike result:** a headless run reads `ANTHROPIC_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN` (the token `claude setup-token` creates, for a subscription), and either takes precedence over a stored login.
  These two names are the only Claude credentials passed to agent processes.

## Risks / Trade-offs

- [Headless `--agent` runs may differ from subagents: hooks, tool permissions, resume] → Resolved by the spike: tools, permissions and resume work; frontmatter hooks do not run in an untrusted folder, so the runner does the builder's check nudge itself (D2).
- [The reported cost may be absent on some plans] → Resolved by the spike: the result line reports list-price cost on a subscription, per run, so `prices_usd_per_mtok` is removed.
- [The result-line fields are not a documented contract and may change with a Claude Code update] → The runner reads them in one function and fails an agent run loudly when the result line is missing or lacks cost; `factory/bin/check` verifies the installed version with a one-line probe.
- [On a laptop, agents can still read `.env` in the checkout and use the operator's `gh` login] → Environment scrubbing is complete only in the container, where credentials exist only in the environment of the scripts. The docs say so and recommend keeping credentials out of the checkout.
- [The Claude credential is in every agent's environment and branch code runs there] → Accepted; a spend limit on the key and the per-job and daily budgets bound the damage.
- [Comment-driven loops with a review bot] → Quiet window, automatic-round cap, per-job budget, daily budget.
- [Failing logs are only available for GitHub Actions checks] → Other providers give the builder the check name and URL; documented.
- [A full round after every CI failure is slow and costly] → Accepted for correctness: a CI fix is new code and gets the same gate and review.
- [Agent output files grow large] → They are per run and stay in the job folder; rotation is an open question below.
- [`flock` semantics on network filesystems] → The work directory must be a local volume; the deployment docs state it.
- [The rewrite touches every script at once] → Task groups are ordered so each lands working: publish checks and the event log first, then the runner, then the stages that depend on it.

## Migration Plan

1. Land in task-group order; each group leaves the factory usable.
2. `job.json` files from before the change load with defaults for the new fields (`budget_usd` none, no session id, no seen-comment ids).
   Jobs without `events.jsonl` display without a timeline.
3. Config gains `budget`, `publish`, `ci`, `pr_feedback`, `agents`, `triggers`, `server`, `deploy`, `forbidden_paths` and `env_passthrough`, all with defaults, so an existing `config.json` keeps working.
   `prices_usd_per_mtok` is ignored once cost comes from the event log.
4. `INSTALL.md`, `init-kollifactory` and `check-kollifactory` cover the new files and settings; existing installs update by re-running the install prompt.
5. Rollback is a git revert.
   Before rolling back, finish or reject any job in the `ci` stage, which older code does not know.

## Open Questions

- Default values: per-job budget, daily budget, agent timeout, CI timeout and grace, quiet window, automatic-round cap.
  They are config with defaults and can be tuned after first use.
- The exact header Jira sends its webhook secret in, which differs between admin webhooks and Automation rules; the handler will accept the form found during implementation.
- Whether saved agent output needs a size cap or rotation; to be decided from real sizes.
