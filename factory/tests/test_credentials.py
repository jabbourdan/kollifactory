"""Scripts hold the credentials: they publish, and branch code never sees a secret."""

import unittest

from harness import SRC, FactoryCase

SECRETS = {"KOLLIFACTORY_TOKEN": "operator-secret-value", "KOLLIFACTORY_GITHUB_WEBHOOK_SECRET": "gh-hook-secret-value",
           "KOLLIFACTORY_JIRA_WEBHOOK_SECRET": "jira-hook-secret-value"}
PRINT_ENV = "#!/usr/bin/env bash\nenv | sort\n"


class ScriptsPublish(FactoryCase):
    def ready_build(self):
        job_id = self.start_job(mode="remote")
        self.commit(job_id, {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef subtract(a, b):\n    return a - b\n"})
        self.write("build.md", "STATUS: READY\n\n## Summary\n- Added subtract.\n", root=self.job_dir(job_id))
        return job_id

    def test_a_builder_that_only_commits_ends_with_a_pushed_branch_and_one_draft_pr(self):
        job_id = self.ready_build()
        self.assertNotIn(f"factory/{job_id}", self.git("ls-remote", "origin").stdout)
        self.bin("job", "advance", job_id, "gate")
        head = self.git("rev-parse", "HEAD", cwd=self.worktree(job_id)).stdout.strip()
        self.assertIn(f"{head}\trefs/heads/factory/{job_id}", self.git("ls-remote", "origin").stdout)
        prs = self.gh_state()["prs"]
        self.assertEqual(len(prs), 1)
        pr = prs["1"]
        self.assertEqual((pr["draft"], pr["head"], pr["base"]), (True, f"factory/{job_id}", "main"))
        self.assertEqual(pr["title"], "AI6-1: Add a subtract function")
        self.assertIn("Jira: AI6-1", pr["body"])
        self.assertIn("- Added subtract.", pr["body"])
        self.assertEqual((self.job(job_id)["pr"], self.job(job_id)["stage"]), (1, "gate"))

    def test_an_existing_pr_is_reused_not_opened_twice(self):
        job_id = self.ready_build()
        self.sh("gh", "pr", "create", "--draft", "--base", "main", "--head", f"factory/{job_id}", "--title", "t")
        self.bin("job", "advance", job_id, "gate")
        self.assertEqual(len(self.gh_state()["prs"]), 1)
        self.assertEqual(self.job(job_id)["pr"], 1)

    def test_a_local_job_is_never_pushed_and_never_calls_gh(self):
        job_id = self.start_job(mode="local")
        self.commit(job_id, {"note.txt": "x\n"})
        self.write("build.md", "STATUS: READY\n", root=self.job_dir(job_id))
        self.bin("job", "advance", job_id, "gate")
        self.assertNotIn(f"factory/{job_id}", self.git("ls-remote", "origin").stdout)
        self.assertEqual(self.calls("gh"), [])


class ScrubbedEnvironment(FactoryCase):
    config = {"env_passthrough": ["NPM_REGISTRY_TOKEN", "GH_TOKEN"]}

    def checks_env(self, extra=None):
        job_id = self.start_job()
        self.write("factory/checks.sh", PRINT_ENV)
        self.commit(job_id, {"note.txt": "x\n"})
        self.bin("gate", job_id, env={**SECRETS, **(extra or {})})
        return (self.job_dir(job_id) / "round-1/checks.log").read_text()

    def test_checks_see_none_of_the_factory_credentials(self):
        log = self.checks_env()
        for name in ("GH_TOKEN", "JIRA_API_TOKEN", "JIRA_EMAIL", *SECRETS):
            self.assertNotIn(f"{name}=", log)
        self.assertIn("PATH=", log)
        self.assertIn("HOME=", log)

    def test_a_passthrough_name_reaches_the_checks_but_a_factory_credential_listed_there_does_not(self):
        log = self.checks_env({"NPM_REGISTRY_TOKEN": "registry-value"})
        self.assertIn("NPM_REGISTRY_TOKEN=registry-value", log)
        self.assertNotIn("GH_TOKEN=", log)

    def test_user_is_always_set_because_claude_looks_its_login_up_by_it(self):
        self.assertNotIn("USER", self.env)  # like cron: nothing sets it
        self.assertIn("USER=", self.checks_env())


class NoLeftovers(unittest.TestCase):
    def test_nothing_references_with_env_or_tells_an_agent_to_push(self):
        self.assertFalse((SRC / "factory/bin/with-env").exists())
        for root in (".claude", "factory/bin", "README.md", "INSTALL.md", ".env.example"):
            path = SRC / root
            for f in ([path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]):
                self.assertNotIn("with-env", f.read_text(), f)
        builder = (SRC / ".claude/agents/builder.md").read_text()
        self.assertNotIn("gh pr create", builder)
        self.assertNotIn("git push -u", builder)
        self.assertIn("Never push", builder)


if __name__ == "__main__":
    unittest.main()
