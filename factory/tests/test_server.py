"""The server: the dashboard page, the JSON API, the live stream, the actions and who may use them."""

import json
import threading
import unittest

from harness import HAPPY, FactoryCase

JOB = "001-add-a-subtract-function"
TOKEN = "operator-token-0123456789"


class Api(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.id = self.start_job()
        self.url = self.serve()

    def test_it_serves_the_dashboard_and_health_says_nothing_about_jobs(self):
        status, page = self.http(self.url + "/")
        self.assertEqual(status, 200)
        self.assertTrue("<title>" in page, "the dashboard page was not served")
        status, health = self.http(self.url + "/healthz")
        self.assertEqual((status, health), (200, {"ok": True, "runner": False}))

    def test_state_lists_jobs_the_queue_and_whether_a_runner_is_active(self):
        status, state = self.http(self.url + "/api/state")
        self.assertEqual(status, 200)
        job = state["jobs"][0]
        self.assertEqual((job["id"], job["stage"], job["issue"]), (self.id, "build", "AI6-1"))
        self.assertEqual(state["queue"][0]["action"], "resume")
        self.assertIsNone(state["run"])
        self.assertEqual(state["config"]["concurrency"], 3)

    def test_a_jobs_events_and_files_can_be_read(self):
        events = self.http(f"{self.url}/api/jobs/{self.id}/events")[1]
        self.assertEqual([e["to"] for e in events if e["type"] == "stage"], ["intake", "spec", "build"])
        self.assertEqual(len(self.http(f"{self.url}/api/jobs/{self.id}/events?after=2")[1]), len(events) - 2)
        files = self.http(f"{self.url}/api/jobs/{self.id}/files")[1]
        for name in ("intake.md", "spec.md", "issue.md", "events.jsonl", "job.json"):
            self.assertIn(name, files)
        status, text = self.http(f"{self.url}/api/jobs/{self.id}/file?path=spec.md")
        self.assertEqual(status, 200)
        self.assertTrue(text.startswith("# Spec"))

    def test_nothing_outside_a_jobs_folder_is_served(self):
        self.write(".env", "JIRA_API_TOKEN=do-not-serve-this\n")
        (self.job_dir(self.id) / "link.md").symlink_to(self.repo / ".env")
        for path in ("../../../.env", "..%2F..%2F..%2F.env", str(self.repo / ".env"), "link.md", "../../config.json"):
            status, body = self.http(f"{self.url}/api/jobs/{self.id}/file?path={path}")
            self.assertEqual(status, 404, path)
            self.assertNotIn("do-not-serve-this", json.dumps(body))
        self.assertEqual(self.http(f"{self.url}/api/jobs/..%2F..%2Fbin/files")[0], 404)
        self.assertEqual(self.http(f"{self.url}/factory/config.json")[0], 404)
        self.assertEqual(self.http(f"{self.url}/.env")[0], 404)

    def test_the_stream_sends_new_events_and_a_reconnect_gets_what_it_missed(self):
        got = []
        reader = threading.Thread(target=lambda: got.extend(self.sse(self.url + "/api/stream", 1)))
        reader.start()
        self.bin("job", "advance", self.id, "gate", check=False)  # refused: one new event
        reader.join(25)
        self.assertEqual(len(got), 1)
        cursor, data = got[0]
        self.assertEqual(json.loads(data)["type"], "refused")
        # While nobody listens, two more things happen.
        self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nStuck.\n", root=self.job_dir(self.id))
        self.bin("job", "advance", self.id, "needs-human")
        self.bin("job", "reject", self.id, stdin="Drop it.\n")
        missed = self.sse(self.url + "/api/stream", 3, headers={"Last-Event-ID": cursor})
        self.assertEqual([json.loads(d)["type"] for _, d in missed], ["stage", "operator", "stage"])
        self.assertEqual(json.loads(missed[-1][1])["to"], "rejected")

    def test_an_agents_saved_output_is_streamed(self):
        out = self.job_dir(self.id) / "round-1/builder-1.jsonl"
        out.write_text('{"type":"assistant","n":1}\n{"type":"result","total_cost_usd":0.1}\n')
        events = self.sse(f"{self.url}/api/jobs/{self.id}/output?path=round-1/builder-1.jsonl", 3)
        self.assertEqual([json.loads(d).get("type") for _, d in events[:2]], ["assistant", "result"])


class Actions(FactoryCase):
    config = {"mode": "local"}

    def setUp(self):
        super().setUp()
        self.id = self.start_job()
        self.url = self.serve()

    def post(self, path, data=None, **kwargs):
        return self.http(self.url + path, data or {}, **kwargs)

    def escalate(self):
        self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nStuck.\n", root=self.job_dir(self.id))
        self.bin("job", "advance", self.id, "needs-human")

    def test_feedback_goes_through_the_job_script_and_starts_a_run(self):
        self.escalate()
        self.claude_rules(HAPPY)
        status, body = self.post(f"/api/jobs/{self.id}/feedback", {"text": "Use sqlite."})
        self.assertEqual((status, body["ok"]), (200, True))
        self.assertIn("Use sqlite.", (self.job_dir(self.id) / "feedback-1.md").read_text())
        operator = self.events(self.id, "operator")[-1]
        self.assertEqual((operator["action"], operator["source"]), ("feedback", "dashboard"))
        self.wait_for(lambda: self.job(self.id)["stage"] == "ready", seconds=90, what="the run to finish the job")
        self.assertEqual(self.events(kind="run.started")[0]["trigger"], "dashboard")

    def test_a_refused_action_changes_nothing_and_returns_the_scripts_message(self):
        status, body = self.post(f"/api/jobs/{self.id}/feedback", {"text": "Make it blue."})
        self.assertEqual((status, body["ok"]), (409, False))
        self.assertEqual(body["message"], f"{self.id} is in build, not needs-human or ready")
        self.assertEqual(self.job(self.id)["stage"], "build")

    def test_reject_budget_and_preview(self):
        status, body = self.post(f"/api/jobs/{self.id}/budget", {"usd": 42})
        self.assertEqual((status, self.job(self.id)["budget_usd"]), (200, 42.0))
        self.assertEqual(self.post(f"/api/jobs/{self.id}/preview", {"action": "sideways"})[0], 400)
        status, body = self.post(f"/api/jobs/{self.id}/preview", {"action": "start"})
        self.assertEqual(status, 200)
        self.assertIn("no app started: set preview.command", body["message"])
        self.escalate()
        self.assertEqual(self.post(f"/api/jobs/{self.id}/reject", {"text": "Not now."})[0], 200)
        self.assertEqual(self.job(self.id)["stage"], "rejected")
        self.assertEqual(self.post("/api/jobs/999-nope/reject", {"text": "x"})[0], 404)

    def test_run_and_stop(self):
        self.claude_rules([{"agent": "builder", "sleep": 60}])
        status, body = self.post("/api/run", {"ticket": "ai6-1"})
        self.assertEqual((status, body["message"]), (200, "Run started for AI6-1."))
        self.wait_for(lambda: self.http(self.url + "/api/state")[1]["run"], what="the runner to be active")
        state = self.http(self.url + "/api/state")[1]
        self.assertEqual(state["run"]["trigger"], "dashboard")
        self.wait_for(lambda: self.http(self.url + "/api/state")[1]["jobs"][0]["running"], what="a running agent")
        running = self.http(self.url + "/api/state")[1]["jobs"][0]["running"][0]
        self.assertEqual((running["agent"], running["output"]), ("builder", "round-1/builder-1.jsonl"))
        self.assertIn("will look for new work", self.post("/api/run")[1]["message"])
        status, body = self.post("/api/stop")
        self.assertEqual(status, 200)
        self.assertIn("stopped runner", body["message"])
        self.assertIsNone(self.http(self.url + "/api/state")[1]["run"])
        self.assertEqual(self.post("/api/run", {"ticket": "not a key"})[0], 400)


class LoopbackRules(FactoryCase):
    def setUp(self):
        super().setUp()
        self.id = self.start_job()
        self.url = self.serve()

    def test_a_request_from_another_sites_page_is_rejected(self):
        path = f"{self.url}/api/jobs/{self.id}/budget"
        self.assertEqual(self.http(path, {"usd": 99}, headers={"Origin": "http://evil.test"})[0], 403)
        self.assertEqual(self.http(path, {"usd": 99}, headers={"X-Kollifactory": ""})[0], 403)
        self.assertEqual(self.http(path, b"usd=99", headers={"X-Kollifactory": "",
                                                              "Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        self.assertEqual(self.job(self.id)["budget_usd"], 20.0)
        same_origin = self.url.replace("http://", "")
        self.assertEqual(self.http(path, {"usd": 30}, headers={"Origin": self.url, "Host": same_origin})[0], 200)

    def test_a_request_by_another_host_name_is_rejected(self):
        self.assertEqual(self.http(self.url + "/api/state", headers={"Host": "evil.test:8765"})[0], 403)
        self.assertEqual(self.http(self.url + "/api/state", headers={"Host": "localhost:8765"})[0], 200)


class Token(FactoryCase):
    def test_it_refuses_a_public_address_without_a_token(self):
        res = self.bin("serve", "--host", "0.0.0.0", "--port", "0", check=False)
        self.assertEqual(res.returncode, 1)
        self.assertIn("without an operator token. Set KOLLIFACTORY_TOKEN", res.stderr)

    def test_with_a_token_every_request_needs_it(self):
        job_id = self.start_job()
        url = self.serve("--host", "0.0.0.0", env={"KOLLIFACTORY_TOKEN": TOKEN})
        status, body = self.http(url + "/api/state")
        self.assertEqual(status, 401)
        self.assertNotIn(job_id, json.dumps(body))
        self.assertEqual(self.http(url + "/")[0], 303)
        self.assertEqual(self.http(url + "/api/state", headers={"Authorization": "Bearer wrong"})[0], 401)
        bearer = {"Authorization": f"Bearer {TOKEN}"}
        self.assertEqual(self.http(url + "/api/state", headers=bearer)[1]["jobs"][0]["id"], job_id)
        self.assertEqual(self.http(f"{url}/api/jobs/{job_id}/budget", {"usd": 5}, headers={"X-Kollifactory": ""})[0], 401)
        self.assertEqual(self.http(f"{url}/api/jobs/{job_id}/budget", {"usd": 5},
                                   headers={**bearer, "X-Kollifactory": ""})[0], 200)
        self.assertEqual(self.http(url + "/healthz")[0], 200)

    def test_the_login_page_trades_the_token_for_a_cookie(self):
        url = self.serve(env={"KOLLIFACTORY_TOKEN": TOKEN})
        self.assertEqual(self.http(url + "/login", b"token=nope")[0], 401)
        status, _ = self.http(url + "/login", f"token={TOKEN}".encode())
        cookie = self.last_headers["Set-Cookie"]
        self.assertEqual(status, 303)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn(TOKEN, cookie)
        status, page = self.http(url + "/", headers={"Cookie": cookie.split(";")[0]})
        self.assertEqual(status, 200)
        self.assertTrue("<title>" in page, "the dashboard page was not served")


if __name__ == "__main__":
    unittest.main()
