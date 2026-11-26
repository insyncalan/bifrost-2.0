"""26-11, N4 v3 (Jarvis RULINGS N4 v3 08:48, relayed by Wanda 26-11 08:50, WO-M22813), verbatim:
  "keep each place's own name rule plus blank-after-trim = missing, do NOT route the 4 places through samePerson (a shared isMissingName() is
  fine). ... machine.mjs:15 and core.mjs :484/:633 are in scope (on 6a3ee89 these are :492/:641, same lines, read 08:50). Q2: a read with a
  missing reader name is refused, 'REFUSED: read has no reader name', before the author check; report how many real tickets fold differently
  (expect 0); anything the ruling leaves open goes to Jarvis."
Earlier: Jarvis 07:24 (a missing reader never equals anyone; 'null' is a name; samePerson false on a missing side) and 08:10 (blank after trim
is missing; the rule at every name match: REVIEW_APPROVE, BUILDER_ASSIGNED, NEW_COMMIT vs fixer twice).

The places on 6a3ee89 (core.mjs unless said), each with its own compare kept:
- :614 REVIEW_APPROVE `e.actor === s.author_actor` (exact, also in a replay: test_reader_0525_25_11 test_6, 'PM-1' vs 'pm-1' folds)
- :646 BUILDER_ASSIGNED `who(s.read.actor) === who(e.builder)` drops the read
- :762 NEW_COMMIT same head `who(s.read.actor) === who(e.fixed_by)` drops the read
- :795 NEW_COMMIT pure merge `s.fixers.some((x) => who(x) === who(s.read.actor))` drops the carried read
- :492 needSetter `who(name) !== who(w.set_by)` (who set the wait)
- :641 the S4 chase count `who(s.stage_return.builder.actor) !== who(e.builder)` (another builder: the count starts again)
- machine.mjs:15 READER_IS_AUTHOR `who(e.actor) === who(s.builder.actor) || who(e.actor) === who(s.author_actor)` (an entry refusal: live and in a replay)
Missing: null, undefined (the key gone), '' and a text blank after JS trim. A missing name on either side is never a match; every other pair
compares as on 6a3ee89. The live doors refuse a blank builder, fixed_by, reviewer or set_by first, so the places are driven in a replay
(XE.decide fold=True) on a stored row; needSetter is live only and its words are checked first (needWords), so it is probed as a function
(the module text, loaded as a data: module, with the names exported that are not yet: core.mjs on disk is not touched).
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stop_3_12 as stop  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

XDIR = Path(__file__).resolve().parent.parent / "xstate"
GONE = object()                                                    # the key is not there (undefined in JS)
MISSING = (None, "", GONE)
BLANK = (" ", "\t", " ", " \n ")
NO_READER = "read has no reader name"
OWN_REVIEW = "the author cannot approve their own ticket"
READER_IS_AUTHOR = "the reader is the author or the builder: a different reader must read"
OWN_WORK = ("the builder cannot read their own work", "the author cannot read their own ticket", "a builder of this change cannot read it",
            "a reader cannot approve a change they made", READER_IS_AUTHOR)


def js(calls):
    """Each JS expression (over m, the module core.mjs as it is on disk) -> its value, or 'THROWS: <message>'."""
    text = (XDIR / "core.mjs").read_text(encoding="utf-8")
    for n in ("isMissingName", "needSetter", "samePerson"):
        if not re.search(rf"export\s+(function\s+{n}\b|(const|let|var)\s+{n}\b)|export\s*\{{[^}}]*\b{n}\b", text) and re.search(rf"(function\s+{n}\b|(const|let|var)\s+{n}\b)", text):
            text += f"\nexport {{ {n} }};"
    body = ",".join(f"(() => {{ try {{ return {c}; }} catch (e) {{ return 'THROWS: ' + e.message; }} }})()" for c in calls)
    prog = ("import fs from 'fs';"
            "const m = await import('data:text/javascript,' + encodeURIComponent(fs.readFileSync(0, 'utf8')));"
            f"console.log(JSON.stringify([{body}]));")
    r = subprocess.run(["node", "--input-type=module", "-e", prog], cwd=XDIR, input=text, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    return dict(zip(calls, json.loads(r.stdout)))


def lit(x):
    return "undefined" if x is GONE else json.dumps(x)


def name(x):
    return "<gone>" if x is GONE else repr(x)


def stored(stage=6, reader="reader-1", **ctx):
    """XT(stage)'s stored state, its read by `reader` and its context given `ctx`."""
    t = XT(stage)
    st = json.loads(json.dumps(t._st))
    c = st["context"]
    if c.get("read") is not None:
        if reader is GONE:
            c["read"].pop("actor", None)
        else:
            c["read"]["actor"] = reader
    c.update(ctx)
    return st, t.ts


def replay(st, by, ev, ts=1_750_000_000):
    """One event replayed (fold=True) on a stored state -> (state, None), or (the state as it was, the reason)."""
    try:
        return XE.decide(st, by, ev, ts, fold=True), None
    except Rejected as r:
        return st, r.reason


class TheHelper(unittest.TestCase):
    def test_isMissingName(self):
        got = js([f"m.isMissingName({x})" for x in ("null", "undefined", "''", "' '", "'\\t\\n'", "'\\u00a0'")] +
                 [f"m.isMissingName({x})" for x in ("'()'", "'\\u200b'", "'null'", "'undefined'", "'cap'", "' cap '")])
        self.assertEqual(list(got.values()), [True] * 6 + [False] * 6)

    def test_samePerson_false_on_a_missing_side_and_as_before_otherwise(self):
        sides = ("null", "undefined", "''", "' '", "'\\t'")
        got = js([f"m.samePerson({a}, {b})" for a in sides for b in sides + ("'cap'",)] + [f"m.samePerson('cap', {b})" for b in sides])
        self.assertEqual([c for c, v in got.items() if v is not False], [])
        got = js(["m.samePerson('cap', 'Cap')", "m.samePerson('null', 'null')", "m.samePerson('()', '()')", "m.samePerson('(fde-9)', 'fde-9')", "m.samePerson('cap', 'dog')"])
        self.assertEqual(list(got.values()), [True, True, True, True, False])


class ReviewApprove(unittest.TestCase):
    """:614: a reviewer who is missing is never the author who is missing; otherwise the exact === of 6a3ee89 in a replay."""

    def review(self, author, actor):
        created = {"kind": "CREATED", "hash": "v1", "points": list(POINTS)}
        if author is not GONE:
            created["author_actor"] = author
        st, why = replay(None, "Head", created, 1_700_000_000)
        self.assertIsNone(why)
        st2, why = replay(st, "FDE", {"kind": "REVIEW_APPROVE", "hash": view(st)["body_hash"], "actor": actor, "lint_ok": True}, 1_700_000_100)
        return st2, why

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for author in MISSING + BLANK:
            for actor in ("",) + BLANK:                                    # (a reviewer null or gone: need() refuses "missing actor" first)
                if author is not GONE and author is not None and author != actor:
                    continue
                with self.subTest(author=name(author), actor=repr(actor)):
                    st, why = self.review(author, actor)
                    self.assertIsNone(why)
                    self.assertEqual(view(st)["lint"]["review_actor"], actor)

    def test_the_own_compare_is_unchanged(self):
        self.assertEqual(self.review("pm-1", "pm-1")[1], OWN_REVIEW)
        self.assertEqual(self.review("null", "null")[1], OWN_REVIEW)
        for author, actor in (("pm-1", "PM-1"), ("pm-1", " pm-1"), ("pm-1", "fde-2")):     # exact ===: other letters fold in a replay (test_reader_0525 test_6)
            with self.subTest(author=author, actor=actor):
                self.assertIsNone(self.review(author, actor)[1])


class BuilderAssigned(unittest.TestCase):
    """:646: a builder assigned drops a read by that builder (INV:61), who() as before; a missing name on either side drops nothing."""

    def assign(self, reader, builder):
        st, _ = stored(reader=reader)
        st2, why = replay(st, "Head", {"kind": "BUILDER_ASSIGNED", "builder": builder, "points_hash": view(st)["body_hash"]})
        self.assertIsNone(why)
        return view(st2).get("read")

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for reader in MISSING + BLANK:
            for builder in ("",) + BLANK:
                with self.subTest(reader=name(reader), builder=repr(builder)):
                    self.assertTrue(self.assign(reader, builder))

    def test_the_own_compare_is_unchanged(self):
        for builder in ("reader-1", "READER-1", " reader-1\t"):
            with self.subTest(builder=builder):
                self.assertFalse(self.assign("reader-1", builder))
        self.assertFalse(self.assign("null", "NULL"))
        self.assertTrue(self.assign("reader-1", "fde-3"))
        self.assertTrue(self.assign("reader-1", "(reader-1)"))                    # who(), not R11's wide match


class NewCommitSameHead(unittest.TestCase):
    """:762: the same head told again with fixed_by drops a read by that fixer, who() as before."""

    def fix(self, reader, fixed_by):
        st, _ = stored(reader=reader)
        st2, why = replay(st, "CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": fixed_by})
        self.assertIsNone(why)
        return view(st2).get("read")

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for reader in MISSING + BLANK:
            for fixed_by in BLANK:                                         # (fixed_by '' is skipped by `if (e.fixed_by)`)
                with self.subTest(reader=name(reader), fixed_by=repr(fixed_by)):
                    self.assertTrue(self.fix(reader, fixed_by))

    def test_the_own_compare_is_unchanged(self):
        for fixed_by in ("reader-1", "READER-1 ", "\treader-1"):
            with self.subTest(fixed_by=fixed_by):
                self.assertFalse(self.fix("reader-1", fixed_by))
        self.assertFalse(self.fix("null", "null"))
        self.assertTrue(self.fix("reader-1", "fde-3"))
        self.assertTrue(self.fix("reader-1", "reader-1​"))                  # who(), not R11's wide match


class NewCommitPureMerge(unittest.TestCase):
    """:795: a pure merge of main carries the read, not one by a fixer, who() as before."""

    def carry(self, reader, fixers):
        st, _ = stored(reader=reader, fixers=list(fixers))
        st2, why = replay(st, "CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertIsNone(why)
        r = view(st2).get("read")
        if r:
            self.assertEqual(r["head8"], H2[:8])
        return r

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for reader in MISSING + BLANK:
            for fixers in ([""], [None], [" "], ["\t", "fde-3"], [" "]):
                with self.subTest(reader=name(reader), fixers=fixers):
                    self.assertTrue(self.carry(reader, fixers))

    def test_the_own_compare_is_unchanged(self):
        self.assertFalse(self.carry("reader-1", ["fde-3", " Reader-1"]))
        self.assertFalse(self.carry("null", ["NULL"]))
        self.assertTrue(self.carry("reader-1", ["fde-3"]))
        self.assertTrue(self.carry("reader-1", ["[reader-1]"]))                  # who(), not R11's wide match


class WhoSetTheWait(unittest.TestCase):
    """:492 needSetter: a replacement by one who did not set the wait is refused (who() as before); a missing name on either side is not the
    setter. Live, needWords refuses a set_by with no letter first, so the place is probed as the function."""

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        calls = [f"m.needSetter({{signed_by: 'FDE', set_by: {lit(w)}}}, 'FDE', {lit(n)})" for w in ("", " ", "\t", None) for n in ("", " ", " ")]
        got = js(calls)
        for c, v in got.items():
            with self.subTest(call=c):
                self.assertIsInstance(v, str)
                self.assertTrue(v.startswith("THROWS: only FDE"), v)

    def test_the_own_compare_is_unchanged(self):
        got = js(["m.needSetter({signed_by: 'FDE', set_by: 'fde-1'}, 'FDE', 'FDE-1 ')", "m.needSetter({signed_by: 'FDE', set_by: 'fde-1'}, 'FDE', undefined)",
                  "m.needSetter({signed_by: ' ', set_by: ' '}, 'Head', ' ')", "m.needSetter({signed_by: 'FDE', set_by: 'fde-1'}, 'FDE', 'fde-2')",
                  "m.needSetter({signed_by: 'FDE', set_by: 'fde-1'}, 'FDE', '(fde-1)')"])
        v = list(got.values())
        self.assertEqual(v[:3], [None, None, None])
        self.assertTrue(v[3].startswith("THROWS: only FDE (fde-1)"), v[3])
        self.assertTrue(v[4].startswith("THROWS: only FDE (fde-1)"), v[4])           # who(), not R11's wide match


class ChaseCountAtANewBuilder(unittest.TestCase):
    """:641 (S4): after a return, another builder starts the chase count again; the same one (who()) keeps it. A missing name on either side
    is not the same builder: the count starts again."""

    def assign(self, returned, builder):
        t = stop.TheStage2Count.chased(None, 1)
        st = json.loads(json.dumps(t._st))
        st["context"]["stage_return"]["builder"]["actor"] = returned
        self.assertTrue(view(st)["loops"]["2"].get("kept_for_return"))
        st2, why = replay(st, "Head", {"kind": "BUILDER_ASSIGNED", "builder": builder, "points_hash": view(st)["body_hash"]}, t.ts + 60)
        self.assertIsNone(why)
        return view(st2)["loops"].get("2")

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for returned in ("", None) + BLANK:
            for builder in ("",) + BLANK:
                with self.subTest(returned=repr(returned), builder=repr(builder)):
                    self.assertIsNone(self.assign(returned, builder))

    def test_the_own_compare_is_unchanged(self):
        for returned, builder in (("fde-9", "FDE-9 "), ("FDE-9\t", "fde-9")):
            with self.subTest(returned=returned, builder=builder):
                self.assertEqual(self.assign(returned, builder)["attempts"], {"_": 1})
        self.assertIsNone(self.assign("fde-9", "fde-8"))
        self.assertIsNone(self.assign("fde-9", "(fde-9)"))                        # who(), not R11's wide match


class ReaderIsAuthor(unittest.TestCase):
    """machine.mjs:15, the entry refusal READER_IS_AUTHOR (live and in a replay): a reader who is missing is never the builder or the author."""

    def fold_read(self, reader, builder="fde-9", author="pm-1"):
        st, _ = stored(stage=4)
        c = st["context"]
        c["builder"]["actor"], c["author_actor"] = builder, author
        ev = {"kind": "READ_APPROVE", "head": H1, "points": list(POINTS)}
        if reader is not GONE:
            ev["actor"] = reader
        return replay(st, "FDE", ev)

    def test_missing_vs_missing_and_blank_vs_blank_never_match(self):
        for reader in ("",) + BLANK:
            for builder, author in ((" ", "pm-1"), ("fde-9", " "), ("\t", " "), ("", ""), (None, None)):
                with self.subTest(reader=repr(reader), builder=builder, author=author):
                    st, why = self.fold_read(reader, builder, author)
                    for own in OWN_WORK:
                        self.assertNotIn(own, why or "")

    def test_the_own_compare_is_unchanged(self):
        for reader, builder, author in (("FDE-9", "fde-9", "pm-1"), (" pm-1", "fde-9", "PM-1"), ("null", "null", "pm-1")):
            with self.subTest(reader=reader, builder=builder, author=author):
                self.assertIn(READER_IS_AUTHOR, self.fold_read(reader, builder, author)[1] or "")
        self.assertNotIn(READER_IS_AUTHOR, self.fold_read("(fde-9)")[1] or "")     # who() at the entry, as before
        self.assertIsNone(self.fold_read("reader-2")[1])


class Q2AReadWithNoReaderName(unittest.TestCase):
    """Q2: live, a read whose reader name is missing is refused 'read has no reader name', before the author check. A replay is untouched."""

    def live(self, kind, reader, **ctx):
        t = XT(4)
        t._st["context"].update(ctx)
        ev = {"kind": kind, "head": H1, "points": list(POINTS)}
        if reader is not GONE:
            ev["actor"] = reader
        return t.refused("FDE", ev)

    def test_refused_live(self):
        for kind in ("READ_APPROVE", "READ_CHANGES"):
            for reader in MISSING + BLANK:
                with self.subTest(kind=kind, reader=name(reader)):
                    self.assertEqual(self.live(kind, reader), NO_READER)

    def test_before_the_author_check(self):
        for kind in ("READ_APPROVE", "READ_CHANGES"):
            for reader in BLANK:
                with self.subTest(kind=kind, reader=repr(reader)):
                    self.assertEqual(self.live(kind, reader, author_actor=reader), NO_READER)
                    self.assertEqual(self.live(kind, reader, author_actor=" ", builder={"actor": reader, "points_hash": XT(4).s["body_hash"]}), NO_READER)

    def test_a_named_reader_is_not_this_refusal(self):
        self.assertIsNone(self.live("READ_APPROVE", "reader-2"))
        self.assertIn(READER_IS_AUTHOR, self.live("READ_APPROVE", "PM-1"))
        self.assertEqual(self.live("READ_APPROVE", "---"), "READ_APPROVE: actor has no letter or digit: it names nobody")
        self.assertEqual(self.live("READ_APPROVE", 7), "READ_APPROVE: actor must be text")

    def test_a_replay_is_untouched(self):
        for reader in ("", " ", GONE):
            with self.subTest(reader=name(reader)):
                st, _ = stored(stage=4)
                ev = {"kind": "READ_APPROVE", "head": H1, "points": list(POINTS)}
                if reader is not GONE:
                    ev["actor"] = reader
                _, why = replay(st, "FDE", ev)
                self.assertNotIn(NO_READER, why or "")


if __name__ == "__main__":
    unittest.main()
