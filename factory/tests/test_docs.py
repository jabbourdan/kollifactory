"""The docs and the shipped config agree with the defaults in factory/bin/common.py."""

import importlib.util
import json
import re
import subprocess
import sys
import unittest

from harness import SRC

sys.dont_write_bytecode = True  # like the scripts: no __pycache__ beside them
spec = importlib.util.spec_from_file_location("common", SRC / "factory/bin/common.py")
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)

README = (SRC / "README.md").read_text()
DESIGN = (SRC / "DESIGN.md").read_text()
SHIPPED = json.loads((SRC / "factory/config.json").read_text())


class PublishDocs(unittest.TestCase):
    def test_readme_names_the_publish_keys_and_their_defaults(self):
        for key in ("forbidden_paths", "protected_paths", "publish.max_changed_files", "publish.max_file_bytes"):
            self.assertIn(f"`{key}`", README)
        self.assertIn(f"more than {common.DEFAULTS['publish']['max_changed_files']} files", README)
        self.assertEqual(common.DEFAULTS["publish"]["max_file_bytes"], 1000000)  # README says 1 MB

    def test_shipped_config_matches_the_defaults(self):
        self.assertEqual(SHIPPED["publish"], common.DEFAULTS["publish"])
        self.assertEqual(SHIPPED["forbidden_paths"], common.DEFAULTS["forbidden_paths"])

    def test_design_describes_the_publish_checks(self):
        for key in ("forbidden_paths", "publish.max_changed_files", "publish.max_file_bytes"):
            self.assertIn(f"`{key}`", DESIGN)


class DashboardDocs(unittest.TestCase):
    def test_the_readme_starts_the_dashboard_with_serve_and_its_images_exist(self):
        self.assertTrue("factory/bin/serve" in README and "http.server" not in README, "README still uses the old server")
        self.assertTrue("http.server" not in (SRC / "INSTALL.md").read_text(), "INSTALL.md still uses the old server")
        for image in re.findall(r"\]\((docs/images/[^)]+)\)", README):
            self.assertTrue((SRC / image).is_file(), f"{image} is missing")

    def test_the_page_talks_to_the_api_and_escapes_what_it_shows(self):
        page = (SRC / "factory/dashboard.html").read_text()
        self.assertTrue("api('state')" in page and "DOMParser" not in page, "the page still scrapes a directory listing")
        self.assertTrue("X-Kollifactory" in page, "actions must carry the header other sites can't send")
        self.assertTrue("/factory run" not in page.replace("/kollifactory run", ""), "the page still says /factory")


class DesignDocs(unittest.TestCase):
    def test_the_design_no_longer_describes_the_older_factory(self):
        for stale in ("gh pr merge", "GitHub issues labeled", "factory:needs-human", "SubagentStop",
                      "one orchestrator", "http.server 8765", "prices_usd_per_mtok"):
            self.assertTrue(stale not in DESIGN and stale not in README, f"the docs still say {stale!r}")

    def test_the_design_lists_every_stage_the_job_script_knows(self):
        job = (SRC / "factory/bin/job").read_text()
        stages = set(re.findall(r'^    "([a-z-]+)": \{', job.split("TRANSITIONS = {")[1].split("}\n")[0], re.M))
        self.assertTrue({"ci", "finalizing", "intake"} <= stages)
        for stage in stages | {"merged", "rejected", "ready"}:
            self.assertTrue(f"`{stage}`" in DESIGN, f"DESIGN.md doesn't list the stage {stage}")


class CommandDocs(unittest.TestCase):
    def test_every_factory_script_the_docs_name_exists(self):
        skill = (SRC / ".claude/skills/kollifactory/SKILL.md").read_text()
        for text in (README, DESIGN, skill, (SRC / "INSTALL.md").read_text()):
            for name in set(re.findall(r"factory/bin/([a-z][a-z.-]*)", text)):
                self.assertTrue((SRC / "factory/bin" / name).is_file(), f"factory/bin/{name}")

    def test_the_runner_commands_in_the_readme_are_accepted(self):
        for flags in (["--help"], ["--status"]):
            res = subprocess.run([str(SRC / "factory/bin/run"), *flags], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
        for line in ("factory/bin/run --status", "factory/bin/run --stop", "factory/bin/run <KEY>"):
            self.assertIn(line, README)

    def test_the_skill_starts_the_runner_and_never_spawns_agents_itself(self):
        skill = (SRC / ".claude/skills/kollifactory/SKILL.md").read_text()
        self.assertIn("factory/bin/run --trigger skill", skill)
        self.assertNotIn("subagent_type", skill)
        self.assertNotIn("SendMessage", skill)


if __name__ == "__main__":
    unittest.main()
