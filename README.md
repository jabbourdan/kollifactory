# Kollifactory

**Jira tickets in, pull requests out. You do the merging.**

Kollifactory is an open-source software factory for Claude Code. Label a Jira
ticket `kollifactory`, run `/kollifactory run`, and a team of agents decides
whether it's worth building, writes a spec, builds it, tests it with your own
checks, reviews it, and opens a GitHub pull request. The factory never merges:
an approved PR is marked ready, and you merge it.

![The Kollifactory dashboard: one card per job, moving from intake to done](docs/images/dashboard-board.png)

It works on any project Claude Code can open, in any language. Your own test,
lint and build commands are the gate, so the factory holds its work to the same
bar as yours.

**Contents:** [What you need](#what-you-need) · [Install](#install) ·
[The loop](#the-loop) · [Local or remote](#local-or-remote) ·
[Commands](#commands) · [Triggers](#triggers) · [Dashboard](#dashboard) ·
[Deploying](docs/deploy.md) ·
[The example jobs](#the-example-jobs) · [Cost and safety](#cost-and-safety) ·
[Contributing](#contributing)

## What you need

| | |
|---|---|
| **Claude Code** | 2.1.334 or later |
| **python3** | 3.9 or later. Runs the factory scripts and serves the dashboard; nothing to install |
| **Jira** | an API token for the site your tickets live on |
| **GitHub** | an authenticated [`gh`](https://cli.github.com/) that can push to the repo. Not needed in [local mode](#local-or-remote). |

No Jira yet? You can still look around: copy `examples/jobs/` to
`factory/jobs/` and open the [dashboard](#dashboard).

## Install

Open Claude Code in your project and paste:

```text
Install Kollifactory in this project. Follow
https://raw.githubusercontent.com/jabbourdan/kollifactory/main/INSTALL.md
from start to finish: copy the files, then set it up with me step by step
(local or remote, .env, Jira, checks, app preview), then run the check and tell
me what is left before I can run /kollifactory run.
```

Your agent reads [`INSTALL.md`](INSTALL.md), copies the skill, agents, scripts
and dashboard, fills `factory/checks.sh` with your project's real test, lint,
typecheck and build commands, tailors the reviewers to your stack, and checks
that `checks.sh` passes on `main`.

For Jira, set `JIRA_EMAIL` and `JIRA_API_TOKEN` (or `JIRA_TOKEN`) in your
environment, in a gitignored `.env` at the repo root (start from
[`.env.example`](.env.example)), or in `~/.jira-token`, and set `jira.base_url`
in `factory/config.json`. The installer walks you through this, and
`/check-kollifactory` tells you what is still missing.

## The loop

```
Jira tickets labeled `kollifactory`
        │
        ▼
intake (fable) ── NEEDS-INFO → asks the author on the ticket, waits for a reply
        │         REJECT     → says why on the ticket, removes the label
        ▼ ACCEPT, maybe rescoped; rates risk + surfaces; ticket → In Progress
route (script)    picks reviewers and models from config.json
        ▼
spec-writer (opus) → spec.md
        ▼
builder (opus) → commits; the scripts push and open a draft PR "<KEY>: <title>"
        ▼            ▲
gate (script) ─FAIL──┤  factory/checks.sh; no reviewer runs on a failing build
        ▼ PASS       │
reviewers ─CHANGES───┘  code (haiku | sonnet), + ux & ui on UI changes, + security
        ▼ all PASS
approver (opus) ── APPROVE  → sync with main, gate again, push
        │       └─ ESCALATE → PR ready for you, ticket labeled kollifactory-needs-human
        ▼
ci (script) ── red ──→ back to the builder with the failing logs, then gate and review again
        ▼ green       (remote mode only; a repository without CI goes straight through)
PR marked ready; you merge it
```

After the final push a remote job waits in the `ci` stage for the pull
request's own checks, and the PR stays a draft until they are green. A red
check costs a round: the builder gets the names of the failed checks and their
failing logs in `round-<N>/ci.md` (logs are fetched for GitHub Actions; for
other CI the builder gets the check's name, what its status says, and its link). A job waiting on CI
takes no `concurrency` slot.

Each time it looks, the factory also checks that the PR still points at the
commit the gate and the reviewers saw. If someone pushed to `factory/<job-id>`
after the factory's last push, the job goes to you instead of being marked
ready: the checks and the PR would no longer be about the code that was
reviewed. Merge the PR if you want those commits, or reject the job. To have
GitHub enforce the same when you merge, require the `kollifactory/merge-confidence`
status: it is published on the reviewed commit only.

A ticket can wait for another. On the dependent ticket, add a Jira link
"is blocked by" (the `Blocks` link type) to the ticket it needs first. The
runner holds the dependent ticket, and the dashboard says why, until every
blocker is Done in Jira or its PR has been merged. A blocker does not need the
`kollifactory` label. A held ticket takes no `concurrency` slot, and a chain
goes one link at a time: each run starts the tickets whose blockers are
finished, so the ones that depend on a PR start on the first run after you
merge it. A blocker that is never merged keeps its dependents held, so reject
it or finish it by hand.

A ready PR keeps being looked after. When someone with write access to the
repository, or a bot you list in `pr_feedback.allowed_bots`, leaves review
comments on it, the next run collects them into a feedback file and sends the
job back to the builder. The builder fixes each comment or declines it with a
reason, and the factory answers every one on the PR, in its own thread, naming
the commit. Comments from anyone else are ignored and never shown to an agent.
The factory waits until comments have stopped arriving for
`pr_feedback.quiet_minutes` (5), so a review in progress is handled in one
round, and it runs at most `pr_feedback.max_auto_rounds` (3) such rounds per
job before it stops and asks you. Set `pr_feedback.enabled` to `false` to turn
this off. In `factory/config.json`, `ci.ignore` lists checks
not to wait for, `ci.grace_seconds` (90) is how long to wait for a first check
to appear before deciding the repository has no CI, and `ci.timeout_minutes`
(60) is when a check that never finishes sends the job to you.

A script, `factory/bin/run`, drives every job, `concurrency` at a time
(default 3). It starts each agent as its own headless Claude Code process and
decides the next step from files and exit codes alone, so no model is spent on
orchestration. Each job gets its own git worktree and branch. All state lives
in `factory/jobs/`, so if a run dies, the next one picks every job back up
without redoing finished steps. An agent that fails is run once more; after a
second failure the job goes to you with the reason.

## Local or remote

Set `"mode"` in `factory/config.json`, or pick per ticket with
`/kollifactory run <KEY> local` (or `remote`):

- **remote** (default): the branch is pushed and a GitHub PR is opened. When
  approved, the PR is marked ready and you merge it on GitHub.
- **local**: nothing is pushed and there is no PR. When approved, the branch
  `factory/<job-id>` is ready on your machine and you merge it with `git merge`.
  Local mode needs no GitHub remote.

Either way each job is a full copy of the project in `.worktrees/<job-id>`,
which you can open and run. When a job is ready, the factory starts the app
from that folder: set `preview.command` in `factory/config.json` (for example
`npm run dev -- --port {port}`) and, if a fresh folder needs it,
`preview.setup` (for example `npm ci`). The dashboard shows the folder and a
link to the running app. `factory/bin/job preview <job> start|stop` runs or
stops it by hand.

## Commands

```
/init-kollifactory          guided setup: local or remote, .env, Jira, checks, app preview
/check-kollifactory         is everything configured? says what to fix (read-only)
/kollifactory run           build every open `kollifactory` ticket, `concurrency` at a time; also resumes
/kollifactory run <KEY>     one Jira ticket now (e.g. WBI-12); add `local` or `remote` to pick the mode
/kollifactory <anything>    talk to the factory: ask about jobs, give feedback, file a feature, stop a run
```

The slash commands start the runner for you. You can also start it from any
shell, a cron line or a script, without Claude Code open:

```
factory/bin/run             every open `kollifactory` ticket; also resumes
factory/bin/run <KEY>       one ticket; add --local or --remote
factory/bin/run --status    is a runner active?
factory/bin/run --stop      stop it; every job continues on the next run
```

Only one runner works on a checkout at a time. A second one tells the first to
look for new work, and exits.

## Triggers

Everything that starts a run starts the same runner, and the factory's log
records which it was. A trigger decides nothing: the runner reads Jira and
GitHub itself, so only tickets labeled `kollifactory` are built and only
comments from people with write access are acted on, whatever a trigger said.

| Trigger | How |
|---|---|
| You, in Claude Code | `/kollifactory run` |
| A shell | `factory/bin/run` |
| cron, with no server | `crontab -e`, then `*/15 * * * * cd /path/to/project && factory/bin/run --trigger cron >> factory/jobs/run.log 2>&1` |
| The dashboard | the **Run** button, with [`factory/bin/serve`](#dashboard) running |
| A schedule | set `triggers.schedule_minutes` in `factory/config.json`; the server starts a run at that interval |
| An HTTP call | `curl -X POST -H "Authorization: Bearer $KOLLIFACTORY_TOKEN" https://<host>/api/run` (add `-d '{"ticket":"WBI-12"}'` for one ticket) |
| GitHub | a webhook to `https://<host>/hooks/github`, content type `application/json`, secret = `KOLLIFACTORY_GITHUB_WEBHOOK_SECRET`, events: check runs, check suites, statuses, pull requests, pull request reviews, review comments, issue comments |
| Jira | a webhook to `https://<host>/hooks/jira` with secret = `KOLLIFACTORY_JIRA_WEBHOOK_SECRET`; or an Automation rule "Send web request" with the header `X-Kollifactory-Secret: <the secret>` |

The schedule, the HTTP call and the webhooks need the server
(`factory/bin/serve`). A webhook endpoint rejects every delivery until its
secret is set, and a delivery with a wrong signature is rejected and logged.
Duplicate and repeated deliveries are harmless: they find a run active, or
find nothing to do. A run with nothing to do starts no agent.

You approve by merging the PR on GitHub; the Jira ticket stays In Progress
until you move it. To change a ready or escalated PR, tell the
factory what you want with `/kollifactory`. To drop a job that waits on you or on
its author, tell the factory to reject it.

## What's in here

```
.claude/
  skills/kollifactory/SKILL.md  the front desk: starts the runner, talks to you about its jobs
  agents/
    intake.md                 fable    worth building? at what scope? risk + surfaces
    spec-writer.md            opus     spec.md
    builder.md                opus     code, commits, build.md
    reviewer-code.md          routed   correctness, simplicity, tests
    reviewer-security.md      opus     only when intake flags `security`
    reviewer-ux.md            sonnet   only when intake flags `ui`
    reviewer-ui.md            haiku    only when intake flags `ui`
    approver.md               opus     APPROVE or ESCALATE
factory/
  config.json                 concurrency, rounds, labels, routing, publish rules
  agent-settings.json         what the agents' tools may and may not do
  checks.sh                   your repo's checks (the installer fills it in)
  bin/run                     the runner: the pipeline as code, one at a time per checkout
  bin/serve                   the dashboard, its API and live stream, and the webhook endpoints
  bin/job                     the only writer of job.json; refuses illegal moves; talks to Jira; pushes and opens the PR
  bin/common.py               shared by the scripts: config defaults, the event log, child environments
  bin/gate                    runs checks.sh in a job's worktree → round-N/checks.md
  bin/route                   risk + surfaces → the job's reviewers and models
  dashboard.html              the board
  tests/                      the test suite: python3 -m unittest discover factory/tests
deploy/                       the container recipe for an always-on machine
docs/deploy.md                how to deploy it
examples/jobs/                finished jobs from a real run
docs/images/                  the screenshots in this README
INSTALL.md                    instructions for the installing agent
DESIGN.md                     how it works and why
```

[`DESIGN.md`](DESIGN.md) explains each decision.

## Dashboard

```bash
factory/bin/serve
```

Open <http://127.0.0.1:8765/>. Each job is a card with its ticket and PR, a row
of gate, review and CI chips per round, the agent working on it right now, its
risk, its cost against its budget, and its time. Above the board are the
tickets that have not started yet, with the reason when one is held back, and
at the top whether a run is active, what started it, and the buttons to start
and stop one. The page updates itself as things happen; nothing needs a
reload. To see the example jobs, copy `examples/jobs/` to `factory/jobs/` first.

Click a card to open the job. Its **timeline** is everything that happened to
it, in order: each stage, each agent with how long it took and what it cost,
each gate and CI result, every refusal with its reason, and everything you did.
From the same panel you can give feedback, reject the job, answer intake's
question, change its budget, and start or stop its app. A refusal is shown
with the script's own message.

![An open job: its timeline, the files each step wrote, and each agent's run](docs/images/dashboard-job.png)

Every file a step wrote opens with a short summary. The approver's decision
shows its merge-confidence assessment as a table:

![The approver's decision with its merge-confidence assessment](docs/images/dashboard-decision.png)

Under **Agent runs** is everything each agent said and did, live while it is
still working. `?job=<id>&file=<path>` in the address opens a job and one of
its files directly, so a link can point at exactly what you mean.

There is also a sortable list view and a light theme, and the page works on a
phone and with the keyboard alone:

![The list view in the light theme](docs/images/dashboard-list-light.png)

On your own machine the server listens on `127.0.0.1` and needs no login. To
reach it from anywhere else, set `KOLLIFACTORY_TOKEN` (the page then asks for
it once) and see [Deploying](docs/deploy.md); the server refuses to listen on
any other address without a token. It uses only python3's standard library.

Cost is the list price of each job's agents, as each agent run reports it. On a
subscription plan it shows where the spend goes, not what you're billed. The
runner itself is a script and costs nothing.

## The example jobs

They come from a test run on a small private calculator repo, with
`concurrency: 2` and every agent on Haiku to keep it cheap.

- **001-add-a-subtract-function**: low risk, no UI, so only the code reviewer
  ran. Approved and merged through its PR.
- **002-show-a-history-of**: a UI change, so the UX and UI reviewers ran too.
  Merged.
- **003-add-multiply-divide-power**: intake cut an oversized "scientific
  calculator" issue down to three functions. The gate failed round 1 because
  the builder edited a protected test file, and the job went to a human after
  three rounds.
- **005-add-a-crypto-miner**: rejected at intake.

## Cost and safety

- It opens real PRs (it never merges them) and runs on your Claude plan. Start with
  `concurrency: 1` and read every PR until you trust it.
- Every decision comes with a merge-confidence assessment: the approver rates
  risk, performance, security, drift from the spec and reversibility as a
  low, medium or high concern, each with a reason, and gives an overall
  confidence. It is posted on the PR and published as the
  `kollifactory/merge-confidence` commit status (success for an approval,
  failure for an escalation), which you can require in branch protection. An
  approval with a high concern or low confidence does not stand: the job
  comes to you instead.
- Every job has a budget, `budget.per_job_usd` in `factory/config.json` (20
  dollars unless you change it; `null` for none). No agent starts once a job's
  cost has reached it, each agent run is capped at what is left, and the job
  goes to you with the figures. Raise it with
  `factory/bin/job budget <KEY> <dollars>`, then give feedback to continue.
  `budget.per_day_usd` caps a whole UTC day across jobs: once it is reached no
  new job and no new build round starts until tomorrow. It is off (`null`)
  by default.
- Intake runs on Fable once per ticket. Depending on your plan, Fable can bill
  to usage credits rather than your plan's included usage.
- Only Jira tickets labeled `kollifactory` run. Ticket text reaches the agents
  as quoted data, never as their instructions.
- The factory pushes only `factory/*` branches, never merges, and never deploys.
- Agents and your checks never get the factory's credentials. The scripts do
  every push, pull request and Jira write; agents and `checks.sh` run with a
  short allow-list of environment variables, plus the names you add to
  `env_passthrough` in `factory/config.json` (a package registry token, for
  example). On your own machine an agent can still read a `.env` kept in the
  checkout or use your `gh` login, so the separation is complete only where
  the credentials exist in the environment alone, as in a container.
- The gate fails a branch that breaks a publish rule, even when its checks
  pass: it may not add or change a CI workflow (`forbidden_paths`), change the
  factory's own checks and config (`protected_paths`), add a symbolic link or
  a git submodule, change more than 200 files (`publish.max_changed_files`) or
  add a file over 1 MB (`publish.max_file_bytes`). The rules live in
  `factory/config.json` and are read from your main checkout, so a branch
  can't relax them for itself.

## Contributing

Contributions are welcome, from a typo fix to a new reviewer.

- **Found a bug or have an idea?** Open an
  [issue](https://github.com/jabbourdan/kollifactory/issues). For a bug, say
  what you ran, what you expected and what happened; the job's folder in
  `factory/jobs/` usually holds the answer.
- **Want to change something?** Fork the repo, make your change on a branch and
  open a pull request. Small, focused PRs are the easiest to review. Run the
  tests first: `python3 -m unittest discover factory/tests`. They need nothing
  but python3 and git: GitHub, Jira and Claude are stubbed. With Node and
  puppeteer installed, the same command also checks the dashboard in a real
  browser.
- **Not sure where to start?** [`DESIGN.md`](DESIGN.md) explains how the pieces
  fit and why. The agents are plain Markdown files in `.claude/agents/`, so
  changing how one behaves is a matter of editing its prompt.
- **Stuck on setup?** Run `/check-kollifactory` and include its output in your
  issue.

