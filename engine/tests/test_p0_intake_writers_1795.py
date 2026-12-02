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


def emits(text, name):
    """an EMISSION form: the event dict or envelope built with the type, not a mention (a list, a comparison, a docstring)"""
    n = re.escape(name)
    forms = (r"""["']type["']\s*:\s*["']%s["']""" % n, r"""["']name["']\s*:\s*["']%s["']""" % n, r"""["']type["']\]\s*=\s*["']%s["']""" % n, r"""\btype\s*=\s*["']%s["']""" % n)
    return any(re.search(f, text) for f in forms)


# types whose event is built from a variable: the file must hold BOTH forms (the name given to the variable, and the dict that uses it)
VARIABLE_FORMS = {"QA_FAILED": (r"""["']type["']\s*:\s*v\b""", r"\bverdict\("), "QA_PASSED": (r"""["']type["']\s*:\s*v\b""", r"\bverdict\("),      # qa_glue.verdict_event; tools/qa_submit.py the same
                  "MERGED_EXTERNAL": (r"""\bEXTERNAL\s*=\s*["']MERGED_EXTERNAL["']""", r"""["']type["']\s*:\s*etype\b""")}


def python_files():
    """every .py of the repo outside tests, caches and node_modules: the scans below do not stop at a folder list"""
    for p in sorted(ROOT.rglob("*.py")):
        parts = p.relative_to(ROOT).parts
        if "tests" in parts or "node_modules" in parts or "__pycache__" in parts or p.name in ("feed.py", "audit_ready.py"):
            continue
        yield p


class Writers(unittest.TestCase):
    def engine_types(self):
        return sorted(n for n, w in feed.WRITER.items() if w == "engine")

    def test_every_engine_type_names_a_writer_file_that_builds_it(self):
        named = getattr(feed, "ENGINE_WRITERS", None)
        self.assertIsInstance(named, dict, "feed.ENGINE_WRITERS is missing")
        self.assertEqual(sorted(named), self.engine_types())              # no engine type without a named file, no name for a type that is not engine
        for etype, rel in sorted(named.items()):
            p = ROOT / rel
            self.assertTrue(p.is_file(), "%s: %s is not a file" % (etype, rel))
            self.assertNotEqual(p, Path(feed.__file__).resolve(), etype)          # feed.py only lists the type: it is no writer
            text = p.read_text()
            if etype in VARIABLE_FORMS:
                for form in VARIABLE_FORMS[etype]:
                    self.assertTrue(re.search(form, text), "%s: %s lacks the form %s" % (etype, rel, form))
            else:
                self.assertTrue(emits(text, etype), "%s: %s does not build the event (an emission form)" % (etype, rel))

    def test_the_types_waiting_for_a_writer_row_have_no_file_that_builds_them(self):
        # kept under this name (row 1958 built the writer, so no type waits any more): no type is left without a file, and the two former waiters now name theirs
        self.assertFalse(hasattr(feed, "WRITER_ROW"))
        self.assertEqual(len(feed.ENGINE_WRITERS), 14)                       # 12 built before + the 2 of row 1958
        self.assertEqual(sorted(n for n, w in feed.WRITER.items() if w == "human" and n in feed.ENGINE_WRITERS), [])          # a human-only type names no writer file
        self.assertEqual(sorted(set(feed.LIST) - set(feed.WRITER)), [])          # every type of the list says who writes it
        for etype in ("BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT"):
            self.assertEqual(feed.ENGINE_WRITERS.get(etype), "engine/bifrost/event_writers.py", etype)
            self.assertTrue(emits((ROOT / feed.ENGINE_WRITERS[etype]).read_text(), etype), etype)

    def test_branch_created_is_written_by_the_pickup_path(self):
        self.assertEqual(getattr(feed, "ENGINE_WRITERS", {}).get("BRANCH_CREATED"), "tools/pickup_path.py")

    def test_the_types_with_no_writer_are_human_only(self):
        for etype in ("READY_CHECK_FAILED", "MERGE_DONE_CHECK_FAILED"):
            self.assertEqual(feed.WRITER.get(etype), "human", etype)

    def test_a_human_only_type_has_no_file_that_builds_it(self):
        for etype, w in sorted(feed.WRITER.items()):
            if w != "human":
                continue
            for p in python_files():
                self.assertFalse(emits(p.read_text(), etype), "%s is built by %s" % (etype, p))


if __name__ == "__main__":
    unittest.main()
