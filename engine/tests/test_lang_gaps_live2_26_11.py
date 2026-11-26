"""Lang, 26-11, on 6b2bbf9: tests only, killing gap mutants 92, 100 and 13 (Lang-gapslow-b / gapslow-a on d3b871ea, re-placed on 6b2bbf9).
92  core.mjs:53   names(): `who(actor).replace` -> `String(actor).replace` (a reader with no name taken as the words "null" / "undefined").
100 core.mjs:158  ownRead(): `x && samePerson(...)` -> `samePerson(...)` (a builder or author that is not there taken as a person).
13  core.mjs:1196 check(): `e.head.length === WHOLE` -> `e.head.length >= WHOLE` (a head longer than 40 letters taken as a whole head;
    the d3b871ea line `e.head.length !== WHOLE` -> `<` was rewritten into `proof` by N2).
Each test passes on 6b2bbf9 and fails with its mutant. No existing test is edited."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_repairs_r_25_11 import merge  # noqa: E402
from xhelpers import H1, REQ, XE, XT  # noqa: E402

OWN = "the read is by one who built, fixed or wrote this change"
NOBODY = "the read is by nobody"


class NoAuthor(XT):
    """XT with a CREATED that names no author (author_actor is stored as null, core.mjs:570)."""

    def __init__(self, stage):
        self.E = XE
        self._st, self.ts, self.log = None, 1_700_000_000, []
        self.do("Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1", "AP2"]})
        self.reach(stage)


class NobodyIsNoReader(unittest.TestCase):
    """Mutant 100 (core.mjs:158). Ruling: N5, ALAN 25-11 14:31 item 4 (CHECKLIST:842): ownRead compares by samePerson the read's reader with
    those who built, fixed or wrote the change; OWN_READ's words (core.mjs:152) name only those. A row with no author (author_actor null) has
    nobody who wrote it, so a reader named 'null' (a name with letters: R11, CHECKLIST:759, takes it at the READ_APPROVE door) did not write it.
    Under the mutant samePerson(null, 'null') is asked: plain(null) is 'null' (core.mjs:57, 61), the same name, and MERGED refuses OWN_READ.
    QUESTION FOR THE HEAD: no ruling says in words that a missing author is nobody; this pins the code of 6b2bbf9 (`x && ...`)."""

    def test_a_reader_named_null_on_a_row_with_no_author_merges(self):
        for name in ("null", "NULL"):
            with self.subTest(name=name):
                t = NoAuthor(4)
                self.assertIsNone(t.s["author_actor"])
                t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": name, "points": ["AP1", "AP2"]})
                t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
                t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertNotIn(OWN, t.s["blocked_by"] or "")
                self.assertIsNone(merge(t, H1))
                self.assertEqual(t.stage, 6)

    def test_the_builder_named_null_still_may_not_read(self):
        """Control (green on head and mutant): the builder's own name is refused at the door as before (READ.json READER_IS_AUTHOR, machine.mjs:15)."""
        t = NoAuthor(2)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "null", "points_hash": t.s["body_hash"]})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in ("AP1", "AP2")}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1)
        self.assertIn("the reader is the author or the builder", t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "null", "points": ["AP1", "AP2"]}) or "")


class AReadByNobodyIsNotByTheWordNull(unittest.TestCase):
    """Mutant 92 (core.mjs:53). Rulings: N4 (the Head 25-11 13:48, M21119, PROVISIONAL; CHECKLIST:776): a read with no reader name is a read by
    nobody, the row says so; R11 (ALAN 25-11 12:47, FINAL; CHECKLIST:759; core.mjs:56): a name is the same without zero-width characters, so
    'null<ZWSP>x' is the name 'nullx', not 'null'. A read stored with no actor (a read stored by older code, as test_n5_merged_26_11 stores one)
    on a row whose fixer is 'null<ZWSP>x' shows NOBODY_READ and not OWN_READ. The mutant reads the missing actor as the word 'null' (or
    'undefined') in names() and finds it among the words 'null x'. Only a stored state reaches it: every door needs `actor` (core.mjs:1260, 590).
    QUESTION FOR THE HEAD (PROVISIONAL N4 is under it, flag ALAN): on 6b2bbf9 itself samePerson('null', null) is TRUE through its second clause
    (plain(null) === 'null', core.mjs:57, 60-61), so a stored read with no reader counts as by a fixer or builder literally named 'null'.
    This test does not pin that; it pins only that a zero-width form of 'nullx' is not taken as nobody."""

    def stored(self, gone):
        t = XT(6)
        if gone:
            del t._st["context"]["read"]["actor"]
        else:
            t._st["context"]["read"]["actor"] = None
        t._st["context"]["fixers"] = [("undefined" if gone else "null") + "​x"]
        t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})                 # the row is derived again
        return t

    def test_a_read_with_no_reader_is_by_nobody_not_by_a_fixer(self):
        for gone in (False, True):
            with self.subTest(actor="missing" if gone else "null"):
                t = self.stored(gone)
                self.assertIn(NOBODY, t.s["blocked_by"] or "")
                self.assertNotIn(OWN, t.s["blocked_by"] or "")
                self.assertIn(NOBODY, merge(t, H1) or "")


class ALongerHeadIsNoWholeHead(unittest.TestCase):
    """Mutant 13, re-placed (core.mjs:1196). Rulings: the reader of 06:52 (CHECKLIST:435): only the whole head's own green takes back what was
    told of it by its first letters; N2 (CHECKLIST:847): check() takes back what was told of a whole head; WHOLE = 40, the letters of a whole
    head (core.mjs:1186). A head of 41 letters is no whole head: a red told for it early is kept when a green for it comes (core.mjs:1197-1198),
    and it takes back nothing told by its first letters. The mutant (`>=`) takes it as whole.
    QUESTION FOR THE HEAD: no ruling speaks of heads longer than 40 letters (CHECKLIST:437 argued such a mutant equivalent); the door takes
    any text as a head (machine.mjs TEXTS)."""

    LONG = "d" * 41

    def early(self, t):
        return (t.s.get("early_checks") or {}).get(REQ[0]) or {}

    def test_a_green_of_a_longer_head_takes_no_red_back(self):
        t = XT(4)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": self.LONG})
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": self.LONG})
        self.assertEqual(self.early(t)[self.LONG]["result"], "red")

    def test_a_longer_head_takes_back_nothing_told_by_its_first_letters(self):
        t = XT(4)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": "d" * 8})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": self.LONG})
        self.assertEqual(sorted(self.early(t)), ["d" * 8, self.LONG])


if __name__ == "__main__":
    unittest.main()
