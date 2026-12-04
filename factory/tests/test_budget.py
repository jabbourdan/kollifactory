"""Budgets: what a job and a day may spend on agents."""

import json
import unittest
from datetime import datetime, timedelta, timezone

from harness import BUILD, HAPPY, SRC, FactoryCase

JOB = "001-add-a-subtract-function"
COSTLY_BUILD = {**BUILD, "cost": 16.0}


class JobBudget(FactoryCase):
    config = {"mode": "local", "budget": {"per_job_usd": 15}}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")

    def decision(self):
        return (self.job_dir(JOB) / "decision.md").read_text()

    def test_a_job_records_the_configured_budget(self):
        self.assertEqual(self.job(self.bin("job", "create", "AI6-1").stdout.strip())["budget_usd"], 15)

    def test_every_agent_run_is_capped_at_what_the_job_has_left(self):
        self.claude_rules(HAPPY)
        self.bin("run")
        caps = [float(c["budget"]) for c in self.calls("claude")]
        self.assertEqual(caps, [15.0, 14.99, 14.98, 14.97, 14.96])
        self.assertEqual(self.job(JOB)["stage"], "ready")

    def test_no_agent_starts_once_the_cost_has_reached_the_budget(self):
        self.claude_rules([COSTLY_BUILD] + HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertNotIn("reviewer-code", self.agents_called())
        self.assertIn("has cost $16.02, which reaches its budget of $15.00", self.decision())
        stop = self.events(JOB, "budget.stop")[0]
        self.assertEqual((stop["reason"], stop["agent"], stop["cost"], stop["budget"]),
                         ("reached", "reviewer-code", 16.02, 15))

    def test_an_agent_stopped_by_its_cap_is_a_budget_stop_not_a_failure_to_retry(self):
        self.claude_rules([{"agent": "builder", "budget_stop": True, "cost": 14.99}] + HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertEqual(self.agents_called().count("builder"), 1)
        self.assertEqual(self.events(JOB, "budget.stop")[0]["reason"], "cap")
        self.assertIn("The builder agent was stopped by the job's budget cap", self.decision())
        finished = [e for e in self.events(JOB, "agent.finished") if e["agent"] == "builder"][0]
        self.assertEqual((finished["ok"], finished["cost"]), (False, 14.99))

    def test_feedback_is_refused_until_the_budget_is_raised_above_the_cost(self):
        self.claude_rules([{**COSTLY_BUILD, "times": 1}] + HAPPY)
        self.bin("run")
        refused = self.bin("job", "feedback", JOB, stdin="Go on.\n", check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("has cost $16.02 of its $15.00 budget", refused.stderr)
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertIn("budget $30.00", self.bin("job", "budget", JOB, "30").stdout)
        self.assertEqual(self.events(JOB, "operator")[-1]["action"], "budget")
        self.bin("job", "feedback", JOB, stdin="Go on.\n")
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")

    def test_a_budget_must_be_a_positive_number(self):
        job_id = self.bin("job", "create", "AI6-1").stdout.strip()
        res = self.bin("job", "budget", job_id, "lots", check=False)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(self.job(job_id)["budget_usd"], 15)


class NoBudget(FactoryCase):
    config = {"mode": "local", "budget": {"per_job_usd": None}}

    def test_a_job_without_a_budget_runs_uncapped(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules([COSTLY_BUILD] + HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "ready")
        self.assertEqual({c["budget"] for c in self.calls("claude")}, {None})


class DailyBudget(FactoryCase):
    config = {"mode": "local", "budget": {"per_job_usd": None, "per_day_usd": 5}}

    def spend(self, when, cost=6.0):
        """An agent run of some other job, started at `when`."""
        stamp = when.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.py(f"common.event('900-earlier', 'agent.finished', agent='builder', cost={cost}, started={stamp!r})")

    def test_spend_from_today_holds_new_tickets_and_spend_from_yesterday_does_not(self):
        self.jira.add("AI6-1", "Add a subtract function")
        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        self.spend(midnight - timedelta(minutes=1))
        self.assertTrue(self.bin("job", "queue").stdout.startswith("new\tAI6-1"))
        self.spend(midnight + timedelta(seconds=1))
        row = self.bin("job", "queue").stdout.split("\t")
        self.assertEqual(row[0], "hold")
        self.assertIn("daily budget of $5.00 reached", row[4])
        refused = self.bin("job", "create", "AI6-1", check=False)
        self.assertIn("daily budget of $5.00 reached", refused.stderr)
        out = self.bin("run").stdout
        self.assertIn("AI6-1: hold: daily budget of $5.00 reached", out)
        self.assertEqual(self.agents_called(), [])
        self.assertEqual(self.events(kind="budget.hold")[0]["ticket"], "AI6-1")

    def test_a_new_round_waits_for_tomorrow_and_the_job_stays_in_its_stage(self):
        job_id = self.start_job()
        self.spend(datetime.now(timezone.utc))
        self.claude_rules(HAPPY)
        self.bin("run")
        self.assertEqual(self.job(job_id)["stage"], "build")
        self.assertEqual(self.agents_called(), [])
        self.assertEqual(self.events(job_id, "budget.hold")[0]["round"], 1)


class BudgetDocs(unittest.TestCase):
    def test_readme_and_shipped_config_match_the_defaults(self):
        readme = (SRC / "README.md").read_text()
        shipped = json.loads((SRC / "factory/config.json").read_text())
        self.assertEqual(shipped["budget"], {"per_job_usd": 20.0, "per_day_usd": None})
        for key in ("budget.per_job_usd", "budget.per_day_usd", "factory/bin/job budget"):
            self.assertIn(key, readme)
        self.assertIn("(20\n  dollars unless you change it", readme)


if __name__ == "__main__":
    unittest.main()
