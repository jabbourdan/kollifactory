"""Triggers: every way a run can start, and what each must prove first."""

import hashlib
import hmac
import json
import unittest

from harness import HAPPY, SRC, FactoryCase, intake

JOB = "001-add-a-subtract-function"
SECRETS = {"KOLLIFACTORY_GITHUB_WEBHOOK_SECRET": "github-hook-secret-1", "KOLLIFACTORY_JIRA_WEBHOOK_SECRET": "jira-hook-secret-1",
           "KOLLIFACTORY_TOKEN": "operator-token-0123456789"}


def signed(body, secret=SECRETS["KOLLIFACTORY_GITHUB_WEBHOOK_SECRET"]):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class Webhooks(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.url = self.serve(env=SECRETS)

    def github(self, payload, kind="check_run", signature=None):
        body = json.dumps(payload).encode()
        return self.http(self.url + "/hooks/github", body, headers={
            "X-GitHub-Event": kind, "X-Hub-Signature-256": signature or signed(body), "X-Kollifactory": ""})

    def jira_hook(self, payload, secret=SECRETS["KOLLIFACTORY_JIRA_WEBHOOK_SECRET"]):
        return self.http(self.url + "/hooks/jira", json.dumps(payload).encode(),
                         headers={"X-Kollifactory-Secret": secret, "X-Kollifactory": ""})

    def runs(self, kind="run.finished"):
        return self.events(kind=kind)

    def test_a_signed_github_delivery_starts_a_run_recorded_as_github(self):
        status, body = self.github({"action": "completed"})
        self.assertEqual((status, body["message"]), (200, "run started"))
        self.wait_for(lambda: self.runs(), what="the run to finish")
        self.assertEqual(self.runs("run.started")[0]["trigger"], "github")
        self.assertEqual(self.events(kind="webhook.accepted")[0]["what"], "check_run")

    def test_a_github_event_the_factory_has_no_use_for_starts_nothing(self):
        status, body = self.github({"zen": "hi"}, kind="ping")
        self.assertEqual((status, body["message"]), (200, "nothing to do for ping"))
        self.assertEqual(self.runs("run.started"), [])

    def test_a_bad_signature_is_rejected_logged_and_starts_nothing(self):
        status, _ = self.github({"action": "completed"}, signature="sha256=" + "0" * 64)
        self.assertEqual(status, 401)
        rejected = self.events(kind="webhook.rejected")[0]
        self.assertEqual((rejected["source"], rejected["what"]), ("github", "check_run"))
        self.assertEqual(self.runs("run.started"), [])

    def test_a_jira_delivery_needs_its_own_secret(self):
        self.assertEqual(self.jira_hook({"issue": {"key": "AI6-1"}}, secret="wrong")[0], 401)
        self.assertEqual(self.events(kind="webhook.rejected")[0]["source"], "jira")
        self.assertEqual(self.jira_hook({"issue": {"key": "AI6-1"}})[0], 200)
        self.wait_for(lambda: self.runs(), what="the run to finish")
        self.assertEqual(self.runs("run.started")[0]["trigger"], "jira")
        body = b'{"issue": {"key": "AI6-1"}}'
        status, _ = self.http(self.url + "/hooks/jira", body, headers={
            "X-Hub-Signature": signed(body, SECRETS["KOLLIFACTORY_JIRA_WEBHOOK_SECRET"]), "X-Kollifactory": ""})
        self.assertEqual(status, 200)

    def test_a_webhook_naming_an_unlabeled_ticket_creates_no_job(self):
        self.jira.add("AI6-9", "Not for the factory", labels=())
        self.assertEqual(self.jira_hook({"issue": {"key": "AI6-9", "fields": {"labels": ["kollifactory"]}}})[0], 200)
        self.wait_for(lambda: self.runs(), what="the run to finish")
        self.assertEqual(self.runs()[0]["jobs"], [])
        self.assertEqual(self.agents_called(), [])

    def test_the_same_delivery_twice_does_nothing_twice(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules([{"agent": "intake", "write": {"intake.md": intake("REJECT")}, "sleep": 2}])
        for _ in range(2):
            self.assertEqual(self.jira_hook({"issue": {"key": "AI6-1"}})[0], 200)
        self.wait_for(lambda: self.runs(), seconds=40, what="the run to finish")
        self.assertEqual(self.agents_called(), ["intake"])
        self.assertEqual(len(self.runs("run.started")), 1)
        self.assertEqual(len(self.events(kind="lease.refused")), 1)

    def test_the_http_trigger_needs_the_operator_token(self):
        self.assertEqual(self.http(self.url + "/api/run", {})[0], 401)
        bearer = {"Authorization": "Bearer " + SECRETS["KOLLIFACTORY_TOKEN"], "X-Kollifactory": ""}
        status, body = self.http(self.url + "/api/run", {"ticket": "AI6-1"}, headers=bearer)
        self.assertEqual((status, body["message"]), (200, "Run started for AI6-1."))
        self.wait_for(lambda: self.runs("run.started"), what="the run to start")
        self.assertEqual(self.runs("run.started")[0]["trigger"], "api")


class Unconfigured(FactoryCase):
    def test_a_webhook_without_a_configured_secret_rejects_everything(self):
        url = self.serve()
        body = b"{}"
        for path, headers in (("/hooks/github", {"X-Hub-Signature-256": signed(body, "")}),
                              ("/hooks/jira", {"X-Kollifactory-Secret": ""})):
            status, answer = self.http(url + path, body, headers=headers)
            self.assertEqual(status, 403, path)
            self.assertIn("is not configured", answer["message"])
        self.assertEqual(self.events(kind="run.started"), [])


class ClaimedGreen(FactoryCase):
    config = {"mode": "remote", "max_rounds": 1}

    def test_a_webhook_saying_ci_passed_does_not_move_a_job_whose_check_is_red(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.set_checks(("test", "pending"))
        runner = self.spawn("run")
        self.wait_for(lambda: (self.job_dir(JOB) / "job.json").exists() and self.job(JOB)["stage"] == "ci",
                      seconds=60, what="the job to reach ci")
        self.bin("run", "--stop")
        runner.wait(30)
        self.set_checks(("test", "fail"))
        url = self.serve(env=SECRETS)
        body = json.dumps({"action": "completed", "check_run": {"conclusion": "success", "name": "test"}}).encode()
        status, _ = self.http(url + "/hooks/github", body, headers={
            "X-GitHub-Event": "check_run", "X-Hub-Signature-256": signed(body), "X-Kollifactory": ""})
        self.assertEqual(status, 200)
        self.wait_for(lambda: len(self.events(kind="run.finished")) == 2, seconds=40, what="the webhook's run")
        self.assertEqual(self.job(JOB)["stage"], "needs-human")
        self.assertTrue(self.gh_state()["prs"]["1"]["draft"] or "ready" not in
                        [e["to"] for e in self.events(JOB, "stage")])


class Schedule(FactoryCase):
    config = {"mode": "local", "triggers": {"schedule_minutes": 0.03}}  # about two seconds

    def test_the_schedule_starts_runs_and_an_idle_one_starts_no_agent(self):
        self.serve()
        self.wait_for(lambda: len(self.events(kind="run.finished")) >= 2, seconds=30, what="two scheduled runs")
        self.assertEqual({e["trigger"] for e in self.events(kind="run.started")}, {"schedule"})
        self.assertEqual(self.agents_called(), [])

    def test_an_answer_that_arrived_between_runs_continues_the_job_from_intake(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules([{"agent": "intake", "write": {"intake.md": intake("NEEDS-INFO")}, "times": 1}] + HAPPY)
        self.bin("run")
        self.assertEqual(self.job(JOB)["stage"], "needs-info")
        self.jira.comment("AI6-1", "Integers only.")
        self.serve()
        self.wait_for(lambda: self.job(JOB)["stage"] == "ready", seconds=90, what="the scheduled run to finish the job")
        self.assertEqual(self.agents_called().count("intake"), 2)


class Docs(unittest.TestCase):
    def test_the_readme_documents_every_trigger(self):
        readme = (SRC / "README.md").read_text()
        for text in ("/hooks/github", "/hooks/jira", "KOLLIFACTORY_GITHUB_WEBHOOK_SECRET",
                     "KOLLIFACTORY_JIRA_WEBHOOK_SECRET", "KOLLIFACTORY_TOKEN", "`triggers.schedule_minutes`",
                     "/api/run", "factory/bin/serve", "crontab"):
            self.assertTrue(text in readme, f"README.md doesn't mention {text}")


if __name__ == "__main__":
    unittest.main()
