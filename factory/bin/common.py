"""Shared by the factory scripts: paths, config.json with its defaults, and the event log.

The scripts in this folder import it as `common`. A key missing from
factory/config.json takes its value from DEFAULTS, so a config written for an
older version keeps working.

The event log is the factory's history. Every job has an append-only
factory/jobs/<job-id>/events.jsonl, and factory/jobs/factory.jsonl holds what
belongs to no job. Each line is one JSON object with `ts` (UTC), `type`, `job`
and the event's own fields. Lines are only ever appended.
"""

import copy
import fcntl
import json
import os
import pwd
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FACTORY = REPO / "factory"
JOBS = FACTORY / "jobs"
BIN = FACTORY / "bin"

DEFAULTS = {
    # Paths a job branch may not add, change or delete (fnmatch; `*` also matches `/`).
    "forbidden_paths": [".github/workflows/*"],
    "publish": {"max_changed_files": 200, "max_file_bytes": 1000000},
    # Dollars. null means no limit.
    "budget": {"per_job_usd": 20.0, "per_day_usd": None},
    "ci": {"ignore": [], "poll_seconds": 30, "grace_seconds": 90, "timeout_minutes": 60},
    "pr_feedback": {"enabled": True, "allowed_bots": [], "quiet_minutes": 5, "max_auto_rounds": 3},
    "agents": {"timeout_minutes": 60},
    "triggers": {"schedule_minutes": None},
    "server": {"host": "127.0.0.1", "port": 8765},
    "deploy": {"track_base": False},
    # Names of environment variables that agents and checks may see, beyond the basics.
    "env_passthrough": [],
}


def merge(base, extra):
    """Recursively merge `extra` into `base` and return `base`."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config():
    return merge(copy.deepcopy(DEFAULTS), json.loads((FACTORY / "config.json").read_text()))


CONFIG = load_config()


def load_env():
    """KEY=value lines from <repo>/.env, then ~/.jira-token; the real environment wins.

    Only the factory's own scripts call this. Agents and checks get `child_env`.
    """
    for path in (REPO / ".env", Path.home() / ".jira-token"):
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                if v.strip().strip("'\""):
                    os.environ.setdefault(k.strip(), v.strip().strip("'\""))


# ---- Event log -------------------------------------------------------------

# Environment variables holding the factory's credentials. Their values never reach a log.
SECRET_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "JIRA_API_TOKEN", "JIRA_TOKEN", "ANTHROPIC_API_KEY",
                "CLAUDE_CODE_OAUTH_TOKEN", "KOLLIFACTORY_TOKEN", "KOLLIFACTORY_GITHUB_WEBHOOK_SECRET",
                "KOLLIFACTORY_JIRA_WEBHOOK_SECRET")
REDACTED = "[redacted]"


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(text):
    """`text` with the value of every factory credential replaced by a marker."""
    for name in SECRET_NAMES:
        value = os.environ.get(name) or ""
        if len(value) >= 6:  # shorter values would blank out ordinary text
            text = text.replace(value, REDACTED)
    return text


def events_path(job_id=None):
    return (JOBS / job_id / "events.jsonl") if job_id else (JOBS / "factory.jsonl")


def event(job_id, kind, **data):
    """Append one event. `job_id` None writes to the factory-level log."""
    path = events_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = redact(json.dumps({"ts": now(), "type": kind, "job": job_id, **data})) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)  # one writer at a time, so lines are never interleaved
        os.write(fd, line.encode())
    finally:
        os.close(fd)


def read_events(job_id=None):
    """Every event in a log, oldest first. A log that doesn't exist yet is empty."""
    path = events_path(job_id)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def job_cost(job_id):
    """What a job's agents cost: the sum over its finished agent runs."""
    return round(sum(e.get("cost") or 0 for e in read_events(job_id) if e["type"] == "agent.finished"), 6)


def timeline(job_id):
    """A job's history rebuilt from its event log alone."""
    events = read_events(job_id)
    return {
        "stages": [{"ts": e["ts"], "stage": e["to"], "round": e.get("round")} for e in events if e["type"] == "stage"],
        "gates": [{"ts": e["ts"], "round": e.get("round"), "verdict": e["verdict"]} for e in events if e["type"] == "gate"],
        "agents": [{k: e.get(k) for k in ("ts", "agent", "round", "attempt", "model", "seconds", "cost", "verdict")}
                   for e in events if e["type"] == "agent.finished"],
        "refusals": [{"ts": e["ts"], "message": e["message"]} for e in events if e["type"] == "refused"],
        "cost": job_cost(job_id),
    }


# ---- Child environments ----------------------------------------------------

# What an agent or the project's checks may see. Branch code runs in both, so the
# factory's GitHub, Jira, operator and webhook credentials are never passed on.
BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "TZ")
CLAUDE_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")


def child_env(agent=False, **extra):
    """The environment for a child that runs branch code: an allow-list, never a copy.

    `env_passthrough` in config.json adds names a project needs (a package
    registry token, say). A factory credential listed there is ignored. Agents
    also get the Claude credential, which they can't run without.
    """
    names = BASE_ENV + tuple(n for n in CONFIG["env_passthrough"] if n not in SECRET_NAMES)
    if agent:
        names += CLAUDE_ENV
    env = {name: os.environ[name] for name in names if name in os.environ}
    if "USER" not in env:
        # Claude Code looks its stored login up by user name. Cron and containers often don't set USER,
        # and without it a logged-in machine fails with "OAuth session expired".
        try:
            env["USER"] = pwd.getpwuid(os.getuid()).pw_name
        except KeyError:
            pass  # a uid with no passwd entry: a container, where the credential comes from the environment
    env.update(extra)
    return env


# ---- Budgets ---------------------------------------------------------------


def day_cost(day=None):
    """What every agent run started on a UTC day cost, across all jobs. `day` is YYYY-MM-DD; default today."""
    day = day or now()[:10]
    total = 0.0
    if JOBS.exists():
        for folder in JOBS.iterdir():
            if (folder / "events.jsonl").exists():
                total += sum(e.get("cost") or 0 for e in read_events(folder.name)
                             if e["type"] == "agent.finished" and (e.get("started") or e["ts"])[:10] == day)
    return round(total, 6)


def daily_budget_left():
    """Dollars left of today's budget, or None when there is no daily budget."""
    limit = CONFIG["budget"]["per_day_usd"]
    return None if limit is None else round(limit - day_cost(), 6)


# ---- The run lease ---------------------------------------------------------

LOCK = JOBS / ".run.lock"  # the runner holds a lock on it for as long as it lives


def holder(lock):
    """What the lease file says about the runner that wrote it."""
    lock.seek(0)
    try:
        return json.loads(lock.read() or "{}")
    except ValueError:
        return {}


def active_runner():
    """The lease holder's record (pid, trigger, started), or None when no runner is active."""
    if not LOCK.exists():
        return None
    with open(LOCK, "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return holder(lock)
    return None
