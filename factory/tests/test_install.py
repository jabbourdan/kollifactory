"""INSTALL.md's copy list matches what the repository ships."""

import re
import unittest

from harness import SRC

NOT_INSTALLED = ("factory/tests/", "factory/jobs/")


class CopyList(unittest.TestCase):
    def setUp(self):
        text = (SRC / "INSTALL.md").read_text()
        block = re.search(r"## 1\. Copy.*?```\n(.*?)```", text, re.S).group(1)
        self.listed = set(block.split())

    def test_every_listed_file_exists(self):
        missing = sorted(f for f in self.listed if not (SRC / f).is_file())
        self.assertEqual(missing, [])

    def test_every_factory_file_is_listed(self):
        shipped = set()
        for root in (".claude/agents", ".claude/skills", "factory"):
            for path in (SRC / root).rglob("*"):
                rel = path.relative_to(SRC).as_posix()
                if path.is_file() and "__pycache__" not in rel and not rel.startswith(NOT_INSTALLED):
                    shipped.add(rel)
        self.assertEqual(sorted(shipped - self.listed), [])


if __name__ == "__main__":
    unittest.main()
