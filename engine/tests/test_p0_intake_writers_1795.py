"""Row 1795 (AP1, strict reading): every event type of rules/transitions.json is written by a named file that exists and builds it, or is marked human-only.
feed.WRITER says who ("feed", "engine", "human"); this file checks the claim against the tree: an "engine" type must have a file in feed.ENGINE_WRITERS that holds the type's name as a quoted word."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import feed  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def quoted(text, name):
    return re.search(r"""["']%s["']""" % re.escape(name), text) is not None


class Writers(unittest.TestCase):
    def engine_types(self):
        return sorted(n for n, w in feed.WRITER.items() if w == "engine" and n not in feed.WRITER_ROW)

    def test_every_engine_type_names_a_writer_file_that_builds_it(self):
        named = getattr(feed, "ENGINE_WRITERS", None)
        self.assertIsInstance(named, dict, "feed.ENGINE_WRITERS is missing")
        self.assertEqual(sorted(named), self.engine_types())              # no engine type without a named file, no name for a type that is not engine
        for etype, rel in sorted(named.items()):
            p = ROOT / rel
            self.assertTrue(p.is_file(), "%s: %s is not a file" % (etype, rel))
            self.assertNotEqual(p, Path(feed.__file__).resolve(), etype)          # feed.py only lists the type: it is no writer
            self.assertTrue(quoted(p.read_text(), etype), "%s: %s does not hold the name" % (etype, rel))

    def test_the_types_waiting_for_a_writer_row_have_no_file_that_builds_them(self):
        self.assertEqual(sorted(feed.WRITER_ROW), ["BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT"])
        self.assertEqual(feed.WRITER_ROW, {"BUILD_ROUND_LIMIT_HIT": 1958, "QA_TIMEOUT": 1958})          # one writer row for both
        for etype in sorted(feed.WRITER_ROW):
            self.assertEqual(feed.WRITER.get(etype), "engine", etype)          # automatic, so never human
            self.assertNotIn(etype, feed.ENGINE_WRITERS)                       # and no writer is claimed
            for rel in ("engine/bifrost", "tools", "engine/tower"):
                for p in (ROOT / rel).glob("*.py"):
                    if p.name not in ("feed.py", "audit_ready.py"):
                        self.assertFalse(quoted(p.read_text(), etype), "%s is now named in %s: name it as a writer" % (etype, p))

    def test_branch_created_is_written_by_the_pickup_path(self):
        self.assertEqual(getattr(feed, "ENGINE_WRITERS", {}).get("BRANCH_CREATED"), "tools/pickup_path.py")

    def test_the_types_with_no_writer_are_human_only(self):
        for etype in ("READY_CHECK_FAILED", "MERGE_DONE_CHECK_FAILED"):
            self.assertEqual(feed.WRITER.get(etype), "human", etype)

    def test_a_human_only_type_has_no_file_that_builds_it(self):
        for etype, w in sorted(feed.WRITER.items()):
            if w != "human":
                continue
            for rel in ("engine/bifrost", "tools"):
                for p in (ROOT / rel).glob("*.py"):
                    if p.name in ("feed.py", "audit_ready.py"):
                        continue
                    self.assertFalse(re.search(r"""["']type["']\s*:\s*["']%s["']""" % etype, p.read_text()), "%s is built by %s" % (etype, p))


if __name__ == "__main__":
    unittest.main()
