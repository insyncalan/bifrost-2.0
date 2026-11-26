"""25-11 05:59, the Head (M19838 no. 3, PROVISIONAL, IMP is the Human's; TAG.json: the tag check is of the points in the tag tree): when a second import takes an imported merge back, or names another PR, the tag and its check go with the
merge they were of; a copy that still has the same merge keeps them. LIMIT: what is 'the same merge' is the PR number the copy gives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, REQ, XE  # noqa: E402

BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}


class R:
    def __init__(self, **copy):
        self.con, self.n = db.migrate(db.connect()), 0
        self.imp(first=True, **copy)

    def imp(self, first=False, **copy):
        self.n += 1
        importer.import_rows(self.con, [dict(BASE, title=f"t{self.n}", **copy)], "f.json", 1_700_000_000 + 60 * self.n, XE, append=not first)

    def do(self, by, ev):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{self.n}", "ts": 1_700_000_000 + 60 * self.n}, XE)
        assert r["status"] == "accepted", r
        return self

    def checked(self):
        return self.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"}).do("Head", {"kind": "TAG_CHECK", "passed": True})

    @property
    def s(self):
        return view(ledger.load_state(self.con, "9"))

    def native_merge(self):
        for by, ev in (("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"}),
                       ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"}), ("CI", {"kind": "PR_OPENED", "pr": 77, "head": H1, "size": 9}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}),
                       ("CI", {"kind": "CI_SCAN_GREEN", "head": H1}), *(("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1}) for n in (*REQ, "Scan")), ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}),
                       # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
                       ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})):
            self.do(by, ev)
        return self

    def rebuilt(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


class Tag(unittest.TestCase):
    def test_the_check_of_the_merge_before_does_not_release_the_merge_after(self):
        r = R(stage=8, pr=5, tagged=True).do("Head", {"kind": "TAG_CHECK", "passed": True})
        r.imp(stage=3)
        r.native_merge()
        self.assertEqual((r.s["stage"], r.s["tag"]), (6, None))
        self.assertTrue(r.rebuilt())

    def test_nor_another_pr_the_copy_names(self):
        r = R(stage=7, pr=5).checked()
        self.assertEqual(r.s["stage"], 7)
        r.imp(stage=7, pr=6)
        self.assertEqual((r.s["stage"], r.s["tag"]), (6, None))
        r = R(stage=7, pr=5).checked()
        r.imp(stage=3)
        r.imp(stage=7, pr=44)
        self.assertEqual((r.s["stage"], r.s["tag"]), (6, None))
        self.assertTrue(r.rebuilt())

    def test_a_copy_with_the_same_merge_keeps_them(self):
        r = R(stage=7, pr=5).checked()
        r.imp(stage=7, pr=5)
        self.assertEqual((r.s["stage"], r.s["tag"]["verified"]), (7, True))
        r.imp(stage=8, pr=5, tagged=True)
        self.assertEqual((r.s["stage"], r.s["tag"]["verified"]), (7, True))
        r.imp(stage=3)
        r.imp(stage=7, pr=5)
        self.assertEqual((r.s["stage"], r.s["tag"]["verified"]), (7, True))
        self.assertTrue(r.rebuilt())

    def test_a_tag_seen_after_the_copy_is_of_the_merge_that_stands(self):
        r = R(stage=7, pr=5).checked()
        r.imp(stage=7, pr=6)
        r.checked()
        self.assertEqual(r.s["stage"], 7)

    def test_while_no_merge_stands_the_old_tag_moves_nothing(self):
        r = R(stage=7, pr=5).checked()
        r.imp(stage=2)
        self.assertEqual(r.s["stage"], 2)
        r.do("CI", {"kind": "WRONG_TAG"}) if r.s["merged"] else None
        self.assertEqual(r.s["stage"], 2)


if __name__ == "__main__":
    unittest.main()
