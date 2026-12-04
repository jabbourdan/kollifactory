# Deploying Kollifactory

This runs the factory for **one project** on a machine that is always on, so tickets turn into pull requests without your laptop being open.
It is self-hosted and has one operator: a single secret token is the login for the dashboard and the API.

On your own machine you need none of this.
`/kollifactory run` and `factory/bin/serve` work there as they are.

## What you get

One container holds the server, the runner, Claude Code, `git`, `gh` and your project's toolchain.
A second one, a proxy, serves it over HTTPS.

```
GitHub / Jira webhooks ─┐
you, in a browser ──────┼─→ proxy (HTTPS, ports 80 and 443) ─→ factory:8765 ─→ runner ─→ agents
a schedule ─────────────┘                                          │
                                                             /work volume: the clone,
                                                             factory/jobs/, the worktrees
```

Nothing is stored in the image.
Your repository is cloned into a volume on first start, and every credential comes from the environment.

## Before you start

- **Kollifactory is installed in the project and merged to its default branch.**
  The container runs the `factory/` folder it finds in the clone.
  Use the install prompt in the [README](../README.md#install) first.
- **`factory/checks.sh` passes on the default branch.**
  The container refuses to start if it does not.
- **A machine with Docker and a name that points at it**, for example `factory.example.com`.
  For a trial on your own computer, the name can be `localhost`.

## 0. Get the recipe

The recipe is the [`deploy/`](../deploy) folder of the Kollifactory repository: a `Dockerfile`, an entry point, a `compose.yml`, a proxy config and an example `.env`.
Put it on the machine, by cloning Kollifactory there or by copying the folder.
It does not have to be inside your project.

## 1. Add your project's toolchain

`factory/checks.sh` runs your project's own test, lint and build commands, so the image needs whatever those need.
Open [`deploy/Dockerfile`](../deploy/Dockerfile) and add it in the block marked **Your project's toolchain**.
For a Node project:

```dockerfile
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
 && rm -rf /var/lib/apt/lists/*
```

This is the one place to change.
Everything a check or an agent needs to run your code goes here.

## 2. Fill in the settings

```bash
cd deploy
cp .env.example .env
chmod 600 .env
```

| Setting | What it is |
|---|---|
| `KOLLIFACTORY_REPO` | The repository, as `owner/name`. |
| `KOLLIFACTORY_DOMAIN` | The name the dashboard is served under. |
| `KOLLIFACTORY_TOKEN` | The operator token. Make one with `openssl rand -hex 32`. |
| `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` | Claude. An API key (put a spend limit on it), or, for a subscription, the token `claude setup-token` prints on your own machine. |
| `GH_TOKEN` | A fine-grained token for that one repository: Contents, Pull requests and Commit statuses read and write; Checks and Actions read. |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | The account the factory reads tickets and comments as. |
| `KOLLIFACTORY_GITHUB_WEBHOOK_SECRET`, `KOLLIFACTORY_JIRA_WEBHOOK_SECRET` | Optional. Each webhook stays closed until its secret is set. |

Never commit `.env`.
If your checks need a credential of their own, such as a package registry token, add its name to `env_passthrough` in the project's `factory/config.json` and its value to `.env`.

## 3. Start it

```bash
docker compose up -d --build
docker compose logs -f factory
```

On start the container checks that every setting is there, clones the repository, and runs the same check you run by hand (`factory/bin/check --run-checks`), including your project's checks on the default branch.
If anything is missing or failing it stops and names each thing.
Fix it and start again.

When the log shows `Kollifactory dashboard: http://0.0.0.0:8765/`, open `https://<your domain>/` and enter the operator token.

## 4. Decide how runs start

Label a Jira ticket `kollifactory`, then use any of these.
They all start the same runner.

- **The Run button** on the dashboard.
- **A schedule.** Set `"triggers": {"schedule_minutes": 15}` in `factory/config.json`, merge it, and the next run picks it up.
- **A GitHub webhook**, so a finished check or a review comment is acted on at once.
  In the repository: Settings, Webhooks, Add webhook.
  Payload URL `https://<your domain>/hooks/github`, content type `application/json`, secret the value of `KOLLIFACTORY_GITHUB_WEBHOOK_SECRET`.
  Events: Check runs, Check suites, Statuses, Pull requests, Pull request reviews, Pull request review comments, Issue comments.
- **A Jira webhook**, so a newly labeled ticket or an answer starts at once.
  Either a system webhook (Settings, System, WebHooks) to `https://<your domain>/hooks/jira` with the secret set to `KOLLIFACTORY_JIRA_WEBHOOK_SECRET`, or an Automation rule with a "Send web request" action to the same URL and the header `X-Kollifactory-Secret: <the secret>`.
- **An HTTP call**: `curl -X POST -H "Authorization: Bearer $KOLLIFACTORY_TOKEN" https://<your domain>/api/run`.

A webhook only starts a run.
What the run builds is decided by the runner reading Jira and GitHub itself, so a webhook cannot make the factory build a ticket that is not labeled, or act on a comment from someone without write access.

## What to expect

- **Restarts are safe.** Jobs, logs, worktrees and the builders' conversations are on volumes.
  After a restart the factory carries on with unfinished jobs by itself.
- **Stopping is clean.** `docker compose stop` ends the running agents, releases the run lease and stops the server.
  Jobs stay where they were.
- **Changes arrive by merging.** Before each run the container fast-forwards its clone to the default branch, so a change to `factory/config.json`, `factory/checks.sh` or an agent takes effect on the next run after it is merged.
- **Upgrading the factory.** Update the `factory/` files in the project (re-run the install prompt) and merge.
  Rebuild the image only when the toolchain or Claude Code should change: `docker compose up -d --build`.
- **Health.** `GET /healthz` needs no token and says only whether the server is up and whether a runner is active.
- **Money.** `budget.per_job_usd` caps each job, and `budget.per_day_usd` caps a day.
  Set the daily one on a factory that starts runs by itself.

## What the separation does and does not cover

In the container the GitHub and Jira credentials exist only in the environment of the factory's own scripts.
Agents and your checks, which run the branch's code, get an allow-list of variables without them, and the factory's settings deny agents `git push` and `gh`.

Two things remain true:

- Agents hold the Claude credential, because they cannot run without it.
  A spend limit on the key and the budgets bound what that can cost.
- The dashboard is as private as the operator token.
  Anyone who has it can give feedback, reject jobs and start runs.

## Requirements and limits

- `/work` must be a **local volume**.
  The run lease is a file lock, which network filesystems do not reliably honor.
- One container serves one repository.
  For a second project, run a second copy with its own `.env`, volumes and domain.
- A job's app preview runs inside the container and is not published.
  Use the pull request's own preview, if your project has one.
- Failing logs are fetched for GitHub Actions checks.
  For other CI the builder gets the check's name, what its status says, and its link.

## Troubleshooting

| What you see | What to do |
|---|---|
| `not started. These settings are missing` | Fill them in `deploy/.env`, then `docker compose up -d`. |
| `has no factory/bin/serve on its default branch` | Install Kollifactory in the project and merge it. |
| `factory/checks.sh fails on the current checkout` | The image lacks something your checks need. Add it to the toolchain block and rebuild. |
| The dashboard asks for the token again and again | The proxy is not sending `X-Forwarded-Proto`, or the site is opened over plain HTTP. Use the HTTPS address. |
| A webhook returns 403 | Its secret is not set in `.env`. |
| A webhook returns 401 | The secret on GitHub or Jira does not match the one in `.env`. |
| Jobs stop at `needs-human` with "budget" | Raise `budget.per_job_usd`, or the job's own budget from the dashboard. |
