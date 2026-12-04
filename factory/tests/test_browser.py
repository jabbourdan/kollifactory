"""The dashboard in a real browser. Needs Node and puppeteer; skipped without them.

    npm install -g puppeteer
    python3 -m unittest discover factory/tests -p "test_browser.py"

Set KOLLIFACTORY_SHOTS to a folder to keep the screenshots.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import BUILD, HAPPY, SRC, FactoryCase, decision, intake, review


def node_path():
    """Where a globally installed puppeteer lives, or None when it can't be loaded."""
    if not shutil.which("node") or not shutil.which("npm"):
        return None
    root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
    ok = subprocess.run(["node", "-e", "require('puppeteer')"], env={**os.environ, "NODE_PATH": root},
                        capture_output=True).returncode == 0
    return root if ok else None


NODE_PATH = node_path()


@unittest.skipUnless(NODE_PATH, "needs Node with puppeteer installed (npm install -g puppeteer)")
class Dashboard(FactoryCase):
    config = {"mode": "remote", "concurrency": 2}

    def test_every_view_works_in_a_browser(self):
        # A ready job with two rounds and three reviewers, whose ticket carries a script tag.
        self.jira.add("WBI-1", "Add a subtract function", "calc.py only has add(). <script>alert('xss')</script>")
        self.claude_rules([{"agent": "intake", "write": {"intake.md": intake(surfaces="ui")}, "cost": 0.42},
                           {**BUILD, "cost": 3.1, "echo": "Reading the spec, then adding subtract() with a test."},
                           {**review("code", "CHANGES"), "times": 1, "cost": 0.3}, review("ux"), review("ui")] + HAPPY)
        self.set_checks(("test", "pass"), ("build", "pass"))
        self.bin("run")
        # A job the approver escalated, a rejected one, and one from before the event log.
        self.jira.add("WBI-2", "Show a history of calculations")
        self.claude_rules([{"agent": "approver",
                            "write": {"decision.md": decision("ESCALATE", confidence="medium", security="medium")}}] + HAPPY)
        self.bin("run")
        self.jira.add("WBI-3", "Add a crypto miner")
        self.claude_rules([{"agent": "intake", "write": {"intake.md": intake("REJECT")}}])
        self.bin("run")
        legacy = self.repo / "factory/jobs/090-legacy-example-job"
        shutil.copytree(SRC / "examples/jobs/001-add-a-subtract-function", legacy)
        record = json.loads((legacy / "job.json").read_text())
        (legacy / "job.json").write_text(json.dumps({**record, "id": legacy.name}))
        # Two jobs with a builder at work, and a third ticket held for a slot.
        for key, title in (("WBI-4", "Add multiply, divide and power"), ("WBI-5", "Dark mode for the calculator"),
                           ("WBI-6", "Export history as CSV")):
            self.jira.add(key, title)
        self.claude_rules([{**BUILD, "sleep": 3600, "echo": "Working on it: reading calc.py first."}] + HAPPY)
        self.spawn("run")
        live = "091-add-multiply-divide-and"
        self.wait_for(lambda: (self.job_dir(live) / "round-1/builder-1.jsonl").exists(), seconds=60,
                      what="a builder to start")
        url = self.serve()
        shots = Path(os.environ.get("KOLLIFACTORY_SHOTS") or tempfile.mkdtemp(prefix="kollifactory-shots-"))
        shots.mkdir(parents=True, exist_ok=True)
        ids = {"ready": "001-add-a-subtract-function", "human": "002-show-a-history-of", "live": live,
               "legacy": legacy.name}
        res = subprocess.run(["node", str(SRC / "factory/tests/browser/dashboard.js"), url, str(shots), json.dumps(ids)],
                             env={**os.environ, "NODE_PATH": NODE_PATH}, capture_output=True, text=True, timeout=300)
        self.bin("run", "--stop")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(len(list(shots.glob("*.png"))), 14)


if __name__ == "__main__":
    unittest.main()
