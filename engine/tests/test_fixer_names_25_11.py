"""25-11 06:40, Lang's list 10 F12 (may go): the fixer told in another form ("@reader-1", "reader-1, x", "reader-1 <mail>") is still the fixer (READ.json READER_FIX_PUSHED, INV case B): no name in `fixed_by` reads the fix, on the same head or a real
push; the same for the builder and the author told with an @. The push is always recorded: it is a fact. A list or an object is refused at the door (fuzz2). Door checks, MERGED's too."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

FORMS = ("reader-1", "@reader-1", "reader-1, x", "x; Reader-1", "x and reader-1", "reader-1 <a@b.c>", "(reader-1)", "x reader-1 y", "x/reader-1", " READER-1 ")


def read(t, who, head):
    return t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": who, "points": list(POINTS)})


class Fixers(unittest.TestCase):
    def up(self, t, head):
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head, REQ)

    def test_on_a_real_push_and_on_the_same_head(self):
        for form in FORMS:
            for head in (H2, H1):
                t = XT(4)
                self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9, "fixed_by": form}), form)
                if head == H2:
                    self.up(t, H2)
                self.assertIsNotNone(read(t, "reader-1", head), (form, head))
                self.assertIsNotNone(read(t, "@reader-1", head), (form, head))
                self.assertIsNone(read(t, "reader-11", head), (form, head))

    def test_a_read_already_given_carries_no_merge(self):                                              # (asked at MERGED since the reader of 06:52: an old log folds)
        for form in FORMS:
            for ev in ({"head": H1}, {"head": H2, "pure_merge_of_main": True}):
                t = XT(6)
                t.do("CI", {"kind": "NEW_COMMIT", "size": 9, "fixed_by": form, **ev})
                plain = form.strip().lower() == "reader-1"
                if plain:
                    self.assertIsNone(t.s["read"], (form, ev))                                         # the read falls
                else:
                    self.assertEqual((t.stage, t.s["read"]["verdict"]), (5, "APPROVE"), (form, ev))     # it stands, and the row says that it carries no merge
                    self.assertIn("a different reader", t.s["blocked_by"])
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                r = t.refused("Head", {"kind": "MERGED", "head": ev["head"], "merge_sha": "m" * 40})
                self.assertIn("merge needs stage 5" if plain else "a different reader", r or "", (form, ev))
        for form in ("zz", "@zz", "reader-11"):                                                        # a fixer who is not its reader bars nothing
            t = XT(6)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": form})
            self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), form)

    def test_the_builder_and_the_author_with_an_at(self):
        t = XT(4)
        for who in ("@fde-9", "fde-9", "@pm-1", "@PM-1 "):
            self.assertIsNotNone(read(t, who, H1), who)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})
        self.assertIsNotNone(read(t, "@fde-9", H1))
        self.assertIsNotNone(read(t, "@fde-7", H1))
        self.assertIsNone(read(t, "fde-8", H1))

    def test_other_names_read(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": "Anna B, c-3"})
        for who in ("b-3", "c", "Ann", "r9"):
            u = XT(4)
            u.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": "Anna B, c-3"})
            self.assertIsNone(read(u, who, H1), who)
        self.assertIsNotNone(read(t, "c-3", H1))
        self.assertIsNotNone(read(t, "anna b", H1))

    def test_an_old_log_folds(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "@reader-1"})
        self.up(t, H2)
        ev = {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)}
        self.assertEqual(t.E.decide(t._st, "FDE", ev, t.ts + 1, fold=True)["context"]["read"]["actor"], "reader-1")


if __name__ == "__main__":
    unittest.main()
