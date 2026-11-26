"""25-11 07:24, the Head (M20061). FINAL: a MERGE_STATE that names ANOTHER PR moves nothing on this row (N51, N55). PROVISIONAL (INV:95 is about merged parts): a y that changed asks for the parts to be named again only when a PR was open, or a part [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 5 (N8) = the 07:24 'parts named again' rule (alan-answers-14-31-25-11.md:6); Lang stale-labels-6a3ee89]
merged, since they were last named. READING: 'since the last one' = the PR that is open, or a part that is merged, at the change; a PART_COUNT_CHANGED is the same."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
SAYS = "part count changed: titles and row disagree"


def parts(t, x, y):
    return t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T-n" if y > 1 else None})


def road(t, pr=2100, head=H1):
    t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


class OtherPr(unittest.TestCase):
    def test_a_clean_state_of_another_pr_gives_nothing(self):
        for pr in (999, "999"):
            for head in ({}, {"head": H1}, {"head": H1[:8]}):
                t = XT(5)
                t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
                self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr, **head}))
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), (pr, head))
                self.assertIsNone(t.s["merge_state"])
                t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": t.s["pr"]["number"], **head})
                self.assertIsNone(t.refused("Head", dict(MERGE)), (pr, head))

    def test_a_dirty_one_moves_nothing(self):
        for head in ({}, {"head": H1}):
            t = XT(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": 999, **head})
            self.assertEqual((t.stage, t.s["merge_state"]), (5, "clean"))
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": str(t.s["pr"]["number"]), **head})
            self.assertNotEqual(t.s["merge_state"], "clean")

    def test_told_early_of_another_pr_it_is_not_there_when_the_head_comes(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": 999, "head": H2})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_with_no_open_pr_it_is_a_fact_about_the_other(self):
        t = XT(2)
        self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": 999}) if t.s["pr"] else None)
        self.assertIsNotNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"}))


class Asked(unittest.TestCase):
    def test_before_any_pr_a_changed_y_asks_for_nothing(self):
        for how in ("set", "event"):
            for at in (0, 1, 2):
                t = XT(at) if at else XT()
                if how == "set":
                    self.assertIsNone(parts(t, 1, 3))
                    self.assertIsNone(parts(t, 1, 2))
                else:
                    t.do("CI", {"kind": "PART_COUNT_CHANGED"})
                if at < 2:
                    t.reach(2) if at == 0 else t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})
                road(t)
                self.assertIsNone(t.refused("Head", dict(MERGE)), (how, at))

    def test_a_pr_closed_again_before_the_change_is_not_open(self):
        t = XT(4, parts=(1, 2))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(parts(t, 1, 3))
        road(t, 2300, H2)
        self.assertIsNotNone(t.refused("Head", dict(MERGE, head=H2)))                                 # a PR was open since they were named
        self.assertIsNone(parts(t, 1, 3))
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_with_a_pr_open_or_a_part_merged_it_does(self):
        t = XT(6, parts=(1, 2))
        parts(t, 1, 3)
        self.assertIn(SAYS, t.refused("Head", dict(MERGE)) or "")
        t = XT(7, parts=(1, 2))                                                                         # between the parts
        parts(t, 1, 3)
        road(t, 2200, H2)
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        parts(t, 2, 3)
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))


if __name__ == "__main__":
    unittest.main()
