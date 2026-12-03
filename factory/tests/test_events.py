"""The event log: every job's append-only history."""

import json
import re
import shutil
import unittest

from harness import SRC, FactoryCase

DESIGN = (SRC / "DESIGN.md").read_text()


class EventLog(FactoryCase):
    def test_two_processes_appending_at_once_write_only_whole_lines(self):
        writer = "for n in range(300): common.event('001-x', 'test', who=sys.argv[1], n=n, pad='x' * 5000)"
        import subprocess
        boot = "import sys; sys.dont_write_bytecode = True; sys.path.insert(0, 'factory/bin'); import common\n"
        procs = [subprocess.Popen(["python3", "-c", boot + writer, who], cwd=self.repo, env=self.env) for who in "ab"]
        self.assertEqual([p.wait() for p in procs], [0, 0])
        events = self.events("001-x")
        self.assertEqual(len(events), 600)
        for who in "ab":
            self.assertEqual([e["n"] for e in events if e["who"] == who], list(range(300)))

    def test_a_job_logs_every_stage_it_enters_in_order(self):
        job_id = self.start_job()
        stages = [(e["from"], e["to"]) for e in self.events(job_id, "stage")]
        self.assertEqual(stages, [(None, "intake"), ("intake", "spec"), ("spec", "build")])
        created = self.events(job_id, "job.created")[0]
        self.assertEqual((created["ticket"], created["mode"]), ("AI6-1", "local"))
        for e in self.events(job_id):
            self.assertRegex(e["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertEqual(e["job"], job_id)

    def test_earlier_entries_are_never_rewritten(self):
        job_id = self.start_job()
        before = (self.job_dir(job_id) / "events.jsonl").read_bytes()
        self.bin("job", "advance", job_id, "gate", check=False)
        after = (self.job_dir(job_id) / "events.jsonl").read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertGreater(len(after), len(before))

    def test_a_refused_transition_is_logged_with_the_stage_and_the_reason(self):
        job_id = self.start_job()
        res = self.bin("job", "advance", job_id, "gate", check=False)
        self.assertEqual(res.returncode, 1)
        refused = self.events(job_id, "refused")[-1]
        self.assertEqual((refused["command"], refused["stage"]), ("advance", "gate"))
        self.assertIn("build.md starts with", refused["message"])
        self.assertIn(refused["message"], res.stderr)
        self.assertEqual(self.job(job_id)["stage"], "build")

    def test_operator_actions_are_logged_with_where_they_came_from(self):
        job_id = self.start_job()
        self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nNo database here.\n", root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "needs-human")
        self.bin("job", "feedback", job_id, stdin="Use sqlite.\n")
        self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nStill stuck.\n", root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "needs-human")
        self.bin("job", "reject", job_id, stdin="Not worth it.\n", env={"KOLLIFACTORY_SOURCE": "dashboard"})
        actions = [(e["action"], e["source"]) for e in self.events(job_id, "operator")]
        self.assertEqual(actions, [("feedback", "cli"), ("reject", "dashboard")])
        self.assertEqual(self.events(job_id, "stage")[-1]["to"], "rejected")

    def test_a_refused_operator_action_is_logged_and_changes_nothing(self):
        job_id = self.start_job()
        res = self.bin("job", "feedback", job_id, stdin="Make it blue.\n", check=False)
        self.assertEqual(res.returncode, 1)
        self.assertIn("is in build, not needs-human or ready", self.events(job_id, "refused")[-1]["message"])
        self.assertEqual(self.job(job_id)["stage"], "build")

    def test_gate_results_carry_the_commit_and_the_violations(self):
        job_id = self.start_job()
        self.commit(job_id, {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef subtract(a, b):\n    return a - b\n"})
        self.bin("gate", job_id)
        self.commit(job_id, {".github/workflows/x.yml": "on: push\n"})
        self.bin("gate", job_id, check=False)
        passed, failed = self.events(job_id, "gate")
        self.assertEqual((passed["verdict"], passed["violations"], passed["round"]), ("PASS", [], 1))
        self.assertEqual(failed["verdict"], "FAIL")
        self.assertEqual(failed["violations"], ["forbidden path: .github/workflows/x.yml (added)"])
        self.assertEqual(failed["commit"], self.git("rev-parse", "HEAD", cwd=self.worktree(job_id)).stdout.strip())

    def test_credentials_never_reach_the_log(self):
        token = self.env["GH_TOKEN"]
        self.py(f"common.event('001-x', 'test', note='the token is {token} here')")
        raw = (self.job_dir("001-x") / "events.jsonl").read_text()
        self.assertNotIn(token, raw)
        self.assertIn("the token is [redacted] here", raw)
        out = self.py(f"print(common.redact('JIRA={self.env['JIRA_API_TOKEN']} ok'))").stdout
        self.assertEqual(out.strip(), "JIRA=[redacted] ok")

    def test_check_output_is_redacted_before_it_is_saved(self):
        job_id = self.start_job()
        token = self.env["GH_TOKEN"]
        self.write("factory/checks.sh", f"#!/usr/bin/env bash\necho leaked {token}\n")
        self.commit(job_id, {"note.txt": "x\n"})
        self.bin("gate", job_id)
        for name in ("checks.log", "checks.md"):
            text = (self.job_dir(job_id) / "round-1" / name).read_text()
            self.assertNotIn(token, text)
            self.assertIn("leaked [redacted]", text)

    def test_the_timeline_can_be_rebuilt_from_the_log_alone(self):
        job_id = self.start_job()
        self.commit(job_id, {"note.txt": "x\n"})
        self.bin("gate", job_id)
        self.py(f"""
common.event({job_id!r}, 'agent.finished', agent='builder', round=1, attempt=1, model='opus', seconds=40, cost=1.25, verdict='STATUS: READY')
common.event({job_id!r}, 'agent.finished', agent='reviewer-code', round=1, attempt=1, model='haiku', seconds=9, cost=0.05, verdict='VERDICT: PASS')
""")
        folder = self.job_dir(job_id)
        for path in folder.iterdir():
            if path.name != "events.jsonl":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        timeline = json.loads(self.py(f"print(json.dumps(common.timeline({job_id!r})))").stdout)
        self.assertEqual([s["stage"] for s in timeline["stages"]], ["intake", "spec", "build"])
        self.assertEqual([(g["round"], g["verdict"]) for g in timeline["gates"]], [(1, "PASS")])
        self.assertEqual([(a["agent"], a["verdict"], a["cost"]) for a in timeline["agents"]],
                         [("builder", "STATUS: READY", 1.25), ("reviewer-code", "VERDICT: PASS", 0.05)])
        self.assertEqual(timeline["cost"], 1.3)

    def test_the_log_stays_after_the_job_ends_and_its_worktree_is_removed(self):
        job_id = self.start_job()
        self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nStuck.\n", root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "needs-human")
        self.bin("job", "reject", job_id, stdin="Drop it.\n")
        self.assertFalse(self.worktree(job_id).exists())
        self.assertEqual(self.events(job_id, "stage")[-1]["to"], "rejected")


class EventDocs(unittest.TestCase):
    def test_design_lists_every_event_type_the_scripts_emit(self):
        emitted = set()
        for script in (SRC / "factory/bin").iterdir():
            if script.is_file():
                emitted |= set(re.findall(r"""(?<![a-z_])event\([^,()]+, ["']([a-z_.]+)["']""", script.read_text()))
        self.assertGreaterEqual(len(emitted), 4)
        self.assertEqual(sorted(t for t in emitted if f"`{t}`" not in DESIGN), [])


if __name__ == "__main__":
    unittest.main()
