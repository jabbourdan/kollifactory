# Tasks

## 1. Spike: headless agents

- [x] 1.1 Run the `intake` agent with `claude -p --agent intake` against one example job folder and verify it writes `intake.md` and exits without any permission prompt
- [x] 1.2 Run the `builder` agent headless for two rounds with a stored session id and `--resume`, and verify the second round's output shows it remembers the first
- [x] 1.3 Capture `--output-format stream-json` for one run and verify the final line carries cost, duration and an error flag; record the field names in `design.md` D2
- [x] 1.4 Run an agent with `--max-budget-usd` set below its need and verify it stops and reports the cap; record how the stop is reported in `design.md` D7
- [x] 1.5 Verify the agent's `tools:` frontmatter and a `--settings` permission file deny a disallowed tool call without waiting for input
- [x] 1.6 Verify which environment variable carries a Claude credential for a non-interactive run and record it in `design.md` D13
- [x] 1.7 If any of 1.1 to 1.5 fails, switch D2 to its documented fallback, repeat the failed check, and update `design.md` with the result

## 2. Test harness and shared module

- [x] 2.1 Add `factory/tests/` with a stdlib `unittest` fixture that builds a temporary git repository with a bare remote and a factory folder, and verify `python3 -m unittest discover factory/tests` runs and passes with one smoke test
- [x] 2.2 Add stub `gh`, `claude` and Jira endpoints the fixture puts first on `PATH` or serves locally, scripted per test, and verify a test can assert the calls each stub received
- [x] 2.3 Create `factory/bin/common.py` with config loading (defaults for every new key) and move the duplicated config and path code of `job`, `gate` and `route` into it; verify the three scripts' help output and the existing example jobs still load
- [x] 2.4 Add a GitHub Actions workflow that runs the test suite on pull requests to this repository and verify it passes on the branch
- [x] 2.5 Exclude `factory/tests/` from the files `INSTALL.md` tells an installer to copy and verify the install instructions list still matches the repository

## 3. Publish safety

- [x] 3.1 Add `forbidden_paths`, `publish.max_changed_files` and `publish.max_file_bytes` to the config defaults, with CI workflow files forbidden by default, and verify `factory/bin/check` reports them
- [x] 3.2 Derive forbidden-path, symlink, submodule, file-count and file-size violations in `gate` from one `git diff --raw` against the base, and verify a unit test per violation type fails the gate and names the offending path
- [x] 3.3 List violations under their own heading in `checks.md` and `merge-checks.md`, and verify a branch with a failing check and a violation reports both
- [x] 3.4 Verify with a test that a branch editing the config to raise a limit still fails on the original limit
- [x] 3.5 Document publish checks in `README.md` (Cost and safety) and `DESIGN.md`, and verify the documented config keys match the defaults

## 4. Event log

- [x] 4.1 Add event append to `common.py` (one JSON line, `O_APPEND`, under a lock on the log file) and the factory-level log, and verify concurrent appends from two processes produce only whole lines
- [x] 4.2 Emit events from `job` for every stage change, every refusal with its message, and every operator command, and verify a test job's log lists its stages in order
- [x] 4.3 Emit gate results from `gate` and verify PASS and FAIL entries carry the commit and the violations
- [x] 4.4 Add credential redaction to `common.py` and verify a test that writes a known credential value into event data and into output finds only the redaction marker on disk
- [x] 4.5 Verify with a test that a job's stage sequence, verdicts and costs can be rebuilt from `events.jsonl` alone
- [x] 4.6 Document the event types and file layout in `DESIGN.md` and verify every type the code emits is listed

## 5. Scripts hold the credentials

- [x] 5.1 Move the push and the first-round draft PR creation into `job advance <job> gate`, and verify a test where the builder only commits ends with the branch on the remote and one draft PR
- [x] 5.2 Remove push and `gh` instructions from `builder.md`, delete `factory/bin/with-env`, and verify no agent file or script still references it
- [x] 5.3 Build child environments from an allow-list plus `env_passthrough` in `gate`, and verify a `checks.sh` that prints its environment shows no GitHub, Jira, operator or webhook credential
- [x] 5.4 Update `README.md`, `INSTALL.md` and `.env.example` for where credentials are read and what agents can no longer do, and verify the documented steps on a fresh clone

## 6. Runner

- [x] 6.1 Create `factory/bin/run` with the run lease (`flock` on `factory/jobs/.run.lock`) and the nudge file, and verify a second runner exits naming the first and a killed runner's lease is taken over
- [x] 6.2 Implement agent launch: header prompt, routed model, scrubbed environment, redacted stream saved to `round-N/<agent>-<attempt>.jsonl`, start and finish events with cost and duration; verify against the stub `claude`
- [x] 6.3 Implement `step(job)` for intake, route, spec, build, gate and review exactly as `SKILL.md` describes them today, and verify a stubbed end-to-end test reaches `approve` with the right files read at each step
- [x] 6.4 Run a round's reviewers in parallel and advance only when all have finished; verify a test with three reviewers of different durations
- [x] 6.5 Enforce `concurrency` across jobs and verify a test with three tickets and `concurrency` 2 never has agents of three jobs running at once
- [x] 6.6 Store the builder's session id in `job.json`, resume it each round, and fall back to a fresh builder told it is resuming; verify both paths against the stub
- [x] 6.7 Retry a failed, timed-out or file-less agent once, then move the job to `needs-human` with the reason; verify each failure kind
- [x] 6.8 Skip steps whose output already exists for the current round on resume, and verify a runner killed after two of three reviews starts only the third
- [x] 6.9 Handle stop signals: end child process groups, release the lease, leave jobs resumable; verify with a test that signals the runner mid-build
- [x] 6.10 Accept a ticket key and `--local` or `--remote`, refuse an unlabeled ticket, and verify each case
- [x] 6.11 Remove the builder's frontmatter stop hook and `gate --hook`, have the runner run the checks once after a builder reports ready and resume the builder with the log inside the same round on failure, and verify the builder is told about failing checks before the gate decides
- [x] 6.12 Rewrite `.claude/skills/kollifactory/SKILL.md` as a front-end that starts the runner and keeps the conversational commands, and verify `/kollifactory run` on a test repository completes one real ticket
- [x] 6.13 Compute job cost from `agent.finished` events, remove the transcript scan, and verify `job summary` matches the sum of the events
- [x] 6.14 Update `README.md` (The loop, Commands), `DESIGN.md` and `INSTALL.md` for the runner, and verify every documented command runs as written

## 7. Job budget

- [x] 7.1 Record `budget_usd` on job creation from `budget.per_job_usd` and add `job budget <job> <usd>`; verify both with tests
- [x] 7.2 Refuse to start an agent when cost has reached the budget, move the job to `needs-human` with cost and budget in the reason, and pass the remainder as the agent's cap; verify with stubbed costs
- [x] 7.3 Treat an agent stopped by its cap as a budget stop, log it, and verify the job is `needs-human`
- [x] 7.4 Make `job feedback` refuse a budget-stopped job until its budget is above its cost, and verify refusal and acceptance
- [x] 7.5 Enforce `budget.per_day_usd` across jobs, show held tickets in the queue, and verify with stubbed costs on both sides of a UTC day boundary
- [x] 7.6 Document budgets in `README.md` (Cost and safety) and verify the keys match the defaults

## 8. Merge confidence

- [x] 8.1 Extend `approver.md` with the five dimensions, their levels and reasons, and the overall confidence as decision header lines; verify one real approver run produces a parseable decision
- [x] 8.2 Make `approve -> finalizing` refuse an incomplete decision and an approval with a `high` dimension or `low` confidence, re-run the approver once for an incomplete one, and verify each refusal
- [x] 8.3 Render the assessment in the `ready` and `needs-human` comments on the PR, or on the ticket for local jobs, and verify the comment body in a test
- [x] 8.4 Publish the `kollifactory/merge-confidence` commit status after the final push and on escalation, and verify the stub `gh` received success and failure for the right commits
- [x] 8.5 Update the example jobs' `decision.md` files to the new format and document the status in `README.md`; verify the dashboard still opens the examples

## 9. CI repair

- [x] 9.1 Add the `ci` stage to `TRANSITIONS`, exclude it from the concurrency count, require a slot for `ci -> build`, and verify the legal and refused moves
- [x] 9.2 Implement `job ci <job>`: read the PR's checks, ignore `ci.ignore` and the factory's own status, write `round-N/ci.md` with a `CI:` first line, and save failing logs; verify PASS, FAIL, PENDING and NONE against the stub
- [x] 9.3 Send remote jobs through `ci` in `job ready`, keep the PR a draft until green, and keep local jobs going straight to `ready`; verify both modes
- [x] 9.4 Poll jobs in `ci` from the runner every `ci.poll_seconds`, apply `ci.grace_seconds` and `ci.timeout_minutes`, and verify no-CI, slow-CI and stuck-CI tests
- [x] 9.5 Return a failed job to `build` with the CI report in the builder's instructions, or to `needs-human` in the last round, and verify both
- [ ] 9.6 Verify end to end on a test repository with a real failing GitHub Actions check that the builder fixes it and the PR becomes ready only after the check is green
- [x] 9.7 Document the stage in `README.md` (The loop) and `DESIGN.md`, including that failing logs need GitHub Actions; verify the diagram matches `TRANSITIONS`

## 10. PR feedback

- [x] 10.1 Implement `job pr-feedback <job>`: fetch reviews, inline comments and conversation comments, keep only write-access authors and `pr_feedback.allowed_bots`, drop factory comments, and track seen ids in `job.json`; verify each author kind in tests
- [x] 10.2 Apply the quiet window and write one quoted `feedback-<k>.md` per batch with a `source` line and the data-not-instructions notice; verify batching and that comment text reaches no prompt
- [x] 10.3 Report jobs with collectable comments as `resume` in `job queue`, move them to `build`, and return the PR to draft; verify for `ready` and `needs-human` jobs and for merged or closed PRs
- [x] 10.4 Add the `## Replies` section to `builder.md`, refuse `build -> gate` when a collected comment has no entry, and post each reply in its thread after the push; verify fixed and declined replies
- [x] 10.5 Enforce `pr_feedback.max_auto_rounds`, label the ticket and comment once when it is reached, and keep operator feedback outside the cap; verify with tests
- [x] 10.6 Honor `pr_feedback.enabled` and verify nothing is collected when it is false
- [ ] 10.7 Verify end to end on a test repository that a collaborator's inline comment leads to a commit and a threaded reply, and an outside user's comment leads to nothing
- [x] 10.8 Document PR feedback and its trust rule in `README.md` and `DESIGN.md` and verify the keys match the defaults

## 11. Server and API

- [x] 11.1 Create `factory/bin/serve` on `ThreadingHTTPServer`, loopback by default, serving the dashboard page and `/healthz`; verify it starts with python3 alone and health returns no job data
- [x] 11.2 Add `job queue --json` and the read endpoints (state, events, files, file) with path resolution confined to `factory/jobs/`; verify a traversal request for `.env` is refused
- [x] 11.3 Add the event stream with `Last-Event-ID` resume and the per-agent output stream, and verify a client that reconnects receives the events it missed
- [x] 11.4 Add the action endpoints as thin calls to `job` and `run`, returning the script's message on refusal; verify each action and one refusal
- [x] 11.5 Add the operator token: bearer header, login form to cookie, refusal to bind a non-loopback address without a token, `Origin` and `Host` checks; verify each rule with a request test
- [x] 11.6 Replace the `python3 -m http.server` instructions in `README.md` and `INSTALL.md` and verify the documented command opens the dashboard

## 12. Run triggers

- [x] 12.1 Add `--trigger <name>` to `run`, record it in the factory log, and nudge instead of starting when the lease is held; verify the active runner picks up a ticket announced by the nudge
- [x] 12.2 Add the schedule thread for `triggers.schedule_minutes` and verify a run starts at the interval and an idle run starts no agent
- [x] 12.3 Add `/hooks/github` with signature verification and verify valid, invalid, duplicate and unconfigured deliveries
- [x] 12.4 Add `/hooks/jira` with its secret check and verify valid, invalid and unconfigured deliveries
- [x] 12.5 Verify with tests that a signed webhook naming an unlabeled ticket creates no job and one claiming green CI does not move a job with a red check
- [ ] 12.6 Document every trigger, the webhook setup on Jira and GitHub, and the cron line for server-less use in `README.md`; verify each by following the document

## 13. Dashboard

- [x] 13.1 Rebuild `factory/dashboard.html` against the API: board and list with stage, round, gate, reviews, CI, cost against budget, time and links; verify against the example jobs and one live job
- [x] 13.2 Add the queue panel and the run status with its trigger, and verify held tickets show their reason
- [x] 13.3 Add the job detail timeline from events and the agent runs with model, duration and cost, keeping the summary-first file view; verify a `needs-human` job shows what led to the escalation
- [x] 13.4 Add live agent output and live card updates from the stream, with automatic reconnect; verify by watching a running builder and by restarting the server
- [x] 13.5 Add the action controls with refusal messages shown in place, and verify feedback, reject, answer, budget, preview, run and stop from the page
- [x] 13.6 Render all ticket, comment, file and agent text as text and verify a ticket containing a script tag displays it literally
- [x] 13.7 Show jobs without an event log with a note in place of the timeline and verify with the example jobs
- [x] 13.8 Review every view in a real browser in light and dark themes at desktop and 390 pixel widths, fix spacing, alignment and hierarchy issues found, and verify keyboard-only use reaches every action with visible focus
- [x] 13.9 Replace the screenshots in `docs/images/` and the Dashboard section of `README.md`, and verify they show the shipped page

## 14. Deployment

- [x] 14.1 Add `deploy/Dockerfile` with python3, git, `gh`, Claude Code, a non-root user and one marked toolchain block; verify the image builds and its layers hold no credential
- [x] 14.2 Add the entry point: clone if absent, run `factory/bin/check`, exit naming each missing setting, otherwise start `serve`; verify a start without a GitHub token exits with that message
- [x] 14.3 Add `deploy/compose.yml` with the factory service, a TLS-terminating proxy as the only published port, and volumes for the work directory and the Claude Code data; verify the server is unreachable over plain HTTP from another machine
- [x] 14.4 Add `deploy.track_base` so the runner fast-forwards the main checkout at the start of a run, and verify a config change merged to the base is used by the next run
- [x] 14.5 Make `serve` nudge a run on boot when a job is unfinished and stop the runner on a stop signal; verify a container restarted mid-build continues the job and exits within its stop timeout
- [x] 14.6 Extend `factory/bin/check`, `init-kollifactory` and `check-kollifactory` for the server, trigger, budget and deploy settings; verify a misconfigured value produces a FAIL with its fix
- [x] 14.7 Write `docs/deploy.md` and link it from `README.md` and `INSTALL.md`; verify by following it on a fresh machine until a labeled ticket yields a draft PR

## 15. Integration

- [ ] 15.1 On a test repository with real CI, run one ticket from a Jira webhook to `ready` in the container and verify publish checks, merge-confidence status, CI wait and the timeline all appear
- [x] 15.2 On the same deployment, leave a review comment as a collaborator and verify the fix, the threaded reply and the return to `ready`
- [x] 15.3 Run the same ticket flow on a laptop with `/kollifactory run` and no container, and verify the result matches
- [x] 15.4 Bring `DESIGN.md` fully in line with the shipped system, including the stale GitHub-issues and merge sections, and verify no statement contradicts `README.md`
- [x] 15.5 Run `openspec validate unattended-factory --strict` and verify it passes

## Workflow follow-up

- Archive the change after review so the ten capabilities become the project's main specs.
