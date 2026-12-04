# Install Kollifactory

You are a coding agent installing this factory into the user's project. Copy
what's generic, adapt what's repo-specific, verify it, and report. Work in the
project's root. Never clone this repository into the project.

The source is https://github.com/jabbourdan/kollifactory, unless the user
pointed you at a local folder. Get a copy outside the project to read from:

```bash
SRC="$(mktemp -d)/kollifactory"
git clone --depth 1 https://github.com/jabbourdan/kollifactory "$SRC"
```

## 0. Check the project

Stop and tell the user if any of these fail:

- It's a git repo with at least one commit. A GitHub `origin` is needed only
  for remote mode; `/init-kollifactory` checks that later.
- `claude --version` is 2.1.334 or later (the runner starts each agent headless,
  and the intake agent runs on Fable).
- `python3 --version` is 3.9 or later. The scripts use only the standard
  library.
- None of the files in step 1 already exist. If one does, show the user the
  clash and ask before overwriting.

## 1. Copy

Copy these files to the same paths in the project, unchanged:

```
.claude/skills/kollifactory/SKILL.md
.claude/skills/init-kollifactory/SKILL.md
.claude/skills/check-kollifactory/SKILL.md
.claude/agents/intake.md
.claude/agents/spec-writer.md
.claude/agents/builder.md
.claude/agents/reviewer-code.md
.claude/agents/reviewer-security.md
.claude/agents/reviewer-ux.md
.claude/agents/reviewer-ui.md
.claude/agents/approver.md
factory/config.json
factory/agent-settings.json
factory/checks.sh
factory/bin/run
factory/bin/serve
factory/bin/job
factory/bin/gate
factory/bin/route
factory/bin/check
factory/bin/common.py
factory/dashboard.html
.env.example
```

```bash
# SRC is the copy from the top of this file, or the user's local folder
for f in <the paths above>; do
  mkdir -p "$(dirname "$f")" && cp "$SRC/$f" "$f"
done
chmod +x factory/checks.sh factory/bin/run factory/bin/serve factory/bin/job factory/bin/gate factory/bin/route factory/bin/check
```

Don't copy `README.md`, `DESIGN.md`, `INSTALL.md`, `LICENSE`, `examples/`,
`docs/`, `deploy/`, `factory/tests/`, `openspec/` or `.github/`. They describe and test
the reference, not the user's project.

After copying, the three skills are available: `/init-kollifactory` (guided
setup), `/check-kollifactory` (is everything configured?) and `/kollifactory`
(run the factory). Section 2 below is what `/init-kollifactory` walks through;
do it now as part of the install: read
`.claude/skills/init-kollifactory/SKILL.md` and follow it, asking the user its
questions one at a time. A skill copied during this session may not be
callable as a slash command until the next session, so follow the file.

## 2. Adapt

**`factory/checks.sh`.** Replace the placeholder with the project's real
checks: install dependencies if a fresh worktree needs them, then lint,
typecheck, tests and build, whichever the project has. Find them in
`AGENTS.md`, `CLAUDE.md`, `package.json` scripts, `Makefile`, `pyproject.toml`
and CI config. The script runs with a job's worktree as its working directory.
It must be non-interactive, must not rewrite files (no `--fix`, no
`--update-snapshots`), and must exit non-zero on any failure. Keep
`set -euo pipefail`.

**`factory/config.json`.**

- `base_branch`: the default branch.
- `merge_method`: `merge`, `squash` or `rebase`, one the repo allows
  (`gh api repos/{owner}/{repo} --jq '{allow_merge_commit, allow_squash_merge, allow_rebase_merge}'`).
- `protected_paths`: keep the two factory entries and don't add the project's
  tests. Features legitimately change existing tests (a new required field
  changes every fixture), and a protected test blocks the job with no way
  through. The code reviewer catches weakened or special-cased tests instead.
  Add a path only when no job should ever change it. They are fnmatch
  patterns, so `*` also matches `/`.
- `ports`: move `base` if the project already uses ports 5100–5199.
- Leave `concurrency`, `max_rounds`, `routing`, `surface_reviewers` and
  `prices_usd_per_mtok` as they are unless the user asks.

**Agents.** The checklists are general on purpose. Tailor them to the stack
without changing their structure, file names, first-line formats or one-line
replies:

- `reviewer-security.md`: this project's hot spots (its auth, its data access
  rules, its payment and webhook code, where user input meets queries or HTML).
- `reviewer-ui.md`: where the design tokens, theme and shared components live.
- `reviewer-ux.md`: the kinds of users the app has.
- `approver.md`: what a human must always see in this project, added to the
  ESCALATE list.
- `intake.md`: one line under **Decide** saying what the project is for, so
  intake can tell what belongs.

**`AGENTS.md`** (or `CLAUDE.md`, whichever the project uses; create `AGENTS.md`
if neither exists). Every agent reads it. Make sure it says:

- how to set up a fresh checkout (install dependencies, env files to copy);
- how to start the dev server on a given port, if the project has one;
- the validation commands, matching `factory/checks.sh`.

Then add a short section:

```markdown
## Kollifactory

`/kollifactory run` builds every open Jira ticket labeled `kollifactory` through
intake → spec → build → gate → review → approve, one GitHub PR per ticket. The
factory never merges: approved PRs are marked ready for a person to merge. State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `factory/bin/serve`, then
open http://127.0.0.1:8765/.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.
```

**`.gitignore`.** Append these three lines (`.env` holds the Jira token):

```gitignore
/factory/jobs/
/.worktrees/
/.env
```

`factory/jobs/` is runtime state (job metadata, specs, reviews, check logs)
local to the machine running the factory. Each job's worktree is a full
checkout in `.worktrees/<job-id>`. Neither belongs in the repo. Everything you
copied in step 1 does: the skill in `.claude/skills/factory/`, the agents in
`.claude/agents/` and the rest of `factory/` are part of the project and get
committed, so ignore only these paths, never `.claude/` or `factory/`.

**Mode and preview.** Ask the user whether jobs should be `remote` (push and
open a GitHub PR) or `local` (branches on this machine only, no PR, no remote
needed) and set `mode` in `factory/config.json`. Set `preview.command` to the
project's dev-server command with `{port}` where the port goes (for example
`npm run dev -- --port {port}`), and `preview.setup` to what a fresh checkout
needs first (for example `npm ci`). The factory runs these in a job's folder
when the job is ready, so the user can open the app.

**Jira.** Tickets come from Jira; GitHub is only for branches and PRs. Set
`jira.base_url` in `factory/config.json` (and optionally `jira.projects` to
limit which projects are read). Ask the user to put `JIRA_EMAIL` and
`JIRA_API_TOKEN` (from https://id.atlassian.com/manage-profile/security/api-tokens)
in their environment, in `<repo>/.env`, or in `~/.jira-token` (where
`JIRA_TOKEN` also works). If `~/.jira-token` already exists, nothing is needed. Jira creates labels on first use, so
there is nothing to create: tickets labeled `kollifactory` get built, and the
factory adds `kollifactory-needs-info`, `kollifactory-needs-human` and
`kollifactory-ready` as jobs wait.

## 3. Verify

1. In the project root, on the current branch, `bash factory/checks.sh` exits 0.
   If it fails there, the factory can never pass a job: fix the
   script (not the project) or tell the user what's broken.
2. `factory/bin/check` prints `Ready` (warnings are fine).
3. Each file in `.claude/agents/` has only these frontmatter keys: `name`,
   `description`, `tools`, `model`, and `hooks` on the builder. Claude Code
   ignores unknown keys without a warning, so a typo silently changes behaviour.
4. `python3 -m json.tool factory/config.json` succeeds.
5. `git check-ignore factory/jobs/x .worktrees/x` prints both paths, and
   `git status --porcelain --untracked-files=all` lists every file from step 1
   (the skill, the agents and `factory/`) as committable.

## 4. Hand over

Stay on the branch the user is on: don't create or check out another branch.
Commit the install there with a one-line message and show the user the diff.
Ask before pushing: the factory branches every job from `origin/<base_branch>`,
so the install must be on that branch there before the first run.

Then tell the user, in a few lines:

- Label one or two small Jira tickets `kollifactory`, then run `/kollifactory run`
  in Claude Code from the project root.
- Every job ends as a PR. Approved PRs are marked ready (ticket labeled
  `kollifactory-ready`); the rest wait labeled `kollifactory-needs-human`. The
  factory never merges: merge a PR on GitHub yourself, or tell the factory what
  to change with `/kollifactory <anything>`. Tickets stay In Progress.
- Intake runs on Fable, once per ticket. Depending on their plan, Fable can
  bill to usage credits rather than the plan's included usage.
- To start carefully, set `concurrency` to 1 in `factory/config.json` and read
  every PR until they trust it.
