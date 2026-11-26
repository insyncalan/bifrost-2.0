"""25-11 13:02, Jarvis (M21052), tests only, on Cap's read of 1692807 (N1, R1a, R5b, readapi 4): what the code does and no test of its own said. R1a and R5b: ALAN 12:47 (M20967, M20971), FINAL. A red or a skipped required check at 5 lands at 3, a red or skipped
Scan at 4, the read gone; a changed point map lands at 2, at 5 and at a held 4; the gate file's own REQUIRED_CHECK_RED told at 3 takes the checks, the gate's latch and the read; the words of the three refusals of a reader who built, wrote or fixed the change."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.xengine import XEngine  # noqa: E402
from test_doors_25_11 import files  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from test_red_under_read_25_11 import held  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
READ = {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}


class FileFact(unittest.TestCase):
    def test_told_at_3_it_takes_the_checks_the_latch_and_the_read(self):
        for kind in ("REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED"):
            t = XT(6)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900})                              # too big: at 3 with everything that was given
            self.assertEqual((t.stage, t.s["read"]["verdict"], t.s["pt_ok"], len(t.s["checks"])), (3, "APPROVE", {"head": H1}, len(REQ) + 1))
            t.do("CI", {"kind": kind})
            self.assertEqual((t.stage, t.s["checks"], t.s["pt_ok"], t.s["read"]), (3, {}, None, None), kind)
            t.green(H1, [*REQ, "Scan"])
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"), kind)
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), kind)


    def test_told_below_3_too_and_a_check_by_name_the_same(self):
        for ev, checks in (({"kind": "REQUIRED_CHECK_RED"}, 0), ({"kind": "REQUIRED_CHECK_SKIPPED"}, 0)):
            t = XT(6)
            t.do("FDE", {"kind": "POINT_MAP_CHANGED"})                                                 # at 2: the scan is owed, the checks and the latch are still there
            self.assertEqual((t.stage, t.s["pt_ok"], len(t.s["checks"])), (2, {"head": H1}, len(REQ) + 1))
            t.do("CI", dict(ev))
            self.assertEqual((t.stage, len(t.s["checks"]), t.s["pt_ok"]), (2, checks, None), ev)
        for kind in ("CHECK_RED", "CHECK_SKIPPED"):
            t = XT(6)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900})
            t.do("CI", {"kind": kind, "name": REQ[0], "head": H1, "cause": "x"})
            self.assertEqual((t.stage, t.s["pt_ok"], t.s["read"]), (3, None, None), kind)


class Skipped(unittest.TestCase):
    def test_it_is_stored_as_skipped_and_says_so(self):
        here = {"head": H1, "result": "skipped"}
        for step in (3, 4, 5, 6):
            for name in ("Scan", "macOS"):
                t = XT(step)
                t.do("CI", {"kind": "CHECK_SKIPPED", "name": name, "head": H1})
                self.assertEqual(t.s["checks"][name], here, (step, name))
            t = XT(step)                                                                               # a required one: the void takes the checks of stage 3, its line says it was skipped
            t.do("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H1})
            self.assertEqual((t.stage, t.s["checks"], t.s["blocked_by"], t.s["last_void"]["event"]), (3, {}, f"required check skipped: {REQ[0]}", "REQUIRED_CHECK_SKIPPED"), step)
        t = XT(2)                                                                                      # below 3 it is on record, and says so when the row gets there
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 9})
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H1})
        self.assertEqual(t.s["checks"], {REQ[0]: here})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual((t.stage, t.s["blocked_by"]), (3, f"{REQ[0]} is skipped"))

    def test_told_before_its_head_too(self):
        t = XT(4)
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": "Scan", "head": H2})
        self.assertEqual(t.s["early_checks"]["Scan"][H2]["result"], "skipped")
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual(t.s["checks"]["Scan"], {"head": H2, "result": "skipped"})


class Lands(unittest.TestCase):
    """R1a."""

    def at5(self, ev, to):
        for make in (XT, L):
            for step in (5, 6):
                t = make(step)
                t.do("CI", dict(ev))
                self.assertEqual((t.s["stage"], t.s["read"], t.s["merge_state"]), (to, None, None), (ev, step))
                self.assertEqual(t.s["flags"].get("back_to_4_from_5"), None)                            # (R3: no return)
                for n in (*REQ, "Scan"):
                    t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1})
                t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertEqual((t.s["stage"], t.s["blocked_by"].split(":")[0]), (4, "no read yet" if to == 3 else t.s["blocked_by"].split(":")[0]), ev)
                self.assertIsNotNone(t.refused("Head", dict(MERGE)) if make is XT else t.do("Head", dict(MERGE)), ev)
                if make is L:
                    self.assertTrue(t.rebuilt_equal())

    def test_a_red_or_skipped_scan_at_5_lands_at_4(self):
        for kind in ("CHECK_RED", "CHECK_SKIPPED"):
            for head in (H1, H1[:8]):
                self.at5({"kind": kind, "name": "Scan", "head": head, "cause": "x"}, 4)

    def test_each_required_check_at_5_lands_at_3(self):
        for kind in ("CHECK_RED", "CHECK_SKIPPED"):
            for name in REQ:
                self.at5({"kind": kind, "name": name, "head": H1, "cause": "x"}, 3)
        for kind in ("REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED"):
            self.at5({"kind": kind}, 3)


class Map(unittest.TestCase):
    """R5b."""

    def two(self, t, why):
        for ev in ({"kind": "MAP_DRAFTED", "points": {p: "another test" for p in POINTS}}, {"kind": "POINT_MAP_CHANGED"}):
            u = t()
            s = u.s
            self.assertIsNotNone(s["map"], why)
            u.do("FDE", dict(ev))
            self.assertEqual((u.s["stage"], u.s["ci_scan"], u.s["read"], u.s["merge_state"], u.s["last_void"]["to_stage"]), (2, None, None, None, 2), (why, ev["kind"]))
            self.assertEqual(u.s["flags"].get("back_to_4_from_5"), s["flags"].get("back_to_4_from_5"), why)
            for n in (*REQ, "Scan"):
                u.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": s["pr"]["head"]})
            self.assertEqual(u.s["stage"], 2, why)                                                    # the scan is owed, whatever else is green

    def test_at_5(self):
        for step in (5, 6):
            self.two(lambda: XT(step), step)

    def test_at_a_held_4(self):
        for how in ("returns", "changes"):
            self.two(lambda: held(how), how)
        self.assertEqual(held("returns").stage, 4)

        def waiting(step=6):                                                                            # at 4 for the scan and the checks of a new head
            t = XT(step)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
            self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H2))
            return t
        self.two(waiting, "new head")
        self.two(lambda: waiting(4), "new head from 4")

    def test_the_same_map_again_moves_nothing(self):
        for t in (XT(6), held("returns")):
            at = t.stage
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in reversed(POINTS)}})
            self.assertEqual((t.stage, bool(t.s["read"])), (at, True))


class Words(unittest.TestCase):
    """The three refusals of read(). The file's READER_IS_AUTHOR says its own words first; without that line read() is the door."""

    def said(self, t, actor):
        got = {t.refused("FDE", dict(READ, kind=k, actor=actor)) for k in ("READ_APPROVE", "READ_CHANGES")}
        self.assertEqual(len(got), 1, got)
        return got.pop()

    def test_the_words(self):
        d = files(READ=lambda b: b.update(entry_refusals=[x for x in b["entry_refusals"] if x["event"] != "READER_IS_AUTHOR"]))
        self.addCleanup(shutil.rmtree, d, True)
        e = XEngine(d)
        self.addCleanup(e.close)
        for step in (4, 5):
            for actor in ("fde-9", " FDE-9 "):
                self.assertEqual(self.said(XT(step, engine=e), actor), "the builder cannot read their own work")
            for actor in ("pm-1", "PM-1", "pm-1 <pm@x>"):
                self.assertEqual(self.said(XT(step, engine=e), actor), "the author cannot read their own ticket")
            for t in (XT(step, engine=e), XT(step)):
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "reader-7", "size": 9})
                for actor in ("reader-7", "Reader-7 ", "reader-7 <x@y>"):
                    self.assertEqual(self.said(t, actor), "a reader cannot approve a change they made (a different reader reads the fix)")
            self.assertEqual(self.said(XT(step), "pm-1 <pm@x>"), "the author cannot read their own ticket")
            t = XT(step, engine=e)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": t.s["body_hash"]})
            self.assertEqual(self.said(t, "fde-9"), "a builder of this change cannot read it, also after another builder took over")

    def test_the_file_speaks_first(self):
        t = XT(4)
        said = t.refused("FDE", dict(READ, actor="fde-9"))
        self.assertTrue(said.endswith("[entry refusal READ/READER_IS_AUTHOR]"), said)


if __name__ == "__main__":
    unittest.main()
