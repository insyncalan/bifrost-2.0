"""Row 1793 follow-up (the read of #530, ASK 1 and ASK 2): the docstring of bifrost/board_extra.py must say what the tree does.
queue_team and missing_status_options each have either a caller outside the tests (the docstring says where) or no caller (the docstring says NOT WIRED). A caller found by walking the source decides which."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import board_extra  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SELF = Path(board_extra.__file__).resolve()


def callers(name):
    """the non-test source files outside board_extra.py that call `name(`"""
    out = []
    for rel in ("engine/bifrost", "tools"):
        for p in sorted((ROOT / rel).rglob("*.py")):
            if p.resolve() != SELF and re.search(r"\b%s\(" % name, p.read_text()):
                out.append(str(p.relative_to(ROOT)))
    return out


def sentence(doc, name):
    """the docstring text from `name` to the end of its paragraph"""
    i = doc.find(name)
    return "" if i < 0 else doc[i:].split("\n\n", 1)[0]


class Wiring(unittest.TestCase):
    def check(self, name):
        doc = board_extra.__doc__ or ""
        who = callers(name)
        text = sentence(doc, name)
        self.assertTrue(text, "the docstring does not mention %s" % name)
        if who:
            for rel in who:
                self.assertIn(rel, doc, "%s is called by %s: the docstring must name it" % (name, rel))
            self.assertNotIn("NOT WIRED", text, name)
        else:
            self.assertIn("NOT WIRED", text, "%s has no caller outside the tests: the docstring must say NOT WIRED" % name)

    def test_queue_team_ask_1(self):
        self.check("queue_team")

    def test_missing_status_options_ask_2(self):
        self.check("missing_status_options")

    def test_the_docstring_claims_no_start_up_check_that_does_not_exist(self):
        doc = board_extra.__doc__ or ""
        if not callers("missing_status_options"):
            self.assertNotIn("a start-up check refuses to send", doc)


if __name__ == "__main__":
    unittest.main()
