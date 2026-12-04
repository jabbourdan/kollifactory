#!/usr/bin/env bash
# Start Kollifactory for one repository: check the settings, clone on first start, check the
# project, then serve. Anything missing stops it here, with every missing thing named.
set -euo pipefail

WORK="${KOLLIFACTORY_WORK:-/work}"
REPO_DIR="$WORK/repo"

missing=()
for name in KOLLIFACTORY_REPO KOLLIFACTORY_TOKEN GH_TOKEN JIRA_EMAIL; do
  [ -n "${!name:-}" ] || missing+=("$name")
done
[ -n "${JIRA_API_TOKEN:-}${JIRA_TOKEN:-}" ] || missing+=("JIRA_API_TOKEN")
[ -n "${ANTHROPIC_API_KEY:-}${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || missing+=("ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "kollifactory: not started. These settings are missing from the environment:" >&2
  printf '  - %s\n' "${missing[@]}" >&2
  echo "Set them in deploy/.env (see deploy/.env.example) and start again." >&2
  exit 1
fi

# git pushes and fetches with the GitHub token, through gh. Only the factory's scripts ever do.
gh auth setup-git
git config --global user.name "${KOLLIFACTORY_GIT_NAME:-Kollifactory}"
git config --global user.email "${KOLLIFACTORY_GIT_EMAIL:-kollifactory@users.noreply.github.com}"

if [ ! -d "$REPO_DIR/.git" ]; then
  echo "kollifactory: cloning $KOLLIFACTORY_REPO"
  gh repo clone "$KOLLIFACTORY_REPO" "$REPO_DIR"
fi
cd "$REPO_DIR"

if [ ! -x factory/bin/serve ]; then
  echo "kollifactory: not started. $KOLLIFACTORY_REPO has no factory/bin/serve on its default branch." >&2
  echo "Install Kollifactory in the project first (the install prompt in the README), merge it, and start again." >&2
  exit 1
fi

# The same check you run by hand, including the project's checks on the base branch. A fresh
# worktree can only pass them if this image has the project's toolchain.
if ! factory/bin/check --run-checks --host 0.0.0.0; then
  echo "kollifactory: not started. Fix what the check above lists as FAIL, then start again." >&2
  exit 1
fi

exec factory/bin/serve --host 0.0.0.0 --port "${PORT:-8765}" --run-on-boot
