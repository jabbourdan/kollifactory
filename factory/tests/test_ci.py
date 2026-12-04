"""CI repair: a job is ready only when the pull request's own checks are green."""

import unittest

from harness import HAPPY, SRC, FactoryCase

JOB = "001-add-a-subtract-function"


class CI(FactoryCase):
    config = {"mode": "remote", "ci": {"poll_seconds": 0.2, "grace_seconds": 0, "timeout_minutes": 0.05,
                                       "ignore": ["flaky-lint"]}}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)

    def stages(self):
        return [e["to"] for e in self.events(JOB, "stage")]

    def pr(self):
        return self.gh_state()["prs"]["1"]

    def ci_md(self, round_no=1):
        return (self.job_dir(JOB) / f"round-{round_no}/ci.md").read_text()

    def in_ci(self):
        return (self.job_dir(JOB) / "job.json").exists() and self.job(JOB)["stage"] == "ci"

    def test_green_checks_make_the_job_ready_and_the_pr_ready_for_review(self):
        self.set_checks(("test", "pass"), ("build", "pass"))
        self.bin("run")
        self.assertEqual(self.stages()[-3:], ["finalizing", "ci", "ready"])
        self.assertFalse(self.pr()["draft"])
        self.assertTrue(self.ci_md().startswith("CI: PASS\n"))
        self.assertEqual(self.events(JOB, "ci")[0]["verdict"], "PASS")

    def test_while_a_check_runs_the_job_waits_in_ci_and_the_pr_stays_a_draft(self):
        self.set_checks(("test", "pending"))
        runner = self.spawn("run")
        self.wait_for(self.in_ci, seconds=60, what="the job to reach ci")
        self.assertTrue(self.pr()["draft"])
        self.assertNotIn("kollifactory-ready", self.jira.issues["AI6-1"]["labels"])
        self.set_checks(("test", "pass"))
        self.assertEqual(runner.wait(60), 0)
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertFalse(self.pr()["draft"])

    def test_a_failed_check_goes_back_to_the_builder_with_its_log_and_is_reviewed_again(self):
        self.set_checks(("test", "fail", "4242"), ("build", "pass"))
        self.gh_update(lambda state: state["logs"].__setitem__("4242", "test_calc.py::test_subtract FAILED\nexpected 2"))
        runner = self.spawn("run")
        self.wait_for(lambda: self.in_ci() or (self.job_dir(JOB) / "round-1/ci.md").exists(), seconds=60,
                      what="the first CI verdict")
        self.wait_for(lambda: self.job(JOB)["round"] == 2, seconds=60, what="round 2")
        self.set_checks(("test", "pass"), ("build", "pass"))
        self.assertEqual(runner.wait(120), 0)
        report = self.ci_md(1)
        self.assertTrue(report.startswith("CI: FAIL\n"))
        self.assertIn("1 of 2 check(s) failed: test", report)
        self.assertIn("test_calc.py::test_subtract FAILED", report)
        second_builder = [c for c in self.calls("claude") if c["agent"] == "builder"][1]
        self.assertIn("read round-1/ci.md", second_builder["prompt"])
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual(self.stages()[-8:], ["ci", "build", "gate", "review", "approve", "finalizing", "ci", "ready"])
        self.assertEqual(self.agents_called().count("reviewer-code"), 2)
        self.assertEqual(self.agents_called().count("approver"), 2)

    def test_a_check_without_a_fetchable_log_gives_the_builder_its_name_and_link(self):
        self.set_checks(("external-ci", "fail"))
        self.bin("run")
        self.assertIn("No log is available for this check. Its status says: external-ci says fail. "
                      "See https://ci.test/1.", self.ci_md(1))

    def test_the_factory_ignores_its_own_status_and_configured_checks(self):
        self.set_checks(("kollifactory/merge-confidence", "pending"), ("flaky-lint", "fail"), ("test", "pass"))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertIn("All 1 check(s) on the pull request passed", self.ci_md())

    def test_a_repository_without_ci_is_not_blocked(self):
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual(self.events(JOB, "ci")[0]["verdict"], "NONE")
        self.assertIn("there is no CI to wait for", self.ci_md())

    def test_a_check_that_never_finishes_sends_the_job_to_a_person(self):
        self.set_checks(("deploy-preview", "pending"))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        decision = (self.job_dir(JOB) / "decision.md").read_text()
        self.assertIn("did not finish within 0.05 minutes: deploy-preview", decision)
        self.assertTrue(self.ci_md().startswith("CI: TIMEOUT\n"))

    def test_github_failing_after_the_approval_costs_nothing_the_next_run_finishes_the_job(self):
        self.set_checks(("test", "pass"))
        self.claude_rules(HAPPY[:-1] + [{**HAPPY[-1], "sleep": 1.5}])
        runner = self.spawn("run")
        self.wait_for(lambda: any(e["agent"] == "approver" for e in self.events(JOB, "agent.started")),
                      seconds=60, what="the approver to start")
        self.gh_update(lambda state: state.__setitem__("down", True))
        runner.wait(60)
        self.assertIn(self.job(JOB)["stage"], ("approve", "finalizing"))
        decision = (self.job_dir(JOB) / "decision.md").read_text()
        self.assertTrue(decision.startswith("APPROVE\n"), "the approval was overwritten:\n" + decision[:300])
        self.gh_update(lambda state: state.pop("down"))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertFalse(self.pr()["draft"])


class ReviewedCommit(FactoryCase):
    config = {"mode": "remote", "ci": {"poll_seconds": 0.2, "grace_seconds": 0, "timeout_minutes": 5}}

    def test_a_push_after_the_review_sends_the_job_to_a_person_and_the_pr_is_not_called_ready(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.set_checks(("test", "pending"))
        runner = self.spawn("run")
        self.wait_for(lambda: (self.job_dir(JOB) / "job.json").exists() and self.job(JOB)["stage"] == "ci",
                      seconds=60, what="the job to reach ci")
        reviewed = self.git("rev-parse", "HEAD", cwd=self.worktree(JOB)).stdout.strip()
        other = self.tmp / "other"  # someone else's clone of the repository
        self.git("clone", "-q", str(self.remote), str(other), cwd=self.tmp)
        self.git("checkout", "-q", f"factory/{JOB}", cwd=other)
        self.write("extra.txt", "nobody reviewed this\n", root=other)
        self.git("add", "-A", cwd=other)
        self.git("commit", "-q", "-m", "Add something after the review", cwd=other)
        self.git("push", "-q", "origin", "HEAD", cwd=other)
        pushed = self.git("rev-parse", "HEAD", cwd=other).stdout.strip()
        self.assertEqual(runner.wait(60), 0)
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        why = (self.job_dir(JOB) / "decision.md").read_text()
        self.assertIn(f"is at `{pushed[:7]}`, but the gate and the reviews were of `{reviewed[:7]}`", why)
        self.assertNotIn("kollifactory-ready", self.jira.issues["AI6-1"]["labels"])
        self.assertIn("kollifactory-needs-human", self.jira.issues["AI6-1"]["labels"])
        self.assertFalse((self.job_dir(JOB) / "round-1/ci.md").exists())  # the checks were never read as the reviewed code's
        self.assertEqual(self.agents_called().count("builder"), 1)


class LastRound(FactoryCase):
    config = {"mode": "remote", "max_rounds": 1}

    def test_a_failure_in_the_last_round_sends_the_job_to_a_person_and_starts_no_builder(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.set_checks(("test", "fail"))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertEqual(self.agents_called().count("builder"), 1)
        self.assertIn("checks failed in round 1, the last allowed round: test",
                      (self.job_dir(JOB) / "decision.md").read_text())


class Slots(FactoryCase):
    config = {"mode": "remote", "concurrency": 1}

    def test_a_job_waiting_on_ci_does_not_hold_up_the_next_ticket(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.set_checks(("test", "pending"))
        runner = self.spawn("run")
        self.wait_for(lambda: (self.job_dir(JOB) / "job.json").exists() and self.job(JOB)["stage"] == "ci",
                      seconds=60, what="the first job to reach ci")
        self.jira.add("AI6-2", "Add a multiply function")
        self.bin("run", "--trigger", "jira")  # the nudge a webhook gives
        second = "002-add-a-multiply-function"
        self.wait_for(lambda: (self.job_dir(second) / "spec.md").exists(), seconds=60, what="the second job to start")
        self.assertEqual(self.job(JOB)["stage"], "ci")
        self.set_checks(("test", "pass"))
        self.set_checks(("test", "pass"), pr="2")
        self.assertEqual(runner.wait(120), 0)
        self.assertEqual((self.job(JOB)["stage"], self.job(second)["stage"]), ("ready", "ready"))


class Docs(unittest.TestCase):
    def test_the_readme_loop_shows_the_ci_stage_and_its_settings(self):
        readme = (SRC / "README.md").read_text()
        for text in ("ci (script)", "`ci.timeout_minutes`", "`ci.grace_seconds`", "`ci.ignore`", "GitHub Actions"):
            self.assertTrue(text in readme, f"README.md doesn't mention {text}")

    def test_the_design_event_table_lists_ci(self):
        self.assertTrue("| `ci` |" in (SRC / "DESIGN.md").read_text(), "DESIGN.md has no `ci` event row")


if __name__ == "__main__":
    unittest.main()
