"""The runner: the pipeline as code, driven end to end against the stub `claude`."""

import json
import os
import signal
import unittest

from harness import BUILD, HAPPY, FactoryCase, intake, review

JOB = "001-add-a-subtract-function"


def rules(*first):
    """Rules tried before the happy path."""
    return list(first) + HAPPY


class Pipeline(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function", "calc.py only has add().")
        self.claude_rules(HAPPY)

    def stages(self, job_id=JOB):
        return [e["to"] for e in self.events(job_id, "stage")]

    def test_one_ticket_goes_from_intake_to_ready(self):
        out = self.bin("run").stdout
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual(self.agents_called(), ["intake", "spec-writer", "builder", "reviewer-code", "approver"])
        self.assertEqual(self.stages(), ["intake", "spec", "build", "gate", "review", "approve", "finalizing", "ready"])
        self.assertIn(f"{JOB} AI6-1: ready", out)
        self.assertIn("kollifactory-ready", self.jira.issues["AI6-1"]["labels"])

    def test_agents_run_headless_from_the_main_checkout_without_the_factory_credentials(self):
        self.bin("run")
        for call in self.calls("claude"):
            argv = call["argv"]
            self.assertEqual(call["cwd"], str(self.repo))
            self.assertEqual(argv[argv.index("--permission-prompts") + 1], "none")
            self.assertEqual(argv[argv.index("--setting-sources") + 1], "project")
            self.assertEqual(argv[argv.index("--settings") + 1], str(self.repo / "factory/agent-settings.json"))
            for name in ("GH_TOKEN", "JIRA_API_TOKEN", "JIRA_EMAIL"):
                self.assertNotIn(name, call["env"])
            self.assertTrue(call["prompt"].startswith(f"Job: {JOB}. Job folder: {self.job_dir(JOB)}/. "))
        settings = json.loads((self.repo / "factory/agent-settings.json").read_text())
        self.assertIn("Bash(git push*)", settings["permissions"]["deny"])

    def test_every_agent_run_is_logged_and_its_output_saved(self):
        self.bin("run")
        finished = self.events(JOB, "agent.finished")
        self.assertEqual([(e["agent"], e["round"], e["ok"]) for e in finished],
                         [("intake", 0, True), ("spec-writer", 0, True), ("builder", 1, True),
                          ("reviewer-code", 1, True), ("approver", 1, True)])
        self.assertEqual(finished[3]["verdict"], "VERDICT: PASS")
        self.assertEqual(len(self.events(JOB, "agent.started")), 5)
        for path in ("round-0/intake-1.jsonl", "round-1/builder-1.jsonl", "round-1/reviewer-code-1.jsonl"):
            last = json.loads((self.job_dir(JOB) / path).read_text().splitlines()[-1])
            self.assertEqual(last["type"], "result")
        run = self.events(kind="run.finished")[0]
        self.assertEqual((run["trigger"], run["jobs"], run["reason"]), ("cli", [JOB], "done"))

    def test_job_cost_is_the_sum_of_its_agent_runs(self):
        self.claude_rules(rules({"agent": "builder", **{k: BUILD[k] for k in ("write", "worktree", "commit")},
                                 "cost": 1.5}))
        out = self.bin("run").stdout
        costs = [e["cost"] for e in self.events(JOB, "agent.finished")]
        self.assertEqual(costs, [0.01, 0.01, 1.5, 0.01, 0.01])
        self.assertEqual(self.job(JOB)["cost_usd"], 1.54)
        self.assertIn("$1.54", self.bin("job", "summary", JOB).stdout)
        self.assertIn("$1.54", out)

    def test_a_review_asking_for_changes_sends_the_job_back_to_the_same_builder(self):
        self.claude_rules(rules({**review("code", "CHANGES"), "times": 1}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual(self.job(JOB)["round"], 2)
        first, second = [c for c in self.calls("claude") if c["agent"] == "builder"]
        self.assertFalse(first["resumed"])
        self.assertTrue(second["resumed"])
        self.assertEqual(first["session"], second["session"])
        self.assertIn("Round 1 reviews are in round-1/", second["prompt"])

    def test_a_lost_conversation_starts_a_new_builder_told_it_is_resuming(self):
        self.claude_rules(rules({**review("code", "CHANGES"), "times": 1},
                                {"agent": "builder", "resumed": True, "lost": True, "times": 1}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        builders = [c for c in self.calls("claude") if c["agent"] == "builder"]
        self.assertEqual([c["resumed"] for c in builders], [False, True, False])
        self.assertNotEqual(builders[0]["session"], builders[2]["session"])
        self.assertIn("You are resuming this job", builders[2]["prompt"])

    def test_three_reviewers_run_together_and_the_job_waits_for_all(self):
        self.claude_rules(rules({"agent": "intake", "write": {"intake.md": intake(surfaces="ui")}},
                                {**review("code"), "sleep": 0.2}, {**review("ux"), "sleep": 1.2},
                                {**review("ui"), "sleep": 0.7}))
        self.bin("run")
        events = [e for e in self.events(JOB) if e["type"] in ("agent.started", "agent.finished", "stage")
                  and (e["type"] == "stage" or e["agent"].startswith("reviewer-"))]
        kinds = [e["type"] for e in events if e["type"] != "stage" or e["to"] == "approve"]
        self.assertEqual(kinds, ["agent.started"] * 3 + ["agent.finished"] * 3 + ["stage"])
        self.assertEqual(self.job(JOB)["stage"], "ready")

    def test_a_failing_dry_run_goes_back_to_the_builder_inside_the_same_round(self):
        broken = {"agent": "builder", "times": 1, "write": BUILD["write"], "commit": "Break the tests",
                  "worktree": {"test_calc.py": "def test_broken():\n    assert False\n"}}
        fixed = {"agent": "builder", "prompt": "nudge.log", "write": BUILD["write"], "commit": "Fix the tests",
                 "worktree": {"test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"}}
        self.claude_rules(rules(broken, fixed))
        self.bin("run")
        self.assertEqual((self.job(JOB)["stage"], self.job(JOB)["round"]), ("ready", 1))
        self.assertEqual([e["verdict"] for e in self.events(JOB, "nudge")], ["FAIL"])
        self.assertEqual([e["verdict"] for e in self.events(JOB, "gate") if not e["merge"]], ["PASS"])
        self.assertEqual(self.agents_called().count("builder"), 2)

    def test_a_blocked_builder_sends_the_job_to_a_human(self):
        self.claude_rules(rules({"agent": "builder", "write": {"build.md": "STATUS: BLOCKED\n\n## Blocked\nNo DB.\n"}}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertIn("No DB.", (self.job_dir(JOB) / "decision.md").read_text())

    def test_intake_can_reject_or_ask(self):
        self.jira.add("AI6-2", "Add a crypto miner")
        self.claude_rules([{"agent": "intake", "prompt": "001-", "write": {"intake.md": intake("NEEDS-INFO")}},
                           {"agent": "intake", "write": {"intake.md": intake("REJECT")}}])
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-info")
        self.assertEqual(self.job("002-add-a-crypto-miner")["stage"], "rejected")
        self.assertEqual(self.agents_called(), ["intake", "intake"])


class Failures(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")

    def reason(self):
        return (self.job_dir(JOB) / "decision.md").read_text()

    def test_an_agent_that_fails_once_is_run_again(self):
        self.claude_rules(rules({"agent": "spec-writer", "exit": 1, "no_result": True, "times": 1}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual([e["ok"] for e in self.events(JOB, "agent.finished") if e["agent"] == "spec-writer"],
                         [False, True])
        self.assertTrue((self.job_dir(JOB) / "round-0/spec-writer-2.jsonl").exists())

    def test_an_agent_that_errors_twice_sends_the_job_to_a_human(self):
        self.claude_rules(rules({"agent": "spec-writer", "exit": 1, "no_result": True}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertIn("The spec-writer agent exited with code 1 and no result, twice in a row", self.reason())
        self.assertEqual(self.agents_called(), ["intake", "spec-writer", "spec-writer"])

    def test_an_agent_that_writes_no_file_twice_sends_the_job_to_a_human(self):
        self.claude_rules(rules({"agent": "spec-writer", "reply": "done"}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertIn("finished without writing spec.md", self.reason())

    def test_feedback_sends_a_job_that_stopped_before_the_build_back_where_it_stopped(self):
        self.claude_rules(rules({"agent": "spec-writer", "reply": "done", "times": 2}))
        self.bin("run")
        self.bin("job", "feedback", JOB, stdin="Try again.\n")
        self.assertEqual(self.job(JOB)["stage"], "spec")
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")


class Timeout(FactoryCase):
    config = {"mode": "local", "agents": {"timeout_minutes": 0.05}}  # three seconds

    def test_an_agent_that_times_out_twice_sends_the_job_to_a_human(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(rules({"agent": "spec-writer", "sleep": 30}))
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        reason = (self.job_dir(JOB) / "decision.md").read_text()
        self.assertIn("The spec-writer agent timed out after 0.05 minutes, twice in a row", reason)
        self.assertEqual(self.agents_called(), ["intake", "spec-writer", "spec-writer"])


class Lease(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")

    def builder_started(self):
        return "builder" in self.agents_called()

    def test_a_second_runner_exits_naming_the_first_and_starts_nothing(self):
        self.claude_rules(rules({"agent": "intake", "write": {"intake.md": intake()}, "sleep": 2}))
        first = self.spawn("run", "--trigger", "schedule")
        self.wait_for(lambda: self.agents_called() == ["intake"], what="the first runner's intake")
        second = self.bin("run")
        self.assertIn(f"a runner is already active (pid {first.pid}", second.stdout)
        self.assertIn("by schedule", second.stdout)
        self.assertEqual(first.wait(60), 0)
        self.assertEqual(self.agents_called().count("intake"), 1)
        refused = self.events(kind="lease.refused")[0]
        self.assertEqual(refused["active"]["pid"], first.pid)
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertIn("no runner is active", self.bin("run", "--status").stdout)

    def test_a_ticket_announced_while_a_runner_is_active_is_picked_up_before_it_exits(self):
        self.claude_rules(rules({"agent": "intake", "write": {"intake.md": intake("REJECT")}, "sleep": 1.5}))
        first = self.spawn("run")
        self.wait_for(lambda: self.agents_called() == ["intake"], what="the first runner's intake")
        self.jira.add("AI6-2", "Add a multiply function")
        self.bin("run", "--trigger", "jira")
        self.assertEqual(first.wait(60), 0)
        self.assertEqual(self.job("002-add-a-multiply-function")["stage"], "rejected")

    def test_a_killed_runner_leaves_a_lease_the_next_one_takes_over(self):
        self.claude_rules(rules({**BUILD, "sleep": 60, "times": 1}))
        first = self.spawn("run")
        self.wait_for(self.builder_started, what="the builder")
        os.kill(first.pid, signal.SIGKILL)
        first.wait()
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual(self.agents_called().count("intake"), 1)

    def test_a_runner_killed_during_review_runs_only_the_missing_reviewer(self):
        self.claude_rules(rules({"agent": "intake", "write": {"intake.md": intake(surfaces="ui")}},
                                review("code"), review("ux"), {**review("ui"), "sleep": 60, "times": 1}, review("ui")))
        first = self.spawn("run")
        round_dir = self.job_dir(JOB) / "round-1"
        self.wait_for(lambda: (round_dir / "review-code.md").exists() and (round_dir / "review-ux.md").exists()
                      and "reviewer-ui" in self.agents_called(), what="two reviews and the third reviewer")
        os.kill(first.pid, signal.SIGKILL)
        first.wait()
        self.bin("run")
        called = self.agents_called()
        self.assertEqual((called.count("reviewer-code"), called.count("reviewer-ux"), called.count("reviewer-ui")),
                         (1, 1, 2))
        self.assertEqual(self.job(JOB)["stage"], "ready")

    def test_stopping_a_run_ends_its_agents_and_leaves_the_job_resumable(self):
        self.claude_rules(rules({**BUILD, "sleep": 60, "times": 1}))
        first = self.spawn("run")
        self.wait_for(self.builder_started, what="the builder")
        builder_pid = int((self.repo / "factory/jobs/.run.pids").read_text().split()[0])
        self.assertIn(f"stopped runner {first.pid}", self.bin("run", "--stop").stdout)
        self.assertEqual(first.wait(30), 130)
        self.assertRaises(OSError, os.kill, builder_pid, 0)
        self.assertEqual(self.job(JOB)["stage"], "build")
        self.assertEqual(self.events(kind="run.finished")[0]["reason"], "stopped")
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")


class Queue(FactoryCase):
    config = {"mode": "remote", "concurrency": 2}

    def test_no_more_jobs_than_the_concurrency_limit_have_agents_at_once(self):
        for n, title in enumerate(("Add subtract", "Add multiply", "Add divide"), 1):
            self.jira.add(f"AI6-{n}", title)
        self.claude_rules([{"agent": "intake", "write": {"intake.md": intake("REJECT")}, "sleep": 0.6}])
        self.bin("run")
        self.assertEqual(self.agents_called(), ["intake"] * 3)
        self.assertEqual(self.events(kind="run.finished")[0]["most_jobs_at_once"], 2)
        self.assertEqual(len(self.events(kind="run.finished")[0]["jobs"]), 3)

    def test_a_ticket_key_runs_only_that_ticket_in_the_mode_asked_for(self):
        self.jira.add("AI6-1", "Add subtract")
        self.jira.add("AI6-2", "Add multiply")
        self.claude_rules(HAPPY)
        self.bin("run", "ai6-2", "--local")
        jobs = sorted(p.name for p in (self.repo / "factory/jobs").iterdir() if p.is_dir())
        self.assertEqual(jobs, ["001-add-multiply"])
        self.assertEqual((self.job("001-add-multiply")["mode"], self.job("001-add-multiply")["stage"]),
                         ("local", "ready"))
        self.assertEqual(self.calls("gh"), [])

    def test_an_unlabeled_ticket_is_refused(self):
        self.jira.add("AI6-9", "Not for the factory", labels=())
        res = self.bin("run", "AI6-9", check=False)
        self.assertEqual(res.returncode, 1)
        self.assertIn("AI6-9 isn't labeled kollifactory", res.stderr)
        self.assertFalse(any(p.is_dir() for p in (self.repo / "factory/jobs").iterdir()))

    def test_a_remote_job_ends_with_a_pushed_branch_and_a_ready_pr(self):
        self.jira.add("AI6-1", "Add subtract")
        self.claude_rules(HAPPY)
        self.bin("run")
        job = self.job("001-add-subtract")
        self.assertEqual((job["stage"], job["pr"]), ("ready", 1))
        pr = self.gh_state()["prs"]["1"]
        self.assertFalse(pr["draft"])
        self.assertIn("approved, ready to merge", pr["comments"][-1])


if __name__ == "__main__":
    unittest.main()
