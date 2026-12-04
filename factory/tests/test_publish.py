"""The gate's publish checks: what a branch may not ship even when its checks pass."""

import json
import os
import unittest

from harness import FactoryCase

SUBTRACT = {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef subtract(a, b):\n    return a - b\n"}


class PublishChecks(FactoryCase):
    config = {"publish": {"max_changed_files": 5, "max_file_bytes": 1000}}

    def setUp(self):
        super().setUp()
        self.id = self.start_job()

    def gate(self, *flags):
        res = self.bin("gate", self.id, *flags, check=False)
        name = "merge-checks.md" if "--merge" in flags else "checks.md"
        return res, (self.job_dir(self.id) / "round-1" / name).read_text()

    def assert_fails_with(self, text):
        res, report = self.gate()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertTrue(report.startswith("GATE: FAIL\n"), report)
        self.assertIn(text, report.split("## Publish checks", 1)[1].split("## checks.sh", 1)[0])
        return report

    def test_an_ordinary_change_passes(self):
        self.commit(self.id, SUBTRACT)
        res, report = self.gate()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(report.startswith("GATE: PASS\n"))
        self.assertIn("No violations.", report)

    def test_a_new_ci_workflow_is_forbidden(self):
        self.commit(self.id, {".github/workflows/deploy.yml": "on: push\n"})
        self.assert_fails_with("forbidden path: .github/workflows/deploy.yml (added)")

    def test_a_symbolic_link_fails(self):
        os.symlink("calc.py", self.worktree(self.id) / "alias.py")
        self.commit(self.id, {})
        self.assert_fails_with("symbolic link: alias.py")

    def test_a_submodule_fails(self):
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.remote), "vendor/lib",
                 cwd=self.worktree(self.id))
        self.commit(self.id, {})
        self.assert_fails_with("submodule: vendor/lib")

    def test_an_oversized_file_fails_with_its_size_and_the_limit(self):
        self.commit(self.id, {"data.txt": "x" * 2000})
        self.assert_fails_with("too large: data.txt is 2000 bytes; the limit is 1000")

    def test_too_many_files_fails_with_the_count_and_the_limit(self):
        self.commit(self.id, {f"f{n}.txt": "x\n" for n in range(6)})
        self.assert_fails_with("too many files: 6 changed; the limit is 5")

    def test_a_modified_protected_file_fails(self):
        self.commit(self.id, {"factory/checks.sh": "#!/usr/bin/env bash\nexit 0\n"})
        self.assert_fails_with("protected path: factory/checks.sh (modified)")

    def test_a_failing_check_and_a_violation_are_both_reported(self):
        self.commit(self.id, {"test_calc.py": "def test_broken():\n    assert False\n",
                              ".github/workflows/x.yml": "on: push\n"})
        report = self.assert_fails_with("forbidden path: .github/workflows/x.yml (added)")
        self.assertIn("checks.sh failed with exit 1", report)

    def test_a_branch_cannot_raise_its_own_limits(self):
        config = json.loads((self.repo / "factory/config.json").read_text())
        config["publish"]["max_file_bytes"] = 10 ** 9
        self.commit(self.id, {"factory/config.json": json.dumps(config), "data.txt": "x" * 2000})
        report = self.assert_fails_with("too large: data.txt is 2000 bytes; the limit is 1000")
        self.assertIn("protected path: factory/config.json (modified)", report)

    def test_the_gate_after_the_final_sync_reports_violations_too(self):
        self.commit(self.id, {".github/workflows/deploy.yml": "on: push\n"})
        res, report = self.gate("--merge")
        self.assertEqual(res.returncode, 1)
        self.assertIn("forbidden path: .github/workflows/deploy.yml (added)", report)


class CheckReportsPublishRules(FactoryCase):
    def test_check_prints_the_limits_and_forbidden_paths(self):
        out = self.bin("check", check=False).stdout
        self.assertIn("publish limits: at most 200 changed files and 1000000 bytes per file; "
                      "forbidden paths: .github/workflows/*", out)


if __name__ == "__main__":
    unittest.main()
