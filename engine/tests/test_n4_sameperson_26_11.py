"""26-11, N4 (Jarvis HEAD ruling 26-11 07:24, relayed by Wanda WO-M22693): "a BUG, fix it: a missing reader (null, undefined, '') never equals anyone, and the string 'null'
is a name like any other, never a sentinel; samePerson(x, y) is false when either side is missing. Tests: samePerson('null', null) false, samePerson(null, null) false,
samePerson('', '') false, samePerson('cap','Cap') per the existing case rule. A read with no reader counts for nobody (RULES 18 one reader per head)."
Before the fix (b6682c5, core.mjs:57-62): plain(null) is String(null) = "null", so samePerson("null", null) was true by its second clause, and names(x, y) of two blanks was
true by who(x) === who(y) (core.mjs:54), so samePerson(null, null) and samePerson("", "") were true (Lang 26-11 gap 92 question, gap 100).
What is missing here: null, undefined and "" only (the ruling's three). A name of no letter or digit ("@@", "  ") is N4's NOBODY_READ and R11's door, not this test.
The helper is probed through core.mjs's export (samePerson exported for this test); the doors are probed through the worker (XT)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_repairs_r_25_11 import merge  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

XDIR = Path(__file__).resolve().parent.parent / "xstate"
OWN = "the read is by one who built, fixed or wrote this change"
NOBODY = "the read is by nobody"
MISSING = ("null", "undefined", '""')                                         # as JS source
NAMED_LIKE_MISSING = ('"null"', '"undefined"', '"NULL"', '"(null)"', '"null\\u200b"')


def same(pairs):
    """samePerson(a, b) for each pair of JS source texts, by the module itself."""
    js = ("import { samePerson } from './core.mjs'; const P = [" + ",".join(f"[{a},{b}]" for a, b in pairs) + "];"
          " console.log(JSON.stringify(P.map(([a, b]) => samePerson(a, b))));")
    r = subprocess.run(["node", "--input-type=module", "-e", js], cwd=XDIR, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError([x for x in r.stderr.splitlines() if "Error" in x][:1] or r.returncode)
    return dict(zip(pairs, json.loads(r.stdout)))


class TheHeadsFourCases(unittest.TestCase):
    def test_the_four(self):
        got = same([('"null"', "null"), ("null", "null"), ('""', '""'), ('"cap"', '"Cap"')])
        self.assertEqual(got, {('"null"', "null"): False, ("null", "null"): False, ('""', '""'): False, ('"cap"', '"Cap"'): True})


class AMissingSideNeverEqualsAnyone(unittest.TestCase):
    def test_either_side_missing_is_false(self):
        pairs = [(a, b) for a in MISSING for b in MISSING] + [(a, b) for m in MISSING for n in NAMED_LIKE_MISSING + ('"cap"', '"reader-1"') for a, b in ((m, n), (n, m))]
        got = same(pairs)
        self.assertEqual([p for p, v in got.items() if v], [])

    def test_the_word_null_is_a_name_like_any_other(self):
        got = same([('"null"', '"null"'), ('"NULL"', '"null"'), ('"null"', '" Null "'), ('"(null)"', '"null"'), ('"null\\u200b"', '"null"'), ('"\\uff4e\\uff55\\uff4c\\uff4c"', '"null"'),
                    ('"undefined"', '"undefined"'), ('"null"', '"nullx"'), ('"null"', '"undefined"'), ('"null"', '"nil"')])
        self.assertEqual(list(got.values()), [True, True, True, True, True, True, True, False, False, False])

    def test_the_case_rule_stands(self):
        got = same([('"cap"', '"Cap"'), ('"CAP"', '"cap"'), ('"cap"', '"cap "'), ('"cap"', '"capo"')])
        self.assertEqual(list(got.values()), [True, True, True, False])


def stored(t, reader=KeyError, builder="fde-9", fixers=(), author="pm-1"):
    """The row as stored by older code or a log: its read with no reader (the key gone, null or ""), and who built, fixed and wrote it."""
    c = t._st["context"]
    if reader is KeyError:
        c["read"].pop("actor", None)
    else:
        c["read"]["actor"] = reader
    c["builder"]["actor"] = builder
    c["fixers"] = list(fixers)
    c["author_actor"] = author
    return t


class AReadWithNoReaderCountsForNobody(unittest.TestCase):
    """RULES 18 (one reader per head): a read with no reader is by nobody (N4 NOBODY_READ stands); it is never 'own' of a builder, fixer or author, also one named 'null'."""

    def test_never_own_at_merged_nor_in_the_row(self):
        for reader in (KeyError, None, ""):
            for builder, fixers, author in (("null", (), "pm-1"), ("fde-9", ("null",), "pm-1"), ("fde-9", (), "null"), ("undefined", ("undefined",), "undefined"), ("fde-9", ("",), ""), ("fde-9", (), None)):
                with self.subTest(reader=reader, builder=builder, fixers=fixers, author=author):
                    t = stored(XT(6), reader, builder, fixers, author)
                    why = merge(t, H1) or ""
                    self.assertIn(NOBODY, why)
                    self.assertNotIn(OWN, why)
                    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                    self.assertIn(NOBODY, t.s["blocked_by"] or "")
                    self.assertNotIn(OWN, t.s["blocked_by"] or "")

    def test_a_wait_set_on_a_row_whose_builder_has_no_name_is_nobody_s_own(self):
        for builder in (None, ""):
            for set_by in ("null", "undefined", "reader-1"):
                with self.subTest(builder=builder, set_by=set_by):
                    t = XT(2)
                    t._st["context"]["builder"]["actor"] = builder
                    self.assertIsNone(t.refused("FDE", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1700000000, "set_by": set_by}))
                    self.assertEqual(t.s["waiting_on"]["set_by"], set_by)


class APersonNamedNull(unittest.TestCase):
    """'null' is a name: the one so named is matched by 'null' (in the R11 forms and the case rule), never by a missing name, and nobody else is matched by it."""

    def test_the_author_named_null_does_not_read_their_own_ticket(self):
        for actor in ("null", "NULL", "(null)", "null​"):
            t = XT.__new__(XT)
            t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
            t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "null"})
            t.reach(4)
            why = t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)}) or ""
            self.assertIn("READER_IS_AUTHOR" if actor.lower() == "null" else "cannot read their own ticket", why, actor)      # (the same text: READ.json's entry refusal, machine.mjs:15, asks first)
        for actor in ("nullx", "undefined", "reader-1"):
            t = XT.__new__(XT)
            t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
            t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "null"})
            t.reach(4)
            self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)}), actor)

    def test_a_read_by_null_is_own_only_of_one_named_null(self):
        for builder, own in (("null", True), ("NULL", True), ("undefined", False), ("fde-9", False)):
            with self.subTest(builder=builder):
                t = stored(XT(6), "null", builder)
                why = merge(t, H1) or ""
                self.assertEqual(OWN in why, own, why)
                self.assertNotIn(NOBODY, why)

    def test_a_reader_named_null_on_a_row_with_no_author_merges(self):
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
        t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS)})
        t.reach(4)
        self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "null", "points": list(POINTS)}))
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(merge(t, H1))
        self.assertEqual(t.stage, 6)


if __name__ == "__main__":
    unittest.main()
