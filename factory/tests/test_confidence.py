"""Merge confidence: the approver's scored assessment, and how it reaches the PR."""

import shutil
import unittest

from harness import HAPPY, SRC, FactoryCase, decision

JOB = "001-add-a-subtract-function"


def approver(text, **rule):
    return {"agent": "approver", "write": {"decision.md": text}, **rule}


class Local(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")

    def run_with(self, *first):
        self.claude_rules(list(first) + HAPPY)
        self.bin("run")
        return self.job(JOB)["stage"]

    def last_comment(self):
        return self.jira.issues["AI6-1"]["comments"][-1]["body"]

    def test_an_approved_local_job_posts_the_assessment_on_the_ticket(self):
        self.assertEqual(self.run_with(), "ready")
        comment = self.last_comment()
        self.assertIn("*Merge confidence: high*", comment)
        for name in ("Risk", "Performance", "Security", "Drift", "Reversibility"):
            self.assertIn(f"- {name}: low. Looked at the {name.lower()} of the diff.", comment)
        self.assertNotIn("RISK: low |", comment)

    def test_an_approval_with_a_high_concern_goes_to_a_person_and_says_which(self):
        self.assertEqual(self.run_with(approver(decision(security="high"))), "needs-human")
        self.assertNotIn("finalizing", [e["to"] for e in self.events(JOB, "stage")])
        comment = self.last_comment()
        self.assertIn("the approver rated security as a high concern", comment)
        self.assertIn("- Security: high.", comment)
        self.assertIn("an approval can't stand", self.events(JOB, "refused")[-1]["message"])

    def test_an_approval_with_low_confidence_goes_to_a_person(self):
        self.assertEqual(self.run_with(approver(decision(confidence="low"))), "needs-human")
        self.assertIn("the approver's overall confidence is low", self.last_comment())

    def test_a_decision_missing_a_dimension_is_refused_and_the_approver_runs_once_more(self):
        stage = self.run_with(approver(decision(drop=("REVERSIBILITY",)), times=1))
        self.assertEqual(stage, "ready")
        self.assertEqual(self.agents_called().count("approver"), 2)
        refused = [e for e in self.events(JOB, "refused") if e["command"] == "assess"]
        self.assertEqual(len(refused), 1)
        self.assertIn("decision.md is missing: REVERSIBILITY", refused[0]["message"])
        self.assertIn("Your decision.md was refused", self.calls("claude")[-1]["prompt"])

    def test_a_second_incomplete_decision_sends_the_job_to_a_person(self):
        self.assertEqual(self.run_with(approver(decision(drop=("CONFIDENCE",)))), "needs-human")
        self.assertEqual(self.agents_called().count("approver"), 2)
        self.assertIn("The approver's decision was refused twice", (self.job_dir(JOB) / "decision.md").read_text())

    def test_an_escalation_carries_the_same_assessment(self):
        self.assertEqual(self.run_with(approver(decision("ESCALATE", confidence="medium", drift="medium"))),
                         "needs-human")
        comment = self.last_comment()
        self.assertIn("*Merge confidence: medium*", comment)
        self.assertIn("- Drift: medium.", comment)
        self.assertIn("Read the diff.", comment)

    def test_the_job_script_itself_refuses_to_finalize_a_blocked_approval(self):
        self.run_with(approver(decision(risk="high"), sleep=0))
        job_id = self.start_job("AI6-2", "Add a multiply function")
        self.commit(job_id, {"note.txt": "x\n"})
        for path, text in (("build.md", "STATUS: READY\n"), ("round-1/review-code.md", "VERDICT: PASS\n"),
                           ("decision.md", decision(risk="high"))):
            self.write(path, text, root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "gate")
        self.bin("gate", job_id)
        self.bin("job", "advance", job_id, "review")
        self.bin("job", "advance", job_id, "approve")
        res = self.bin("job", "ready", job_id, check=False)
        self.assertEqual(res.returncode, 1)
        self.assertIn("an approval can't stand when the approver rated risk as a high concern", res.stderr)
        self.assertEqual(self.job(job_id)["stage"], "approve")


class Remote(FactoryCase):
    config = {"mode": "remote"}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")

    def head(self):
        return self.git("rev-parse", "HEAD", cwd=self.worktree(JOB)).stdout.strip()

    def test_an_approved_job_has_the_assessment_on_its_pr_and_a_successful_status_on_its_head(self):
        self.claude_rules(HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        state = self.gh_state()
        self.assertIn("**Merge confidence: high**", state["prs"]["1"]["comments"][-1])
        self.assertIn("- Reversibility: low.", state["prs"]["1"]["comments"][-1])
        self.assertEqual(state["statuses"][self.head()],
                         [{"state": "success", "context": "kollifactory/merge-confidence",
                           "description": "Approved. Merge confidence: high"}])

    def test_an_escalated_job_has_a_failed_status_and_new_commits_have_none_until_decided_again(self):
        self.claude_rules([approver(decision("ESCALATE", confidence="medium"), times=1)] + HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        first = self.head()
        self.assertEqual(self.gh_state()["statuses"][first][0]["state"], "failure")
        self.assertIn("**Merge confidence: medium**", self.gh_state()["prs"]["1"]["comments"][-1])
        self.bin("job", "feedback", JOB, stdin="Fine, go on.\n")
        self.bin("run")
        second = self.head()
        self.assertNotEqual(first, second)
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual([s["state"] for s in self.gh_state()["statuses"][second]], ["success"])
        self.assertEqual([s["state"] for s in self.gh_state()["statuses"][first]], ["failure"])


class Examples(FactoryCase):
    def test_the_example_decisions_carry_a_complete_assessment(self):
        shutil.copytree(SRC / "examples/jobs", self.repo / "factory/jobs")
        for job_id, verdict in (("001-add-a-subtract-function", "APPROVE"), ("002-show-a-history-of", "APPROVE"),
                                ("003-add-multiply-divide-power", "ESCALATE")):
            self.assertIn(f"{verdict}, merge confidence", self.bin("job", "assess", job_id).stdout)


class Docs(unittest.TestCase):
    def test_the_approver_and_the_readme_name_the_status_and_the_five_dimensions(self):
        approver_md = (SRC / ".claude/agents/approver.md").read_text()
        readme = (SRC / "README.md").read_text()
        for name in ("CONFIDENCE", "RISK", "PERFORMANCE", "SECURITY", "DRIFT", "REVERSIBILITY"):
            self.assertIn(f"{name}:", approver_md)
        for text in (approver_md, readme, (SRC / "DESIGN.md").read_text()):
            self.assertIn("kollifactory/merge-confidence", text)


if __name__ == "__main__":
    unittest.main()
