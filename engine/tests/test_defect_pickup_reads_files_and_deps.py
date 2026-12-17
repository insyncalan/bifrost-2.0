"""Row 2370 (Bifrost Defect): the Ready check also runs the two pickup readers (entry_facts.files_status and depends_status), the pickup NOT CHECKED note names the fix, and (row 2370; re-aimed by row 2373) a merged PR moves a row to 5 only from stage 4.
Nothing is loosened: both readers stay fail-closed. No live KV, no GitHub, no tower files."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import entry_facts as ef, ready  # noqa: E402
import pickup_inputs as pi  # noqa: E402
from test_defect_2198 import APPROVE, guarded, krow_ck, rec, run_tool  # noqa: E402

FIVE = """## Five items
Size: S
Split: one piece
Risk: none
Test cases:
1. one | test: tests/test_a.py::A::test_one
2. two | test: tests/test_a.py::A::test_two
3. three | test: tests/test_a.py::A::test_three
4. four | test: tests/test_a.py::A::test_four
5. five | test: tests/test_a.py::A::test_five
"""
READABLE = "Files: `tools/ready_fix_tick.py`, `engine/tests/test_x.py`\nDepends on 2369\n\n" + FIVE
FILES_BAD = "Files: tools/exit_tick_run.py`, 2 install docs, tests (PR 1371):\n\n" + FIVE
DEPS_BAD = "Depends on the weather in 2026\n\n" + FIVE
FILES_FIX = "write the Files line as paths only"
DEPS_FIX = "start the dependency line with the words and the number"


class ReadyCheck(unittest.TestCase):
    def test_a_files_line_pickup_cannot_read_is_not_ready(self):
        self.assertTrue(ef.files_status(FILES_BAD)[1])      # the pickup reader refuses it (pin: nothing loosened)
        ok, _n, codes = ready.ready_lint(FILES_BAD)
        self.assertFalse(ok)
        self.assertEqual(codes, ["FILES_UNREADABLE"])
        found = ready.entry_reads(FILES_BAD)
        self.assertEqual([c for c, _t in found], ["FILES_UNREADABLE"])      # 1 refusal
        self.assertIn(FILES_FIX, found[0][1])      # 1 fix text, and the reader's own words
        self.assertIn("no path can be read", found[0][1])

    def test_a_depends_line_pickup_cannot_read_is_not_ready(self):
        self.assertTrue(ef.depends_status(DEPS_BAD)[1])
        ok, _n, codes = ready.ready_lint(DEPS_BAD)
        self.assertFalse(ok)
        self.assertEqual(codes, ["DEPENDS_UNREADABLE"])
        found = ready.entry_reads(DEPS_BAD)
        self.assertEqual([c for c, _t in found], ["DEPENDS_UNREADABLE"])
        self.assertIn(DEPS_FIX, found[0][1])
        self.assertIn("names no ticket number", found[0][1])

    def test_a_readable_body_passes(self):
        self.assertEqual(ef.files_status(READABLE)[1], None)
        self.assertEqual(ef.depends_status(READABLE)[1], None)
        self.assertEqual(ready.ready_lint(READABLE), (True, 5, []))
        self.assertEqual(ready.ready_lint(FIVE), (True, 5, []))      # no Files and no Depends line at all: nothing to read, still ready


class PickupNote(unittest.TestCase):
    def test_the_pickup_note_names_the_fix_and_the_row_stays_skipped(self):
        files, deps, notes = {}, {}, []
        pi.body_facts("7", FILES_BAD + DEPS_BAD, deps, files, notes, {})
        self.assertEqual((files, deps), ({}, {}))      # still no entry: the row is skipped, never picked with an empty list
        self.assertEqual(len(notes), 2)
        self.assertTrue(notes[0].startswith("NOT CHECKED: ticket 7: files: ") and notes[0].endswith(FILES_FIX))
        self.assertTrue(notes[1].startswith("NOT CHECKED: ticket 7: depends: ") and notes[1].endswith(DEPS_FIX))
        files, deps, notes = {}, {}, []
        pi.body_facts("7", READABLE, deps, files, notes, {})
        self.assertEqual((notes, sorted(files), sorted(deps)), ([], ["7"], ["7"]))      # a readable body: no note


class StageOneMerged(unittest.TestCase):
    def test_a_stage_1_row_with_its_pr_merged_on_its_head_goes_to_merged(self):
        """name kept (a rename reads as a deleted test). Row 2373 re-aims it: a merged PR moves a row to 5 only from stage 4, so the stage 1 row is refused with one NOT CHECKED line (old: moved 1 -> 5, rc 0)"""
        k = guarded({"1": krow_ck(stage=1)})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.row("1")["stage"], k.bucket.updates), (2, 1, []), out)      # 0 moves
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 1: PR 7 is MERGED but the row is at stage 1")]), 1, out)
        k = guarded({"1": krow_ck(stage=4)})      # the same row at stage 4 still moves, and every other check of the guard stays
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.row("1")["stage"], k.bucket.updates), (0, 5, ["1"]), out)
        cases = {"open": ({}, 2), "closed": ({}, 2), "merged on another head": ({"7": rec(head_sha="d" * 40)}, 0)}      # 3 refusals at stage 4: an open or closed PR is not in the merged feed (NOT CHECKED, rc 2); another head is a listed refusal (rc 0)
        for name, (prs, want) in cases.items():
            k = guarded({"1": krow_ck(stage=4)})
            rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.row("1")["stage"], k.bucket.updates), (want, 4, []), (name, out))
            self.assertTrue(any(x.startswith(("NOT CHECKED: ticket 1", "ticket 1: refused")) for x in out), (name, out))
        k = guarded({"1": krow_ck(stage=4)})
        rc, out = run_tool(k, {"7": rec()}, "--apply")      # no counted READ APPROVE, no move
        self.assertEqual((rc, k.bucket.row("1")["stage"], k.bucket.updates), (2, 4, []), out)


if __name__ == "__main__":
    unittest.main()
