"""Blocked tickets wait: a Jira `is blocked by` link holds a ticket until its blockers are finished."""

import unittest

from harness import HAPPY, SRC, FactoryCase


class Blockers(FactoryCase):
    def rows(self):
        return [line.split("\t") for line in self.bin("job", "queue").stdout.splitlines()]

    def actions(self):
        return {r[1]: (r[0], r[4]) for r in self.rows()}

    def setUp(self):
        super().setUp()
        self.jira.add("AI6-1", "Add a subtract function")
        self.jira.add("AI6-2", "Add a multiply function")
        self.jira.block("AI6-1", "AI6-2")  # AI6-1 blocks AI6-2

    def test_a_blocked_ticket_is_held_and_its_blocker_is_not(self):
        got = self.actions()
        self.assertEqual(got["AI6-1"][0], "new")  # the outward side of the link holds nothing back
        self.assertEqual(got["AI6-2"], ("hold", "blocked by AI6-1"))
        refused = self.bin("job", "create", "AI6-2", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("AI6-2 is blocked by AI6-1", refused.stderr)
        self.assertEqual(self.agents_called(), [])

    def test_a_blocker_outside_the_queue_still_blocks_until_jira_says_done(self):
        self.jira.add("AI6-9", "Unlabeled prerequisite", labels=())
        self.jira.block("AI6-9", "AI6-1")
        self.assertEqual(self.actions()["AI6-1"], ("hold", "blocked by AI6-9"))
        self.jira.issues["AI6-9"]["status"] = "Done"
        self.assertEqual(self.actions()["AI6-1"][0], "new")

    def test_every_open_blocker_is_named_and_the_last_one_done_releases_the_ticket(self):
        self.jira.add("AI6-3", "Add a divide function")
        self.jira.block("AI6-3", "AI6-2")
        self.assertEqual(self.actions()["AI6-2"], ("hold", "blocked by AI6-1, AI6-3"))
        self.jira.issues["AI6-1"]["status"] = "Done"
        self.assertEqual(self.actions()["AI6-2"], ("hold", "blocked by AI6-3"))
        self.jira.issues["AI6-3"]["status"] = "Done"
        self.assertEqual(self.actions()["AI6-2"][0], "new")

    def test_a_chain_goes_one_link_at_a_time(self):
        self.jira.add("AI6-3", "Add a divide function")
        self.jira.block("AI6-2", "AI6-3")
        got = self.actions()
        self.assertEqual((got["AI6-1"][0], got["AI6-2"][0], got["AI6-3"]), ("new", "hold", ("hold", "blocked by AI6-2")))


class Slots(FactoryCase):
    config = {"concurrency": 1}

    def test_a_blocked_ticket_does_not_use_the_only_slot(self):
        self.jira.add("AI6-1", "Add a subtract function")  # first in line, but blocked
        self.jira.add("AI6-2", "Add a multiply function")
        self.jira.add("AI6-9", "Prerequisite", labels=())
        self.jira.block("AI6-9", "AI6-1")
        rows = {r[1]: (r[0], r[4]) for r in (line.split("\t") for line in self.bin("job", "queue").stdout.splitlines())}
        self.assertEqual(rows["AI6-1"], ("hold", "blocked by AI6-9"))
        self.assertEqual(rows["AI6-2"][0], "new")


class Waves(FactoryCase):
    """A run builds what it can, and the next one, after a person merges, builds what that unblocked."""

    config = {"mode": "remote"}

    def test_the_dependent_ticket_starts_when_a_person_merges_the_blockers_pr(self):
        self.jira.add("AI6-1", "Add a subtract function")
        self.jira.add("AI6-2", "Add a multiply function")
        self.jira.block("AI6-1", "AI6-2")
        self.claude_rules(HAPPY)
        out = self.bin("run").stdout
        self.assertIn("AI6-2: hold: blocked by AI6-1", out)
        first = "001-add-a-subtract-function"
        self.assertEqual(self.job(first)["stage"], "ready")  # ready is not merged: the base doesn't have its code yet
        self.assertFalse((self.repo / "factory/jobs/002-add-a-multiply-function").exists())
        self.gh_update(lambda state: state["prs"]["1"].__setitem__("state", "MERGED"))  # a person merges; Jira stays open
        self.bin("run")
        self.assertEqual(self.job(first)["stage"], "merged")
        self.assertEqual(self.job("002-add-a-multiply-function")["stage"], "ready")


class Docs(unittest.TestCase):
    def test_the_docs_say_how_to_block_a_ticket(self):
        for name in ("README.md", "DESIGN.md"):
            self.assertTrue("is blocked by" in (SRC / name).read_text(), f"{name} doesn't explain blocked tickets")


if __name__ == "__main__":
    unittest.main()
