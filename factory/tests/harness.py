"""Test fixture: a throwaway project with the factory installed.

Each test gets a temporary git repository with a bare `origin`, the factory's
scripts and agents copied in, stub `gh` and `claude` commands first on PATH,
and an in-memory Jira served on a loopback port. Nothing touches the network,
GitHub, Jira or a model.

Run the suite from the repository root:

    python3 -m unittest discover factory/tests
"""

import fcntl
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
STUBS = Path(__file__).resolve().parent / "stubs"
COPY = ["factory/bin", "factory/config.json", "factory/agent-settings.json", "factory/dashboard.html", ".claude/agents",
        ".claude/skills"]
OPERATOR = {"accountId": "operator", "displayName": "Operator"}
AUTHOR = {"accountId": "author", "displayName": "Author"}

PASSING_CHECKS = """#!/usr/bin/env bash
set -euo pipefail
python3 -c "
import test_calc
for name in dir(test_calc):
    if name.startswith('test_'):
        getattr(test_calc, name)()
print('checks ok')"
"""

INTAKE = """DECISION: ACCEPT
RISK: low
SURFACES: none
RESCOPED: no

## Summary
- The request is clear and small.

## Scope
Add subtract(a, b) with a test.
"""


SUBTRACT = "def add(a, b):\n    return a + b\n\n\ndef subtract(a, b):\n    return a - b\n"


def intake(decision="ACCEPT", risk="low", surfaces="none"):
    return (f"DECISION: {decision}\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\n\n"
            f"## Summary\n- Read the ticket.\n\n## Scope\nAdd subtract(a, b) with a test.\n")


def review(name, verdict="PASS"):
    return {"agent": f"reviewer-{name}",
            "write": {"round-{round}/review-" + name + ".md": f"VERDICT: {verdict}\n\n## Summary\n- Read the diff.\n"}}


def decision(verdict="APPROVE", confidence="high", drop=(), **levels):
    """A decision.md with its merge-confidence header. `levels` overrides a dimension, `drop` leaves lines out."""
    lines = [verdict, f"CONFIDENCE: {confidence}"]
    for name in ("RISK", "PERFORMANCE", "SECURITY", "DRIFT", "REVERSIBILITY"):
        lines.append(f"{name}: {levels.get(name.lower(), 'low')} | Looked at the {name.lower()} of the diff.")
    lines = [line for line in lines if line.split(":")[0] not in drop]
    return "\n".join(lines) + "\n\n## Summary\n- Small and tested.\n\n## For the human\nRead the diff.\n"


# Rules for the stub `claude` that take one ticket from intake to ready.
BUILD = {"agent": "builder", "write": {"build.md": "STATUS: READY\n\n## Summary\n- Built round {round}.\n"},
         "worktree": {"calc.py": SUBTRACT, "rounds.txt": "round {round}\n"}, "commit": "Add subtract"}
HAPPY = [
    {"agent": "intake", "write": {"intake.md": intake()}},
    {"agent": "spec-writer", "write": {"spec.md": "# Spec\n\n## Summary\n- Add subtract.\n"}},
    BUILD,
    review("code"),
    {"agent": "approver", "write": {"decision.md": decision()}},
]


def merge(base, extra):
    """Recursively merge `extra` into `base` and return `base`."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let a test see a redirect instead of following it."""

    def redirect_request(self, *args, **kwargs):
        return None


class FakeJira:
    """Just enough of Jira's REST API for factory/bin/job, with state in memory."""

    def __init__(self):
        self.issues = {}
        self.requests = []
        jira = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _handle(self):
                url = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                jira.requests.append((self.command, url.path, body))
                status, payload = jira.respond(self.command, url.path, urllib.parse.parse_qs(url.query), body)
                raw = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = _handle

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def add(self, key, title, body="", labels=("kollifactory",), status="To Do"):
        self.issues[key] = {"title": title, "body": body, "labels": list(labels), "status": status, "comments": []}
        return key

    def comment(self, key, body, author=AUTHOR):
        comments = self.issues[key]["comments"]
        comments.append({"author": author, "body": body, "created": f"2026-01-01T00:00:{len(comments):02d}.000+0000"})

    def block(self, blocker, blocked):
        """`blocker` blocks `blocked`: one Jira issue link of type Blocks, seen from both tickets."""
        self.issues[blocked].setdefault("blocked_by", []).append(blocker)

    def _status(self, key):
        status = self.issues[key]["status"]
        return {"name": status, "statusCategory": {"key": "done" if status.lower() == "done" else "indeterminate"}}

    def _links(self, key):
        kind = {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
        stub = lambda other: {"key": other, "fields": {"summary": self.issues[other]["title"], "status": self._status(other)}}
        return ([{"type": kind, "inwardIssue": stub(b)} for b in self.issues[key].get("blocked_by", [])]
                + [{"type": kind, "outwardIssue": stub(k)} for k, i in self.issues.items() if key in i.get("blocked_by", [])])

    def _issue(self, key):
        i = self.issues[key]
        return {"key": key, "fields": {
            "summary": i["title"], "description": i["body"], "labels": i["labels"], "reporter": AUTHOR,
            "status": self._status(key), "issuelinks": self._links(key),
            "comment": {"comments": i["comments"]}}}

    def respond(self, method, path, query, body):
        parts = path.strip("/").split("/")  # rest api <version> <resource> ...
        resource, rest = parts[3], parts[4:]
        if resource == "myself":
            return 200, OPERATOR
        if resource == "search":
            jql = query.get("jql", [""])[0]
            label = jql.split('labels = "', 1)[1].split('"', 1)[0]
            found = [{"key": k, "fields": {"summary": i["title"], "issuelinks": self._links(k)}}
                     for k, i in self.issues.items()
                     if label in i["labels"] and i["status"].lower() != "done"]
            return 200, {"issues": found, "isLast": True}
        if resource == "issue" and not rest:
            project = body["fields"]["project"]["key"]
            key = f"{project}-{len(self.issues) + 1}"
            self.add(key, body["fields"]["summary"], body["fields"].get("description", ""), body["fields"].get("labels", []))
            return 201, {"key": key}
        if resource == "issue" and rest[0] not in self.issues:
            return 404, {"errorMessages": ["Issue does not exist"]}
        if resource == "issue":
            key, sub = rest[0], rest[1:]
            issue = self.issues[key]
            if not sub and method == "GET":
                return 200, self._issue(key)
            if not sub and method == "PUT":
                for op in body["update"]["labels"]:
                    if "add" in op and op["add"] not in issue["labels"]:
                        issue["labels"].append(op["add"])
                    if "remove" in op and op["remove"] in issue["labels"]:
                        issue["labels"].remove(op["remove"])
                return 204, None
            if sub == ["comment"]:
                self.comment(key, body["body"], OPERATOR)
                return 201, {}
            if sub == ["transitions"] and method == "GET":
                return 200, {"transitions": [{"id": str(n), "to": {"name": name}}
                                             for n, name in enumerate(["To Do", "In Progress", "Done"])]}
            if sub == ["transitions"]:
                issue["status"] = ["To Do", "In Progress", "Done"][int(body["transition"]["id"])]
                return 204, None
        return 404, {"errorMessages": [f"fake Jira has no {method} {path}"]}


class FactoryCase(unittest.TestCase):
    """A temporary project with the factory installed. Override `config` to change config.json."""

    config = {}

    def setUp(self):
        # KOLLIFACTORY_TEST_DIR puts the project somewhere with a readable path, for taking screenshots.
        named = os.environ.get("KOLLIFACTORY_TEST_DIR")
        if named:
            Path(named).mkdir(parents=True)
        self.tmp = Path(named or tempfile.mkdtemp(prefix="kollifactory-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.jira = FakeJira()
        self.addCleanup(self.jira.close)
        self.remote, self.repo = self.tmp / "remote.git", self.tmp / "repo"
        self.home, self.stubs = self.tmp / "home", self.tmp / "stubs"
        self.home.mkdir()
        shutil.copytree(STUBS, self.stubs)
        for stub in self.stubs.iterdir():
            stub.chmod(0o755)
        self.env = {
            "PATH": f"{self.stubs}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home), "STUB_DIR": str(self.stubs), "LANG": "C.UTF-8",
            "JIRA_EMAIL": "operator@example.com", "JIRA_API_TOKEN": "jira-secret-token",
            "GH_TOKEN": "github-secret-token",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        # -b main: git's own default branch differs from machine to machine, and a clone follows the remote's HEAD
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.tmp)
        for item in COPY:
            src, dst = SRC / item, self.repo / item
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy(src, dst)
        config = json.loads((self.repo / "factory/config.json").read_text())
        merge(config, {"jira": {"base_url": self.jira.url, "projects": []},
                       "ci": {"poll_seconds": 0.2, "grace_seconds": 0}})  # no waiting for CI that isn't there
        merge(config, self.config)
        (self.repo / "factory/config.json").write_text(json.dumps(config, indent=2) + "\n")
        self.write("factory/checks.sh", PASSING_CHECKS)
        self.write("calc.py", "def add(a, b):\n    return a + b\n")
        self.write("test_calc.py", "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
        self.write(".gitignore", "/factory/jobs/\n/.worktrees/\n/.env\n__pycache__/\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Project with the factory installed")
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "-u", "origin", "main")

    # ---- helpers -----------------------------------------------------------

    def write(self, path, text, root=None):
        path = Path(root or self.repo) / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def sh(self, *cmd, cwd=None, check=True, stdin=None, env=None):
        res = subprocess.run([str(c) for c in cmd], cwd=cwd or self.repo, env={**self.env, **(env or {})},
                             input=stdin, capture_output=True, text=True)
        if check and res.returncode != 0:
            self.fail(f"`{' '.join(str(c) for c in cmd)}` exited {res.returncode}:\n{res.stdout}{res.stderr}")
        return res

    def git(self, *args, cwd=None, check=True):
        return self.sh("git", *args, cwd=cwd, check=check)

    def bin(self, name, *args, check=True, stdin=None, env=None):
        """Run a factory script from the temporary project."""
        return self.sh(self.repo / "factory/bin" / name, *args, check=check, stdin=stdin, env=env)

    def job(self, job_id):
        return json.loads((self.repo / "factory/jobs" / job_id / "job.json").read_text())

    def job_dir(self, job_id):
        return self.repo / "factory/jobs" / job_id

    def start_job(self, key="AI6-1", title="Add a subtract function", mode="local"):
        """A job at the build stage, round 1, with its worktree. Returns the job id."""
        self.jira.add(key, title, "calc.py only has add().")
        job_id = self.bin("job", "create", key, f"--{mode}").stdout.strip()
        self.write("intake.md", INTAKE, root=self.job_dir(job_id))
        self.bin("route", job_id)
        self.bin("job", "advance", job_id, "spec")
        self.write("spec.md", "# Spec\n\n## Summary\n- Add subtract.\n", root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "build")
        return job_id

    def worktree(self, job_id):
        return Path(self.job(job_id)["worktree"])

    def commit(self, job_id, files, message="Work on the job"):
        """Write `files` ({path: text}) in the job's worktree and commit them."""
        for path, text in files.items():
            self.write(path, text, root=self.worktree(job_id))
        self.git("add", "-A", cwd=self.worktree(job_id))
        self.git("commit", "-q", "-m", message, cwd=self.worktree(job_id))

    def events(self, job_id=None, kind=None):
        """The job's event log (or the factory-level one), optionally only one type."""
        path = (self.job_dir(job_id) / "events.jsonl") if job_id else (self.repo / "factory/jobs/factory.jsonl")
        found = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [e for e in found if kind in (None, e["type"])]

    def py(self, code, **kwargs):
        """Run Python with the project's factory/bin/common.py imported as `common`."""
        boot = "import sys; sys.dont_write_bytecode = True; sys.path.insert(0, 'factory/bin'); import common, json\n"
        return self.sh("python3", "-c", boot + code, **kwargs)

    def spawn(self, name, *args, env=None):
        """Start a factory script in the background. The test stops it if it is still running at the end."""
        proc = subprocess.Popen([str(self.repo / "factory/bin" / name), *args], cwd=self.repo,
                                env={**self.env, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close()))
        return proc

    def serve(self, *args, env=None):
        """Start factory/bin/serve on a free port. Returns its base URL."""
        proc = self.spawn("serve", "--port", "0", *args, env=env)
        line = proc.stdout.readline()
        if "http://" not in line:
            self.fail(f"serve did not start: {line}{proc.stdout.read()}")
        self.server = proc
        return "http://127.0.0.1:" + line.split("http://", 1)[1].split("/", 1)[0].rsplit(":", 1)[1]

    def http(self, url, data=None, headers=None, method=None):
        """One request. Returns (status, body): the body parsed when it is JSON, else text."""
        send = {"X-Kollifactory": "1"} if data is not None else {}
        send.update(headers or {})
        body = None if data is None else (data if isinstance(data, bytes) else json.dumps(data).encode())
        req = urllib.request.Request(url, data=body, headers=send, method=method)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=40) as res:
                status, raw, self.last_headers = res.status, res.read().decode(), res.headers
        except urllib.error.HTTPError as e:
            status, raw, self.last_headers = e.code, e.read().decode(), e.headers
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, raw

    def sse(self, url, count, headers=None, seconds=20):
        """Read `count` server-sent events. Returns [(id, data), ...]."""
        req = urllib.request.Request(url, headers=headers or {})
        found, last_id = [], None
        deadline = time.time() + seconds
        with urllib.request.urlopen(req, timeout=seconds) as res:
            while len(found) < count and time.time() < deadline:
                line = res.readline().decode().rstrip("\n")
                if line.startswith("id: "):
                    last_id = line[4:]
                elif line.startswith("data: "):
                    found.append((last_id, line[6:]))
        return found

    def wait_for(self, condition, seconds=20, what="the condition"):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail(f"timed out after {seconds}s waiting for {what}")

    def agents_called(self):
        return [c["agent"] for c in self.calls("claude")]

    def calls(self, tool):
        """Every call a stub received, oldest first: dicts with at least `argv`."""
        path = self.stubs / f"{tool}.calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def gh_state(self):
        path = self.stubs / "gh.state.json"
        return json.loads(path.read_text()) if path.exists() else {"prs": {}, "statuses": {}, "checks": {}}

    def set_gh_state(self, state):
        (self.stubs / "gh.state.json").write_text(json.dumps(state))

    def gh_update(self, change):
        """Change the stub GitHub's state while scripts may be using it: `change(state)` edits it in place."""
        with (self.stubs / "gh.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.gh_state()
            for key in ("prs", "statuses", "checks", "api", "logs"):
                state.setdefault(key, {})
            change(state)
            self.set_gh_state(state)

    def set_checks(self, *checks, pr="1"):
        """The checks GitHub reports on a PR: (name, bucket) or (name, bucket, actions run id)."""
        found = [{"name": c[0], "bucket": c[1], "state": c[1].upper(), "description": f"{c[0]} says {c[1]}",
                  "link": f"https://github.test/o/r/actions/runs/{c[2]}/job/1" if len(c) > 2 else "https://ci.test/1"}
                 for c in checks]
        self.gh_update(lambda state: state["checks"].__setitem__(pr, found))

    def claude_rules(self, rules):
        """Script the stub `claude`: a list of rules, first match wins (see stubs/claude)."""
        (self.stubs / "claude.rules.json").write_text(json.dumps(rules))
        used = self.stubs / "claude.used.json"  # `times` counts start over with a new set of rules
        if used.exists():
            used.unlink()
