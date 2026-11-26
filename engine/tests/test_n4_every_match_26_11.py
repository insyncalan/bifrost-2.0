"""26-11, N4 extended (Jarvis RULING, Bifrost HEAD, 26-11 08:10, WO-M22761), verbatim:
  "(a) YES: a name that is blank after trim counts as MISSING, so two whitespace-only names are never the same person; '()' stays as is (R11
  refuses it at the doors). (b) YES: the missing-never-equals rule applies at EVERY name match, not only samePerson: BUILDER_ASSIGNED (~:643),
  NEW_COMMIT vs fixer (~:759, ~:792), REVIEW_APPROVE (~:611). Best: route all four through the one samePerson helper so there is one rule in one
  place. Tests at each of the four: missing vs missing = not equal, blank vs blank = not equal, a no-reader read clears nothing."
The base rule: Jarvis 26-11 07:24 (WO-M22693): "a missing reader (null, undefined, '') never equals anyone ... A read with no reader counts for nobody."

The four sites (core.mjs on e123dee with Lang's cb-n4b patch; on e123dee itself each is 5 lines higher):
- :611 REVIEW_APPROVE `e.actor === s.author_actor` refuses "the author cannot approve their own ticket" (live AND in a replay)
- :643 BUILDER_ASSIGNED `who(s.read.actor) === who(e.builder)` clears the read
- :759 NEW_COMMIT on the same head, `who(s.read.actor) === who(e.fixed_by)` clears the read
- :792 NEW_COMMIT pure merge of main, `s.fixers.some((x) => who(x) === who(s.read.actor))` clears the carried read
The live doors refuse a blank builder / fixed_by / reviewer first (named(), "must be text"), so each site is driven in a replay (XE.decide
fold=True) on a stored row (the context of XT(6) set as an older or imported row may hold it), as test_lang_n4_ruling_26_11b does.
Missing: null, undefined (the key gone), '' and (a) any text blank after trim. Blank here: ' ', '\\t', '\\u00a0 ' (JS trim takes them all).
Each class has a control: two real names of one person (the case rule, core.mjs:48 who()) still match at that site.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

GONE = object()                                                    # the key is not there (undefined in JS)
MISSING = (None, "", GONE)
BLANK = (" ", "\t", "  ")
OWN_REVIEW = "the author cannot approve their own ticket"


def row(reader=GONE, fixers=None):
    """XT(6)'s stored state (read by reader-1, ready to merge), its read given `reader` and its fixers `fixers`."""
    t = XT(6)
    st = json.loads(json.dumps(t._st))
    c = st["context"]
    if reader is GONE:
        c["read"].pop("actor", None)
    else:
        c["read"]["actor"] = reader
    if fixers is not None:
        c["fixers"] = list(fixers)
    return st, t.ts


def replay(st, ts, by, ev):
    """One event replayed (fold=True) on the stored state -> (state, None) or (state before, the reason it stopped)."""
    try:
        return XE.decide(st, by, ev, ts + 60, fold=True), None
    except Rejected as r:
        return st, r.reason


def read_of(st):
    return (view(st) or {}).get("read")


def name(x):
    return "<gone>" if x is GONE else repr(x)


class BuilderAssigned(unittest.TestCase):
    """:643: a BUILDER_ASSIGNED drops a read by the new builder (INV:61). A read by nobody is by no builder: it stays (it stays NOBODY_READ)."""

    def assign(self, reader, builder):
        st, ts = row(reader)
        st2, why = replay(st, ts, "Head", {"kind": "BUILDER_ASSIGNED", "builder": builder, "points_hash": view(st)["body_hash"]})
        self.assertIsNone(why)
        return read_of(st2)

    def test_missing_vs_missing_is_not_equal(self):
        for reader in MISSING:
            with self.subTest(reader=name(reader)):
                self.assertTrue(self.assign(reader, ""), "a read by nobody was dropped as the read of the builder ''")

    def test_blank_vs_blank_is_not_equal(self):
        for reader in BLANK + ("",):
            for builder in BLANK + ("",):
                with self.subTest(reader=repr(reader), builder=repr(builder)):
                    self.assertTrue(self.assign(reader, builder))

    def test_a_no_reader_read_clears_nothing(self):
        for reader in MISSING + BLANK:
            for builder in ("", " ", "fde-3", "null", "undefined"):
                with self.subTest(reader=name(reader), builder=builder):
                    self.assertTrue(self.assign(reader, builder))

    def test_control_the_builder_s_own_read_is_still_dropped(self):
        self.assertFalse(self.assign("reader-1", " Reader-1"))
        self.assertFalse(self.assign("null", "NULL"))
        self.assertTrue(self.assign("reader-1", "fde-3"))


class NewCommitSameHeadFixer(unittest.TestCase):
    """:759: the same head told again with fixed_by drops a read by that fixer. A read by nobody is by no fixer: it stays."""

    def fix(self, reader, fixed_by):
        st, ts = row(reader)
        st2, why = replay(st, ts, "CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": fixed_by})
        self.assertIsNone(why)
        return read_of(st2)

    def test_missing_vs_missing_is_not_equal(self):
        for reader in MISSING:
            for fixed_by in ("",) + BLANK:                          # fixed_by '' is skipped by `if (e.fixed_by)`; a blank one is missing by (a)
                with self.subTest(reader=name(reader), fixed_by=repr(fixed_by)):
                    self.assertTrue(self.fix(reader, fixed_by))

    def test_blank_vs_blank_is_not_equal(self):
        for reader in BLANK:
            for fixed_by in BLANK:
                with self.subTest(reader=repr(reader), fixed_by=repr(fixed_by)):
                    self.assertTrue(self.fix(reader, fixed_by))

    def test_a_no_reader_read_clears_nothing(self):
        for reader in MISSING + BLANK:
            for fixed_by in (" ", "fde-3", "null", "undefined"):
                with self.subTest(reader=name(reader), fixed_by=fixed_by):
                    self.assertTrue(self.fix(reader, fixed_by))

    def test_control_the_fixer_s_own_read_is_still_dropped(self):
        self.assertFalse(self.fix("reader-1", "READER-1 "))
        self.assertFalse(self.fix("null", "null"))
        self.assertTrue(self.fix("reader-1", "fde-3"))


class NewCommitPureMergeFixer(unittest.TestCase):
    """:792: a pure merge of main carries the read to the new head, but not a read by one of the fixers. A read by nobody is by no fixer."""

    def carry(self, reader, fixers):
        st, ts = row(reader, fixers)
        st2, why = replay(st, ts, "CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertIsNone(why)
        r = read_of(st2)
        if r:
            self.assertEqual(r["head8"], H2[:8])
        return r

    def test_missing_vs_missing_is_not_equal(self):
        for reader in MISSING:
            for fixers in ([""], [None], [" "]):
                with self.subTest(reader=name(reader), fixers=fixers):
                    self.assertTrue(self.carry(reader, fixers), "a read by nobody was dropped as a fixer's own")

    def test_blank_vs_blank_is_not_equal(self):
        for reader in BLANK:
            for fixers in ([" "], ["\t"], ["  "], [""], [None]):
                with self.subTest(reader=repr(reader), fixers=fixers):
                    self.assertTrue(self.carry(reader, fixers))

    def test_a_no_reader_read_clears_nothing(self):
        for reader in MISSING + BLANK:
            for fixers in ([], ["fde-3"], ["null"], ["", None, " ", "fde-3"]):
                with self.subTest(reader=name(reader), fixers=fixers):
                    self.assertTrue(self.carry(reader, fixers))

    def test_control_a_fixer_s_carried_read_is_still_dropped(self):
        self.assertFalse(self.carry("reader-1", ["fde-3", " Reader-1"]))
        self.assertFalse(self.carry("null", ["NULL"]))
        self.assertTrue(self.carry("reader-1", ["fde-3"]))


class ReviewApprove(unittest.TestCase):
    """:611: the author cannot approve their own ticket. A reviewer who is missing is not the author who is missing (in a replay: live, named()
    refuses a nameless reviewer first). Whether a nameless review counts is not this ruling; only: it is never the author's own."""

    def review(self, author, actor):
        created = {"kind": "CREATED", "hash": "v1", "points": list(POINTS)}
        if author is not GONE:
            created["author_actor"] = author
        st, why = replay(None, 1_700_000_000, "Head", created)
        self.assertIsNone(why)
        _, why = replay(st, 1_700_000_100, "FDE", {"kind": "REVIEW_APPROVE", "hash": view(st)["body_hash"], "actor": actor, "lint_ok": True})
        return why

    def test_missing_vs_missing_is_not_equal(self):
        for author in MISSING:
            for actor in ("",) + BLANK:                             # actor null / gone: need() refuses "missing actor" first
                with self.subTest(author=name(author), actor=repr(actor)):
                    self.assertNotIn(OWN_REVIEW, self.review(author, actor) or "")

    def test_blank_vs_blank_is_not_equal(self):
        for author in BLANK + ("",):
            for actor in BLANK + ("",):
                with self.subTest(author=repr(author), actor=repr(actor)):
                    self.assertNotIn(OWN_REVIEW, self.review(author, actor) or "")

    def test_a_no_reviewer_review_is_nobody_s_own(self):
        for author in ("pm-1", "null", "undefined") + MISSING + BLANK:
            for actor in ("",) + BLANK:
                with self.subTest(author=name(author), actor=repr(actor)):
                    self.assertNotIn(OWN_REVIEW, self.review(author, actor) or "")

    def test_control_the_author_s_own_review_is_still_refused(self):
        self.assertIn(OWN_REVIEW, self.review("pm-1", "pm-1") or "")
        self.assertIn(OWN_REVIEW, self.review("null", "null") or "")
        self.assertIsNone(self.review("pm-1", "fde-2"))


class OneRuleInOnePlace(unittest.TestCase):
    """(a) through the helper itself: a name blank after trim is missing; '()' stays as is (a name to samePerson; R11 refuses it at the doors)."""

    def test_blank_after_trim_is_missing_in_samePerson(self):
        from test_n4_sameperson_26_11 import same
        blanks = ('" "', '"\\t"', '"\\u00a0 "', '"\\n "', '""', "null", "undefined")
        got = same([(a, b) for a in blanks for b in blanks] + [('" "', '"cap"'), ('"cap"', '" "')])
        self.assertEqual([p for p, v in got.items() if v], [])

    def test_brackets_stay_as_they_are(self):
        from test_n4_sameperson_26_11 import same
        got = same([('"()"', '"()"'), ('" cap "', '"Cap"'), ('"\\u200b"', '"\\u200b"')])
        self.assertEqual(list(got.values()), [True, True, True])


if __name__ == "__main__":
    unittest.main()
