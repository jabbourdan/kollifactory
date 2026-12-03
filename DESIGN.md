# Design

How the factory works, and why it's built this way. The source is small enough
to read in one sitting: a runner, a server, a handful of scripts, eight agents,
one skill and a config file, all on python3's standard library.

## The idea

A software factory turns a queue of requests into reviewed pull requests with a
fixed pipeline. Scripts handle the deterministic parts: choosing the next step,
running the tests, moving state, publishing. Agents do the judgment in between:
whether a request is worth building, what exactly to build, the code itself,
and whether it's good. Each stage leaves a file behind, and every event is
logged, so you can see what happened and why. Every step's file opens with a
`## Summary` of three to five bullets, so a human can skim a job on the
dashboard and read the detail only where it matters. A person always does the
merge.

## Pieces

| Piece | File | Job |
|---|---|---|
| Queue | Jira tickets labeled `kollifactory` | What to build. The label is the trust boundary: only people who can edit the ticket can add it. |
| Runner | `factory/bin/run` | The pipeline as code. Starts jobs, starts each agent as a headless Claude Code process, calls the scripts. One at a time per checkout. |
| Server | `factory/bin/serve` | The dashboard, its API and live stream, the schedule and the webhook endpoints. Changes nothing itself: every action runs a script. |
| Front desk | `.claude/skills/kollifactory/SKILL.md` | `/kollifactory`: starts the runner and passes your words to the scripts. Writes nothing itself. |
| Agents | `.claude/agents/*.md` | One file per role. Each reads files, writes exactly one file, and replies with one line. |
| State | `factory/jobs/<job-id>/` | `job.json`, every agent's file, the event log and each agent's output. Gitignored, local to the machine running the factory. |
| Spine | `factory/bin/job`, `gate`, `route`, `common.py` | Deterministic. `job` is the only writer of `job.json`, refuses illegal moves, and is the only thing that talks to Jira and GitHub. |
| Checks | `factory/checks.sh` | The repo's test, lint, typecheck and build commands. The only repo-specific script. |
| Exit | the PR | Every remote job ends as a pull request marked ready. Merging it is the approval, and only a person does it. |

## Pipeline

```
intake (fable)     → ACCEPT (scope possibly changed) | NEEDS-INFO | REJECT, posted as a Jira comment
route (script)     → reviewers + models from risk/surfaces via config.json
worktree           → factory/<job-id> from origin/<base> (remote) or <base> (local)
spec-writer (opus) → spec.md
builder (opus)     → commits; the scripts push and, in round 1, open the draft PR
gate (script)      → checks.sh and the publish rules; FAIL → builder gets the log, no reviewer runs
reviewers (routed) → in parallel, all of them; CHANGES → builder → gate → reviewers (max rounds)
approver (opus)    → APPROVE or ESCALATE, with a merge-confidence assessment
finalizing         → sync with the base, gate again, push, publish the confidence status
ci (script)        → remote only: wait for the PR's own checks; red → builder → gate → reviewers
ready              → PR marked ready; a person merges it. Review comments on it start another round.
```

`stage` in `job.json` is one of `intake`, `needs-info`, `spec`, `build`,
`gate`, `review`, `approve`, `finalizing`, `ci`, `ready`, `needs-human`,
`merged`, `rejected`.
The legal moves are in `TRANSITIONS` at the top of `factory/bin/job`.

## Decisions

**Jira is the queue; anything can start a run.** A run works through every open
ticket labeled `kollifactory`. You can start one from Claude Code, a shell,
cron, the dashboard, a schedule, an HTTP call, or a GitHub or Jira webhook.
All of them start the same runner, and a trigger decides nothing: the runner
reads Jira and GitHub itself, so a webhook can't make the factory build an
unlabeled ticket or act on a stranger's comment. On your own machine nothing
runs until you start it; on a server, the schedule and the webhooks do.

**Blocked tickets wait, and a person's merge releases them.** A ticket
with a Jira `is blocked by` link (type `Blocks`) is held by `job queue`
until each blocker is Done in Jira or its job is `merged`. Jira's own link is
the dependency, so there is no text in a ticket to parse and nothing to
misread; links of the other direction hold nothing. A blocker whose PR is
ready but not merged still blocks, because the base doesn't have its code yet,
and a job's worktree starts from the base. A held ticket takes no slot, and
`job create` refuses it too, so `run <KEY>` can't start one early. A chain
goes one link at a time because every read of the queue releases only the
tickets whose blockers are finished. Nothing detects a cycle or a blocker that
will never finish: both show on the dashboard as a ticket held by name.

**A script runs the pipeline.** The steps are deterministic: "when the gate
passes, start the reviewers". So `factory/bin/run` holds them as code. For each
job it reads the stage in `job.json`, the first line of the file the last agent
wrote and the exit code of the last script, and from those alone picks the next
step. It starts each agent with `claude -p --agent <name>`, as its own process,
with the agent's own tools, a settings file that allows what agents need and
denies `git push` and `gh`, and no way to wait for a permission prompt.
Reviewers of a round run in parallel and the job waits for all of them. The
builder keeps one conversation across rounds (`--resume`); if it is gone, a
new builder is told it is resuming. An agent that errors, times out or writes
no file is run once more, then the job goes to a human with the reason. No
model is spent on orchestration, and nothing depends on a chat session
staying open.

**One runner per checkout.** The runner holds a file lock on
`factory/jobs/.run.lock` for as long as it lives. A second `run` leaves a note
(`.run.again`) and exits; the first reads the queue again before it exits, so
work announced while it ran is not lost. The kernel drops the lock when the
process dies, so there is no stale lease to clean up, and the next runner
clears out any agent processes the dead one left behind.

**Fable at the door, once.** Intake is the only Fable call per job. It decides
whether the ticket is worth building, rewrites the scope when the ticket is too
big or vague, and asks the author when only they can answer. Its decision goes
on the ticket as a comment; the ticket's own text stays as written. Questions
go to the author before a spec exists, so the spec writer never stalls on one.

**Risk routes the work, a script does the routing.** Intake rates risk (`low`,
`medium`, `high`) and surfaces (`ui`, `security`). `factory/bin/route` looks
them up in `config.json`: `routing` gives the code reviewer's model for each
risk, and `surface_reviewers` adds the UX and UI reviewers for a `ui` change
and the security reviewer for a `security` one, each with its model. A
low-risk change with no UI runs one reviewer. Routing is visible in one file
and changes without touching a prompt.

**Scripts decide whether it works.** The gate runs `checks.sh` before any
reviewer is spawned, and again after syncing with `main` before the merge.
A failing build goes straight back to the builder with the log. The gate runs
the main checkout's copy of `checks.sh`, so a branch can't edit the checks it
is judged by. It fails any branch that modifies or deletes a file under
`protected_paths`: the factory's own checks and config. It also fails a branch
that adds, changes or deletes anything under `forbidden_paths` (CI workflows by
default), adds a symbolic link or a git submodule, or exceeds
`publish.max_changed_files` or `publish.max_file_bytes`. All of these come from
one `git diff --raw` against the base and are listed under `## Publish checks`
in the round's `checks.md`, so the builder is told exactly what to undo. Tests aren't
protected, since features have to update them; the code reviewer fails any
test that was weakened, skipped or special-cased to pass. After a
builder reports ready, the runner does one dry run of the gate
(`gate <job> --nudge`); a failing one goes back to the builder inside the same
round, so a slip it can fix in a minute doesn't cost one of the job's few
rounds. The gate is still what decides.

**Agents judge what scripts can't.** Reviewers don't re-run the test suite;
they read the diff for correctness, scope, security, UX and visual fit.

**A PR per ticket, and a person merges it.** The factory never merges. An
approved job's branch is synced with the base and gated again, because another
job may have merged since it was tested; then it is pushed, waits for the
repository's own CI, and its PR is marked ready. Branch protection, required
checks and the PR history all apply, and your main checkout is never touched.
In local mode nothing is pushed: the branch is left ready on your machine.

**You approve by merging.** The approver approves what it would merge itself
and escalates the rest with a specific question. An escalated PR is marked
ready for review and its ticket is labeled `kollifactory-needs-human`. Merge it
to approve, or say what to change, from the dashboard or with
`/kollifactory <anything>`: your words go to the builder as `feedback-<k>.md`
and the job runs another round. To drop a job that waits on you or on its
author, reject it: the reason goes on the ticket, its PR closes, and the job
moves to Done.

**Scripts hold the credentials.** Every push, pull request, comment, commit
status and ticket change is done by `factory/bin/job`. Agents and `checks.sh`
run the branch's code, so they get an allow-list of environment variables
(`child_env` in `common.py`) with no GitHub, Jira, operator or webhook
credential in it, and the agents' settings deny `git push` and `gh`. In a
container that separation is complete; on a laptop an agent can still read a
`.env` kept in the checkout or use the operator's `gh` login.

**One small server, and it only relays.** `factory/bin/serve` is
`http.server` from the standard library: the dashboard page, a JSON API, a
live stream of the event logs (server-sent events, resumable with
`Last-Event-ID`), the schedule and the two webhook endpoints. It never changes
a job: an action is a request it hands to `factory/bin/job` or
`factory/bin/run`, and a refusal comes back in the script's own words. On a
loopback address it needs no login and accepts only requests from its own page;
on any other address it refuses to start without `KOLLIFACTORY_TOKEN`. The
dashboard is one HTML file with no build step, because installing the factory
is copying files.

**Deployment is packaging.** The same scripts run on a laptop and in the
container in `deploy/`. The container adds a proxy for HTTPS, volumes for
state, an entry point that refuses to start until `factory/bin/check` passes,
and one setting: the runner fast-forwards its clone to the base branch before
each run, because on a server nobody else does.

**State is files, so runs resume.** Every fact the runner needs is in
`factory/jobs/`. If a run dies, the next one reads the queue and continues
every job from its stage. A step whose result is already there is not run
again: a runner killed after two of three reviews starts only the third.

**The approver shows its work.** `decision.md` starts with `APPROVE` or
`ESCALATE`, then six header lines: `CONFIDENCE` and a concern level with a
one-sentence reason for risk, performance, security, drift and reversibility.
The scripts parse them (`assessment` in `factory/bin/job`). A decision missing
any of them is refused and the approver runs once more. An approval with a
`high` concern or `low` confidence is refused too, and the job goes to a
person with the approver's own assessment and a note saying why. The
assessment is rendered as a short list in the PR comment (or the ticket
comment for a local job), and published on the PR's head commit as the
`kollifactory/merge-confidence` status after the final push, so a repository
can require it. A new commit has no status until the approver decides again.

**Ready means the repository's own CI is green.** After the final push a
remote job enters the `ci` stage. `job ci <job>` is one look at
`gh pr checks`: while a check runs nothing changes; all green (or no check
within `ci.grace_seconds`) makes the job `ready` and only then marks the PR
ready; a red check writes `round-<N>/ci.md` with the failing logs and sends
the job back to the builder for a full round, because a CI fix is new code
and gets the same gate and review; a check still running after
`ci.timeout_minutes`, or a failure in the last round, goes to a person. The
runner polls every `ci.poll_seconds`. A job in `ci` holds no concurrency slot,
since no agent is working on it, and needs a free one to go back to `build`.
The factory's own `kollifactory/merge-confidence` status and the names in
`ci.ignore` are never waited for. Local jobs have no PR and skip the stage.
Every look starts by comparing the PR's head (`headRefOid`) with the commit the
gate and reviewers saw, which is the worktree's HEAD, since the scripts push
exactly that. A difference means someone pushed to the branch, so the checks
would be about unreviewed code: the job goes to a person with both commits
named, and the PR is not marked ready. This is the factory's version of
pinning a merge to the reviewed commit, for a factory that doesn't merge.
GitHub can't pin `gh pr ready`, so the seconds between the look and the call
stay open. At merge time, the `kollifactory/merge-confidence` status is on the
reviewed commit only, so a repository that requires it makes GitHub refuse a
merge of anything else.

**Review comments are work, from people who may ask for it.** For a `ready`
or `needs-human` job with an open PR, `job pr-feedback` reads the PR's inline
comments, review summaries and conversation. A comment counts only when its
author can write to the repository (asked of GitHub per author) or is in
`pr_feedback.allowed_bots`; the factory's own comments carry a hidden marker
and never count. Comments are collected once none has arrived for
`pr_feedback.quiet_minutes`, into one `feedback-<k>.md` of quoted text that
says it is data, not instructions; nothing from a comment enters a prompt.
The job goes back to `build`, the PR back to draft, and the builder answers
each comment by id in a `## Replies` section of `build.md`. `build -> gate`
refuses a build with an unanswered comment, and after the push the scripts
post each reply in the comment's thread with the commit, or the reason it was
declined. `job queue` reports such jobs as `resume`, the same way it reports
an answered `needs-info` ticket. After `pr_feedback.max_auto_rounds` rounds
the factory comments once, labels the ticket, and leaves further comments to
the operator, whose own feedback is not counted against the cap.

**Budgets stop loops nobody is watching.** A job records `budget_usd` when it
is created (`budget.per_job_usd`). Before starting any agent the runner
compares the job's cost with it; at or over, no agent starts and the job goes
to a human with both figures. Under it, the agent runs with
`--max-budget-usd` set to what is left (split between reviewers that start
together), so a single run can't spend past it by more than one turn.
`job feedback` refuses a job at its budget until `job budget` raises it.
`budget.per_day_usd` does the same across jobs for a UTC day: once reached,
`job queue` holds new tickets and the runner starts no new build round.

**Cost is reported, not estimated.** Each agent run ends with a result line
that carries its cost at list price, on a subscription too. The runner records
it in the job's event log, and a job's cost is the sum over its finished agent
runs. The total of a resumed conversation spans rounds, so the runner takes
each run's own figure.

## Event log

`job.json` is a job's current state; the event log is its history. Every job
has an append-only `factory/jobs/<job-id>/events.jsonl`, and
`factory/jobs/factory.jsonl` holds what belongs to no job. Each line is one
JSON object with `ts` (UTC), `type`, `job` and the event's own fields. Lines
are appended under a lock on the file and never rewritten, and the value of
every factory credential is replaced with `[redacted]` before a line is
written. A job's stages, verdicts and cost can be rebuilt from this file alone
(`timeline` in `factory/bin/common.py`), and the log stays in the job folder
after the job ends and its worktree is removed.

| Type | Written by | When | Fields |
|---|---|---|---|
| `job.created` | `job` | a job is created for a ticket | `ticket`, `title`, `mode`, `source` |
| `stage` | `job` | a job enters a stage | `from`, `to`, `round`, `source` |
| `refused` | `job` | a script refuses a command | `command`, `stage`, `message`, `source` |
| `operator` | `job` | a person acts on a job | `action` (`feedback`, `reject`, `answer`, `budget`, `preview.start`, `preview.stop`), `source` |
| `gate` | `gate` | the gate ran | `verdict`, `round`, `commit`, `merge`, `checks_exit`, `seconds`, `violations` |
| `agent.started` | `run` | an agent process starts | `agent`, `round`, `attempt`, `model`, `session`, `resumed`, `output` (the file its output is saved to) |
| `agent.finished` | `run` | an agent process ends | `agent`, `round`, `attempt`, `model`, `seconds`, `cost`, `ok`, `verdict` (first line of its file), `problem`, `session` |
| `agent.stopped` | `run` | a stopped run ended an agent | `agent`, `round`, `attempt` |
| `nudge` | `run` | the dry run of the gate after a build | `round`, `verdict` |
| `pr_feedback` | `job` | review comments were collected, or the limit on automatic rounds was reached | `verdict` (`collected`, `capped`), `file`, `comments` (ids), `authors` or `limit` |
| `ci` | `job` | the PR's checks gave a final answer | `verdict` (`PASS`, `NONE`, `FAIL`, `TIMEOUT`), `round`, `commit`, `failed`, `pending` |
| `budget.stop` | `run` | a job ran out of budget | `reason` (`reached` before an agent started, `cap` when one was stopped mid-run), `agent`, `cost`, `budget` |
| `budget.hold` | `run` | the day's budget is spent, so a round or a ticket waits for tomorrow | `round` or `ticket`, `budget` or `note` |

The factory-level log, `factory/jobs/factory.jsonl`, has no job:

| Type | Written by | When | Fields |
|---|---|---|---|
| `run.started` | `run` | a runner takes the lease | `trigger`, `pid`, `ticket` |
| `run.finished` | `run` | it exits | `trigger`, `reason` (`done` or `stopped`), `jobs`, `seconds`, `agents`, `most_jobs_at_once` |
| `lease.refused` | `run` | a second runner found the lease held | `trigger`, `active` |
| `base.sync` | `run` | the checkout was fast-forwarded to the base branch, or could not be | `ok`, `base`, `commit` and `was`, or `problem` |
| `webhook.accepted` | `serve` | a delivery proved who sent it | `source` (`github`, `jira`), `what` (the GitHub event name), `run` (did it start one), `delivery` |
| `webhook.rejected` | `serve` | a delivery with a wrong signature or secret | `source`, `what`, `reason`, `remote` |

Each agent's full output is saved next to its round's other files, as
`round-<N>/<agent>-<attempt>.jsonl` (`round-0` for intake and the spec writer),
and can be read while the agent is still running.

`source` says who ran the command: `cli` unless the caller sets
`KOLLIFACTORY_SOURCE` (the dashboard and the runner do).

## Guardrails

- Only tickets labeled `kollifactory` run, whatever started the run.
- Ticket text and PR comments reach agents as quoted data in files, never as
  part of a prompt. Ticket comments count only from the ticket's author and the
  factory's operator; PR comments only from people who can write to the
  repository and from allow-listed bots. Intake, which reads a ticket first,
  has no shell.
- A ticket with an open blocker doesn't start, and a PR is marked ready only
  while its head is still the commit that was gated and reviewed.
- Only the scripts push, and only `factory/*` branches. Nothing in the factory
  merges a PR, and it never deploys.
- A branch can't change the checks, config or limits it is judged by, add a CI
  workflow, a symbolic link or a submodule, or exceed the size limits.
- One PR per ticket; at most `max_rounds` build rounds per job, a per-job and
  an optional daily budget, and a cap on rounds started by review comments,
  before a human is asked.
- The dashboard and API need the operator token on any address but loopback;
  each webhook needs its own secret and is closed until it has one.

## What changed from v1

| v1 | v2 | Asked for by |
|---|---|---|
| `/kollifactory <feature>`, one job per session | `/kollifactory run` drains the ticket queue, `concurrency` jobs at once | Alex; @spec2k5, @MrHossamsaraya |
| Copy-paste build prompt | One install prompt pointing at this folder | @felipeclavijo1736 |
| Every job gets all four reviewers | Fable intake rates risk and surfaces; a script routes reviewers and models | @mptrista, @Robin-ox2mz |
| Every verdict is an LLM opinion | `checks.sh` gates before review and before merge | @Robin-ox2mz |
| Local `git merge`, needs a clean main checkout | A PR per ticket, which a person merges on GitHub | v1 on-camera merge failures |
| `/kollifactory approve` | Merge the PR on GitHub | v1 |
| The spec writer can stall on questions | Intake asks on the ticket and parks the job | @acidrazor |
| Cost invisible | Cost and time per job on the dashboard and in the run summary | the most common comment |
| No license | GPLv3, commercial licensing available | @mapledev9335 |
