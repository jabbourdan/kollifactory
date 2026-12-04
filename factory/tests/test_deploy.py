"""Deployment: following the base branch, starting and stopping cleanly, and the container's entry point."""

import json
import os
import shutil
import signal
import unittest

from harness import BUILD, HAPPY, SRC, FactoryCase

JOB = "001-add-a-subtract-function"
DEPLOYED = {"KOLLIFACTORY_REPO": "owner/repo", "KOLLIFACTORY_TOKEN": "operator-token-0123456789",
            "ANTHROPIC_API_KEY": "sk-ant-test-key-000000", "PORT": "0"}


class TrackBase(FactoryCase):
    config = {"mode": "local"}

    def push_config_change(self):
        """Someone merges a config change to the base branch: every job may now spend 7 dollars."""
        other = self.tmp / "other"
        self.git("clone", "-q", str(self.remote), str(other), cwd=self.tmp)
        config = json.loads((other / "factory/config.json").read_text())
        config["budget"] = {"per_job_usd": 7, "per_day_usd": None}
        (other / "factory/config.json").write_text(json.dumps(config, indent=2) + "\n")
        self.git("commit", "-qam", "Lower the job budget", cwd=other)
        self.git("push", "-q", cwd=other)
        return self.git("rev-parse", "HEAD", cwd=other).stdout.strip()

    def test_a_deployed_runner_uses_what_was_merged_to_the_base_branch(self):
        merged = self.push_config_change()
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.bin("run", env={"KOLLIFACTORY_TRACK_BASE": "1"})
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), merged)
        self.assertEqual(self.job(JOB)["budget_usd"], 7)
        sync = self.events(kind="base.sync")[0]
        self.assertEqual((sync["ok"], sync["commit"]), (True, merged))

    def test_on_a_laptop_the_main_checkout_is_left_alone(self):
        before = self.git("rev-parse", "HEAD").stdout.strip()
        self.push_config_change()
        self.jira.add("AI6-1", "Add a subtract function")
        self.claude_rules(HAPPY)
        self.bin("run")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), before)
        self.assertEqual(self.job(JOB)["budget_usd"], 20.0)


class BootAndStop(FactoryCase):
    config = {"mode": "local"}

    def test_a_restart_carries_on_with_an_unfinished_job_by_itself(self):
        job_id = self.start_job()
        self.claude_rules(HAPPY)
        self.serve("--run-on-boot")
        self.wait_for(lambda: self.job(job_id)["stage"] == "ready", seconds=90, what="the job to finish")
        self.assertEqual(self.events(kind="run.started")[0]["trigger"], "boot")

    def test_without_unfinished_jobs_a_start_runs_nothing(self):
        self.serve("--run-on-boot")
        self.assertEqual(self.http(self.url_of_server() + "/healthz")[0], 200)
        self.assertEqual(self.events(kind="run.started"), [])

    def url_of_server(self):
        return "http://127.0.0.1:" + str(self.server_port)

    def serve(self, *args, env=None):
        url = super().serve(*args, env=env)
        self.server_port = int(url.rsplit(":", 1)[1])
        return url

    def test_a_stop_signal_ends_the_agents_releases_the_lease_and_stops_the_server(self):
        job_id = self.start_job()
        self.claude_rules([{**BUILD, "sleep": 120}])
        self.serve("--run-on-boot")
        self.wait_for(lambda: "builder" in self.agents_called(), seconds=40, what="the builder")
        agent = int((self.repo / "factory/jobs/.run.pids").read_text().split()[0])
        self.server.send_signal(signal.SIGTERM)
        self.assertEqual(self.server.wait(40), 0)
        self.assertRaises(OSError, os.kill, agent, 0)
        self.assertIn("no runner is active", self.bin("run", "--status").stdout)
        self.assertEqual(self.job(job_id)["stage"], "build")
        self.assertEqual(self.events(kind="run.finished")[0]["reason"], "stopped")


class EntryPoint(FactoryCase):
    config = {"mode": "remote"}

    def entry(self, env, check=False):
        return self.sh("bash", SRC / "deploy/entrypoint.sh", check=check,
                       env={"KOLLIFACTORY_WORK": str(self.tmp), **env})

    def test_it_names_every_missing_setting_and_serves_nothing(self):
        res = self.entry({"GH_TOKEN": "", "JIRA_API_TOKEN": ""})
        self.assertEqual(res.returncode, 1)
        for name in ("KOLLIFACTORY_REPO", "KOLLIFACTORY_TOKEN", "GH_TOKEN", "JIRA_API_TOKEN",
                     "ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN"):
            self.assertIn(f"  - {name}", res.stderr)
        self.assertNotIn("JIRA_EMAIL", res.stderr)
        self.assertNotIn("Kollifactory dashboard", res.stdout)

    def test_it_refuses_a_repository_without_the_factory(self):
        shutil.rmtree(self.repo / "factory/bin")
        res = self.entry(DEPLOYED)
        self.assertEqual(res.returncode, 1)
        self.assertIn("has no factory/bin/serve on its default branch", res.stderr)

    def test_it_refuses_to_start_when_the_projects_checks_fail_on_the_base_branch(self):
        self.write("factory/checks.sh", "#!/usr/bin/env bash\necho no node here >&2\nexit 127\n")
        res = self.entry(DEPLOYED)
        self.assertEqual(res.returncode, 1)
        self.assertIn("factory/checks.sh fails on the current checkout (exit 127)", res.stdout)
        self.assertIn("Fix what the check above lists as FAIL", res.stderr)

    def test_with_everything_set_it_checks_the_project_and_serves_on_every_address(self):
        import subprocess
        proc = subprocess.Popen(["bash", str(SRC / "deploy/entrypoint.sh")], cwd=self.tmp, text=True,
                                env={**self.env, "KOLLIFACTORY_WORK": str(self.tmp), **DEPLOYED},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close()))
        lines = []
        for line in proc.stdout:
            lines.append(line)
            if "Kollifactory dashboard" in line:
                break
        out = "".join(lines)
        self.assertIn("Ready. Run /kollifactory run", out)
        self.assertIn("Kollifactory dashboard: http://0.0.0.0:", out)
        self.assertIn("(operator token required)", out)
        self.assertIn(["auth", "setup-git"], [c["argv"] for c in self.calls("gh")])
        port = out.rsplit("http://0.0.0.0:", 1)[1].split("/")[0]
        self.assertEqual(self.http(f"http://127.0.0.1:{port}/healthz")[0], 200)
        self.assertEqual(self.http(f"http://127.0.0.1:{port}/api/state")[0], 401)


class Check(FactoryCase):
    def run_check(self, config=None, env=None):
        if config:
            path = self.repo / "factory/config.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), **config}))
        return self.bin("check", check=False, env=env).stdout

    def test_it_reports_budgets_triggers_and_the_server(self):
        out = self.run_check()
        for line in ("ok    budget.per_job_usd is $20.00", "ok    budget.per_day_usd is null",
                     "ok    no schedule:", "ok    the dashboard listens on 127.0.0.1: this machine only",
                     "ok    the Github webhook is off", "ok    Claude Code 2.1.334"):
            self.assertIn(line, out)

    def test_bad_values_fail_with_their_fix(self):
        out = self.run_check({"budget": {"per_job_usd": -5, "per_day_usd": "lots"},
                              "triggers": {"schedule_minutes": "soon"}, "server": {"host": "0.0.0.0", "port": 8765},
                              "agents": {"timeout_minutes": 0}, "env_passthrough": ["GH_TOKEN"]})
        for line in ("FAIL  budget.per_job_usd is -5", "FAIL  budget.per_day_usd is 'lots'",
                     "FAIL  triggers.schedule_minutes is 'soon'", "FAIL  agents.timeout_minutes is 0",
                     "FAIL  server.host is 0.0.0.0, but there is no operator token",
                     "warn  env_passthrough lists GH_TOKEN",
                     "fix: set KOLLIFACTORY_TOKEN in the environment or .env"):
            self.assertIn(line, out)
        self.assertIn("Not ready:", out)

    def test_a_public_address_with_a_token_and_webhook_secrets_is_fine(self):
        out = self.run_check({"server": {"host": "0.0.0.0", "port": 8765}},
                             env={"KOLLIFACTORY_TOKEN": "operator-token-0123456789",
                                  "KOLLIFACTORY_GITHUB_WEBHOOK_SECRET": "github-hook-secret-1"})
        self.assertIn("ok    the dashboard listens on 0.0.0.0 and requires the operator token", out)
        self.assertIn("ok    the Github webhook accepts signed deliveries at /hooks/github", out)

    def test_it_reports_the_address_the_server_is_started_on_not_only_the_configured_one(self):
        out = self.bin("check", "--host", "0.0.0.0", check=False,
                       env={"KOLLIFACTORY_TOKEN": "operator-token-0123456789"}).stdout
        self.assertIn("ok    the dashboard listens on 0.0.0.0 and requires the operator token", out)
        self.assertNotIn("this machine only", out)


class Recipe(unittest.TestCase):
    def test_the_recipe_bakes_in_no_credential_and_publishes_only_the_proxy(self):
        dockerfile = (SRC / "deploy/Dockerfile").read_text()
        compose = (SRC / "deploy/compose.yml").read_text()
        for word in ("TOKEN=", "API_KEY=", "SECRET="):
            self.assertNotIn(word, dockerfile)
        self.assertIn("USER factory", dockerfile)
        self.assertIn("Your project's toolchain", dockerfile)
        factory_service = compose.split("  proxy:")[0]
        self.assertNotIn("ports:", factory_service)
        self.assertIn('ports: ["80:80", "443:443"]', compose.split("  proxy:")[1])
        self.assertIn("env_file: .env", factory_service)
        example = (SRC / "deploy/.env.example").read_text()
        for line in example.splitlines():
            if "=" in line and not line.startswith("#"):
                self.assertEqual(line.split("=", 1)[1], "", f"{line.split('=')[0]} has a value in .env.example")

    def test_the_deploy_guide_exists_and_the_readme_links_it(self):
        guide = (SRC / "docs/deploy.md")
        self.assertTrue(guide.is_file(), "docs/deploy.md is missing")
        text = guide.read_text()
        for word in ("docker compose up -d --build", "KOLLIFACTORY_TOKEN", "/hooks/github", "toolchain", "local volume"):
            self.assertTrue(word in text, f"docs/deploy.md doesn't mention {word}")
        self.assertTrue("docs/deploy.md" in (SRC / "README.md").read_text(), "README.md doesn't link the guide")


if __name__ == "__main__":
    unittest.main()
