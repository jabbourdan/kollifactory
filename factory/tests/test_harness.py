"""The fixture itself: the temporary project, the stubs and the fake Jira work."""

import json
import shutil
import unittest

from harness import SRC, FactoryCase


class Fixture(FactoryCase):
    def test_project_is_a_pushed_repo_with_the_factory(self):
        self.assertIn("refs/heads/main", self.git("ls-remote", "origin").stdout)
        self.assertTrue((self.repo / "factory/bin/job").exists())
        self.assertIn("checks ok", self.sh("bash", "factory/checks.sh").stdout)
        self.assertIn("job", self.bin("job", "summary").stdout)

    def test_gh_stub_records_calls_and_keeps_pull_requests(self):
        url = self.sh("gh", "pr", "create", "--draft", "--base", "main", "--head", "factory/x",
                      "--title", "AI6-1: X", "--body", "Jira: AI6-1").stdout.strip()
        listed = json.loads(self.sh("gh", "pr", "list", "--head", "factory/x", "--state", "open",
                                    "--json", "number,url").stdout)
        self.assertEqual(listed, [{"number": 1, "url": url}])
        self.sh("gh", "pr", "ready", "1")
        self.assertFalse(self.gh_state()["prs"]["1"]["draft"])
        self.assertEqual([c["argv"][:2] for c in self.calls("gh")], [["pr", "create"], ["pr", "list"], ["pr", "ready"]])

    def test_gh_stub_fails_on_a_command_nobody_planned_for(self):
        res = self.sh("gh", "release", "create", "v1", check=False)
        self.assertEqual(res.returncode, 1)
        self.assertIn("unhandled", res.stderr)

    def test_claude_stub_follows_its_rule_and_reports_cost(self):
        folder = self.repo / "factory/jobs/001-x"
        folder.mkdir(parents=True)
        self.claude_rules([{"agent": "intake", "write": {"intake.md": "DECISION: ACCEPT\n"}, "cost": 0.25}])
        prompt = f"Job: 001-x. Job folder: {folder}/. Main checkout: {self.repo}. Worktree: {self.repo}/.worktrees/001-x. Branch: b."
        out = self.sh("claude", "-p", prompt, "--agent", "intake", "--model", "haiku").stdout
        result = json.loads(out.splitlines()[-1])
        self.assertEqual((folder / "intake.md").read_text(), "DECISION: ACCEPT\n")
        self.assertEqual(result["result"], "DECISION: ACCEPT")
        self.assertEqual(result["model_usage_since_last_result"]["haiku"]["costUSD"], 0.25)
        call = self.calls("claude")[0]
        self.assertEqual((call["agent"], call["model"]), ("intake", "haiku"))

    def test_job_create_reads_the_ticket_from_the_fake_jira(self):
        self.jira.add("AI6-1", "Add a subtract function", "calc.py only has add().")
        job_id = self.bin("job", "create", "AI6-1").stdout.strip()
        self.assertEqual(job_id, "001-add-a-subtract-function")
        self.assertEqual(self.job(job_id)["stage"], "intake")
        self.assertIn("> calc.py only has add().", (self.job_dir(job_id) / "issue.md").read_text())
        self.assertIn(("GET", "/rest/api/2/issue/AI6-1", None), self.jira.requests)


class ExampleJobs(FactoryCase):
    def test_summary_lists_the_example_jobs(self):
        shutil.copytree(SRC / "examples/jobs", self.repo / "factory/jobs")
        out = self.bin("job", "summary").stdout
        for job_id in ("001-add-a-subtract-function", "002-show-a-history-of",
                       "003-add-multiply-divide-power", "005-add-a-crypto-miner"):
            self.assertIn(job_id, out)

    def test_the_queue_and_a_run_work_with_the_example_jobs_in_place(self):
        shutil.copytree(SRC / "examples/jobs", self.repo / "factory/jobs")
        self.jira.add("AI6-1", "Add a subtract function")
        self.assertTrue(self.bin("job", "queue").stdout.startswith("new\tAI6-1"))
        self.assertEqual(self.calls("gh"), [])


if __name__ == "__main__":
    unittest.main()
