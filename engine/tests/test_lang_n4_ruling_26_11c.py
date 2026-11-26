"""Lang, 26-11, on b6682c5: tests for the Head's ruling N4 of 26-11 and its extension of 08:10 (v3 of test_lang_n4_ruling_26_11: all the
cases of v2, test_lang_n4_ruling_26_11b, unchanged, and whitespace-only names as missing at samePerson and at the four name matches of the
extension). New file only, no existing test touched. Goes to build/tests/.

Source 1: Jarvis RULINGS (Bifrost 2.0 HEAD) 26-11 07:24, relayed by Wanda WO-M22695 (the brief of v2 named it WO-M22693). Verbatim:
  "N4: a BUG, fix it: a missing reader (null, undefined, '') never equals anyone, and the string 'null' is a name like any other, never a
  sentinel; samePerson(x, y) is false when either side is missing. Tests: samePerson('null', null) false, samePerson(null, null) false,
  samePerson('', '') false, samePerson('cap','Cap') per the existing case rule. A read with no reader counts for nobody (RULES 18 one reader per
  head)."
Source 2: Jarvis RULING N4 extended (Bifrost HEAD, 26-11 08:10, WO-M22762). Verbatim:
  "(a) YES: a name that is blank after trim counts as MISSING, so two whitespace-only names are never the same person; '()' stays as is (R11
  refuses it at the doors). (b) YES: the missing-never-equals rule applies at EVERY name match, not only samePerson: BUILDER_ASSIGNED (~:643),
  NEW_COMMIT vs fixer (~:759, ~:792), REVIEW_APPROVE (~:611). Best: route all four through the one samePerson helper so there is one rule in
  one place. Tests at each of the four: missing vs missing = not equal, blank vs blank = not equal, a no-reader read clears nothing. Line
  numbers are from a patched tree: re-find them on the head before building."
The four on the head b6682c5 (core.mjs): REVIEW_APPROVE :606 (`e.actor === s.author_actor`, in a replay too), BUILDER_ASSIGNED :638
(`who(s.read.actor) === who(e.builder)` clears the read), NEW_COMMIT :754 (the same head told again with fixed_by: `who(s.read.actor) ===
who(e.fixed_by)` clears the read) and NEW_COMMIT :787 (a read carried by a pure merge of main: `who(x) === who(s.read.actor)` over the fixers
clears it). In scope by Hawkeye (26-11 07:49, for source 1): names(null, null), names('', '') and the replay checks of read() (core.mjs:1321,
:1324).

What the tests lean on (behaviour, and two names the rulings themselves use):
- samePerson is not exported on b6682c5. SamePerson and SamePersonBlank read core.mjs (it imports nothing), add `export { samePerson }` when
  the text does not export it already, and import that text as a data: module in node; core.mjs on disk is not touched. The name samePerson
  is the rulings' own.
- names is exported by core.mjs; Names and NamesBlank import it from the same module text. The name is Hawkeye's (named in his scope note).
- The rest goes through events only (xhelpers XT, XE.decide with fold=True as test_nobody_n4_25_11 replays an old log) and a stored row
  (the row's context set in t._st of xhelpers XT, as an imported or older row may hold it). Blank names are refused at the doors
  (machine.mjs:39, "must be text"), so the four places are reached by a replay (fold=True), as an old log or a stored row holds them.
  Words asserted: the NOBODY_READ and OWN_READ blockers, the own-work refusals of read() (core.mjs:1321-1324) and of REVIEW_APPROVE
  (core.mjs:606), all strings already pinned by other tests. Whether a read is cleared is read from the row (its read field).
On b6682c5 before the fix: samePerson('null', null) is true by its second clause (plain(null) is the text "null"), samePerson(null, null) and
samePerson('', '') by names() (who(null) === who('') === ""); names(null, null), names('', ''), names(undefined, undefined) are true; a replayed
READ_APPROVE by '' is refused "the builder cannot read their own work" when the builder is '' or null, and "a reader cannot approve a change
they made" when a fixer is '' or null: the read by nobody is taken as the builder's or the fixer's own. Whitespace-only names are equal by
who() (it trims): samePerson(' ', '\\t') is true; a replayed REVIEW_APPROVE by '' or ' ' of a ticket whose author is the same text is refused
as the author's own; a stored read by '', ' ' or null is cleared by a replayed BUILDER_ASSIGNED of '' or ' ', by a NEW_COMMIT of the same head
fixed_by ' ', and by a pure merge of main when a fixer is '', ' ' or null.
The existing case rule: who() (core.mjs:48), test_frozen_row_25_11 Readers.test_c8. So samePerson('cap', 'Cap') is true.
A read with no reader is NOBODY_READ (N4 of 25-11, the Head 13:48, M21119, PROVISIONAL, core.mjs:150-151) and gives no merge.
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

XDIR = Path(__file__).resolve().parent.parent / "xstate"
NOBODY_READ = "the read is by nobody (its reader has no name with a letter or a digit): somebody reads it"
OWN_READ = "the read is by one who built, fixed or wrote this change: a different reader reads it"
OWN_WORK = ("the builder cannot read their own work", "the author cannot read their own ticket", "a builder of this change cannot read it",
            "a reader cannot approve a change they made")
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}

# (said, actor) as JavaScript values: undefined cannot pass through JSON
CASES = [("'null'", "null"), ("null", "'null'"), ("null", "null"), ("''", "''"), ("'cap'", "'Cap'"), ("'Cap'", "'cap'"),
         ("'null'", "undefined"), ("undefined", "'null'"), ("undefined", "undefined"), ("'undefined'", "undefined"), ("undefined", "'undefined'"),
         ("null", "undefined"), ("undefined", "null"), ("''", "null"), ("null", "''"), ("''", "undefined"), ("undefined", "''"),
         ("'null'", "''"), ("''", "'null'"), ("'cap'", "''"), ("''", "'cap'"), ("'cap'", "null"), ("null", "'cap'"), ("'cap'", "undefined"),
         ("'null'", "'null'"), ("'NULL'", "'null'"), ("'undefined'", "'undefined'"), ("'null'", "'cap'"),
         # N4 extended (a): blank after trim is missing; '()' stays as is
         ("' '", "' '"), ("'\\t'", "'  '"), ("'\\u00a0'", "' '"), ("' \\n '", "'\\t'"),
         ("' '", "null"), ("null", "' '"), ("' '", "''"), ("''", "' '"), ("' '", "undefined"), ("undefined", "' '"),
         ("' '", "'cap'"), ("'cap'", "' '"), ("' '", "'()'"), ("'()'", "' '"), ("' '", "'null'"), ("'null'", "' '"),
         ("'()'", "'()'"), ("' cap '", "'Cap'"), ("'cap'", "'\\tCap '")]
_said = None


def _run():
    global _said
    if _said is None:
        text = (XDIR / "core.mjs").read_text(encoding="utf-8")
        if not re.search(r"export\s+(async\s+)?(function\s*\*?\s*samePerson\b|(const|let|var)\s+samePerson\b)|export\s*\{[^}]*\bsamePerson\b", text):
            text += "\nexport { samePerson };"
        calls = [f"m.{f}({a}, {b})" for f in ("samePerson", "names") for a, b in CASES]
        js = ("import fs from 'fs';"
              "const m = await import('data:text/javascript,' + encodeURIComponent(fs.readFileSync(0, 'utf8')));"
              f"console.log(JSON.stringify([{', '.join(calls)}]));")
        r = subprocess.run(["node", "--input-type=module", "-e", js], cwd=XDIR, input=text, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout)
        _said = {"samePerson": dict(zip(CASES, out[:len(CASES)])), "names": dict(zip(CASES, out[len(CASES):]))}
    return _said


def same(said, actor):
    """samePerson(said, actor) of core.mjs as it is on disk now (all CASES, and names() of them, in one node run)."""
    return _run()["samePerson"][(said, actor)]


def names(said, actor):
    """names(said, actor) of core.mjs as it is on disk now."""
    return _run()["names"][(said, actor)]


UNDEFINED_PAIRS = [("'null'", "undefined"), ("undefined", "'null'"), ("undefined", "undefined"), ("'undefined'", "undefined"),
                   ("undefined", "'undefined'"), ("null", "undefined"), ("undefined", "null"), ("''", "undefined"), ("undefined", "''"),
                   ("'cap'", "undefined")]
ONE_SIDE_PAIRS = [("''", "null"), ("null", "''"), ("'null'", "''"), ("''", "'null'"), ("'cap'", "''"), ("''", "'cap'"), ("'cap'", "null"),
                  ("null", "'cap'")]


class SamePerson(unittest.TestCase):
    def test_the_text_null_is_not_a_missing_reader(self):
        """The ruling: samePerson('null', null) false; 'null' is never a sentinel ("either side")."""
        self.assertIs(same("'null'", "null"), False)
        self.assertIs(same("null", "'null'"), False)

    def test_null_and_null_is_false(self):
        """The ruling: samePerson(null, null) false."""
        self.assertIs(same("null", "null"), False)

    def test_empty_and_empty_is_false(self):
        """The ruling: samePerson('', '') false."""
        self.assertIs(same("''", "''"), False)

    def test_cap_and_Cap_per_the_case_rule(self):
        """The ruling: samePerson('cap','Cap') per the existing case rule: who() (core.mjs:48), C8 of test_frozen_row_25_11: true."""
        self.assertIs(same("'cap'", "'Cap'"), True)
        self.assertIs(same("'Cap'", "'cap'"), True)

    def test_undefined_on_either_side_is_false(self):
        """The ruling: a missing reader is null, undefined or ''; samePerson is false when either side is missing."""
        for a, b in UNDEFINED_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), False)

    def test_one_side_missing_by_null_or_empty_is_false(self):
        """The ruling: false when either side is missing, also when the other side is missing in another way or is a name."""
        for a, b in ONE_SIDE_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), False)

    def test_the_text_null_is_a_name_like_any_other(self):
        """The ruling: 'null' is a name like any other: it is the same person as 'null' (and, by the case rule, 'NULL'); 'undefined' too."""
        self.assertIs(same("'null'", "'null'"), True)
        self.assertIs(same("'NULL'", "'null'"), True)
        self.assertIs(same("'undefined'", "'undefined'"), True)
        self.assertIs(same("'null'", "'cap'"), False)


class Names(unittest.TestCase):
    """The ruling ("a missing reader never equals anyone"), for names() (Hawkeye 07:49: in scope)."""

    def test_null_and_null_is_false(self):
        self.assertIs(names("null", "null"), False)

    def test_empty_and_empty_is_false(self):
        self.assertIs(names("''", "''"), False)

    def test_undefined_on_either_side_is_false(self):
        for a, b in UNDEFINED_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(names(a, b), False)

    def test_one_side_missing_by_null_or_empty_is_false(self):
        for a, b in ONE_SIDE_PAIRS + [("'null'", "null"), ("null", "'null'")]:
            with self.subTest(said=a, actor=b):
                self.assertIs(names(a, b), False)

    def test_names_still_name(self):
        """Controls: the case rule and 'null' as a name stand for names() too."""
        for a, b in (("'cap'", "'Cap'"), ("'Cap'", "'cap'"), ("'null'", "'null'"), ("'NULL'", "'null'"), ("'undefined'", "'undefined'")):
            with self.subTest(said=a, actor=b):
                self.assertIs(names(a, b), True)
        self.assertIs(names("'null'", "'cap'"), False)


MISSING = object()


def stored(t, **read):
    """The row as stored, its read given another actor (actor=None: null; actor=MISSING: the key removed)."""
    t._st = json.loads(json.dumps(t._st))
    if read["actor"] is MISSING:
        del t._st["context"]["read"]["actor"]
    else:
        t._st["context"]["read"]["actor"] = read["actor"]
    return t._st["context"]


def row(t):
    """The stored context of t, to set fields of it as a stored or imported row may hold them."""
    t._st = json.loads(json.dumps(t._st))
    return t._st["context"]


class StoredReadWithNoReader(unittest.TestCase):
    """The ruling: a read with no reader counts for nobody. The row says NOBODY_READ only, never OWN_READ, and the merge is refused."""

    def settle(self, t):
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})      # any event: the row is derived again
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.s["blocked_by"], NOBODY_READ)
        why = t.refused("Head", dict(MERGE))
        self.assertIsNotNone(why)
        self.assertIn(NOBODY_READ, why)
        self.assertNotIn(OWN_READ, why)
        self.assertEqual(t.stage, 5)

    def test_a_fixer_named_null_and_a_read_by_null(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "null"})
        self.assertEqual(t.s["fixers"], ["null"])
        stored(t, actor=None)
        self.settle(t)

    def test_a_fixer_named_undefined_and_a_read_with_no_actor_key(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "undefined"})
        stored(t, actor=MISSING)
        self.settle(t)

    def test_a_builder_named_null_and_a_read_by_null(self):
        t = XT(6)
        stored(t, actor=None)["builder"]["actor"] = "null"
        self.settle(t)

    def test_an_author_named_null_and_a_read_by_null(self):
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
        t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "null"})
        t.reach(6)
        self.assertEqual(t.s["author_actor"], "null")
        stored(t, actor=None)
        self.settle(t)

    def test_a_read_by_empty_text_beside_empty_and_null_names(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "null"})
        c = stored(t, actor="")
        c["fixers"] = ["null", ""]
        c["builder"]["actor"] = ""
        c["author_actor"] = ""
        self.settle(t)

    def test_a_read_by_nobody_beside_a_builder_null_a_fixer_empty_and_an_author_empty(self):
        """The brief: a stored read by '', null or undefined against builder null, fixer '' and author '' counts for nobody."""
        for actor in ("", None, MISSING):
            for builder, fixers, author in ((None, [], "pm-1"), ("fde-9", [""], "pm-1"), ("fde-9", [], ""), (None, [""], ""), ("", [None], None)):
                with self.subTest(read=actor, builder=builder, fixers=fixers, author=author):
                    t = XT(6)
                    c = stored(t, actor=actor)
                    c["builder"]["actor"], c["fixers"], c["author_actor"] = builder, fixers, author
                    self.settle(t)


def sub(log, kind, **kw):
    """The log with the events of `kind` given other fields (MISSING: the key removed)."""
    out = []
    for by, ev, ts in log:
        if ev["kind"] == kind:
            ev = {k: v for k, v in dict(ev, **kw).items() if v is not MISSING}
        out.append((by, ev, ts))
    return out


def fold(log, st=None):
    """The log replayed as an old log is (fold=True). -> (the stored state, None), or (the state before it, the reason it stopped)."""
    for by, ev, ts in log:
        try:
            st = XE.decide(st, by, ev, ts, fold=True)
        except Rejected as r:
            return st, r.reason
    return st, None


def after_read(t):
    """The events of XT(6) from its READ_APPROVE on, the read by reader-1."""
    full = XT(6).log
    i = [ev["kind"] for _, ev, _ in full].index("READ_APPROVE")
    return [(by, ev, ts - full[i][2] + t.ts + 60) for by, ev, ts in full[i:]]


class FoldedReadWithNoReader(unittest.TestCase):
    """The ruling, in a replay: a READ_APPROVE with no reader ('', null, undefined) in an old log is never taken as the builder's, a fixer's
    or the author's own read (read(), core.mjs:1321, :1324 on b6682c5). It counts for nobody: either it folds and the row says NOBODY_READ only
    and no merge rests on it, or the fold stops on it for a reason that is not one of own work. Each set-up is checked by a control in which
    reader-1 reads and the row is ready to merge."""

    def nobody(self, st, why):
        if why is not None:
            for own in OWN_WORK:
                self.assertNotIn(own, why)
            self.assertFalse((view(st) or {}).get("read") if st else None)
            return
        s = view(st)
        self.assertEqual((s["stage"], s["blocked_by"]), (5, NOBODY_READ))
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, st, 1_800_000_000, []
        why = t.refused("Head", dict(MERGE))
        self.assertIsNotNone(why)
        self.assertIn(NOBODY_READ, why)
        self.assertNotIn(OWN_READ, why)

    def ready(self, st, why):
        """The control: with reader-1 the same log folds and the row is ready to merge (as XT(6) is)."""
        self.assertIsNone(why)
        self.assertEqual((view(st)["stage"], view(st)["blocked_by"]), (XT(6).stage, None))
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, st, 1_800_000_000, []
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_a_builder_empty_and_a_read_by_empty_in_an_old_log(self):
        log = sub(XT(6).log, "BUILDER_ASSIGNED", builder="")
        self.ready(*fold(log))
        self.nobody(*fold(sub(log, "READ_APPROVE", actor="")))

    def test_a_builder_null_and_a_read_by_empty_replayed_on_a_stored_row(self):
        t = XT(4)
        row(t)["builder"]["actor"] = None
        self.ready(*fold(after_read(t), t._st))
        self.nobody(*fold(sub(after_read(t), "READ_APPROVE", actor=""), t._st))

    def test_a_fixer_empty_or_null_and_a_read_by_empty_replayed_on_a_stored_row(self):
        for fixers in ([""], [None], ["", "fde-3"]):
            with self.subTest(fixers=fixers):
                t = XT(4)
                row(t)["fixers"] = fixers
                self.ready(*fold(after_read(t), t._st))
                self.nobody(*fold(sub(after_read(t), "READ_APPROVE", actor=""), t._st))

    def test_an_author_empty_and_a_read_by_empty_in_an_old_log(self):
        log = sub(XT(6).log, "CREATED", author_actor="")
        self.ready(*fold(log))
        self.nobody(*fold(sub(log, "READ_APPROVE", actor="")))

    def test_all_three_missing_and_a_read_by_empty_in_an_old_log(self):
        log = sub(sub(XT(6).log, "CREATED", author_actor=""), "BUILDER_ASSIGNED", builder="")
        self.ready(*fold(log))
        t = XT(4)
        c = row(t)
        c["author_actor"], c["builder"]["actor"], c["fixers"] = "", None, [""]
        self.ready(*fold(after_read(t), t._st))
        self.nobody(*fold(sub(log, "READ_APPROVE", actor="")))
        self.nobody(*fold(sub(after_read(t), "READ_APPROVE", actor=""), t._st))

    def test_a_read_by_null_or_with_no_reader_key_in_an_old_log(self):
        """A read by null or with no actor counts for nobody either, beside a builder '' or null, a fixer '' and an author ''."""
        for actor in (None, MISSING):
            with self.subTest(read=actor, builder=""):
                log = sub(sub(XT(6).log, "BUILDER_ASSIGNED", builder=""), "CREATED", author_actor="")
                self.nobody(*fold(sub(log, "READ_APPROVE", actor=actor)))
            with self.subTest(read=actor, builder=None, fixers=[""]):
                t = XT(4)
                c = row(t)
                c["builder"]["actor"], c["fixers"] = None, [""]
                self.nobody(*fold(sub(after_read(t), "READ_APPROVE", actor=actor), t._st))


class ANameNamedNullStillCounts(unittest.TestCase):
    """Controls: 'null' is a name like any other, and the case rule stands."""

    def test_a_stored_read_by_null_beside_a_fixer_null_is_their_own(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "null"})
        stored(t, actor="null")
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        self.assertEqual(t.s["blocked_by"], OWN_READ)
        self.assertIn(OWN_READ, t.refused("Head", dict(MERGE)))

    def test_the_fixer_null_or_cap_does_not_read_the_fix_in_other_letters(self):
        for fixer, reader in (("null", "null"), ("null", "NULL"), ("cap", "Cap")):
            with self.subTest(fixer=fixer, reader=reader):
                t = XT(4)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": fixer})
                self.assertEqual((t.stage, t.s["fixers"]), (4, [fixer]))
                self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": reader, "points": list(POINTS)}))
                self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-2", "points": list(POINTS)}))

    def test_a_builder_or_fixer_named_null_in_an_old_log_does_not_read_their_own(self):
        """In a replay the reader "null" (or "NULL") beside a builder or a fixer "null" does not fold as a read; reader-1 does."""
        log = sub(XT(6).log, "BUILDER_ASSIGNED", builder="null")
        self.assertIsNone(fold(log)[1])
        for reader in ("null", "NULL"):
            with self.subTest(builder="null", reader=reader):
                self.assertIsNotNone(fold(sub(log, "READ_APPROVE", actor=reader))[1])
        t = XT(4)
        row(t)["fixers"] = ["null"]
        self.assertIsNone(fold(after_read(t), t._st)[1])
        for reader in ("null", "NULL"):
            with self.subTest(fixer="null", reader=reader):
                self.assertIsNotNone(fold(sub(after_read(t), "READ_APPROVE", actor=reader), t._st)[1])



# ---- N4 extended (Jarvis, Bifrost HEAD, 26-11 08:10, WO-M22762) ----
from xhelpers import H2  # noqa: E402

BLANK_PAIRS = [("' '", "' '"), ("'\\t'", "'  '"), ("'\\u00a0'", "' '"), ("' \\n '", "'\\t'")]
BLANK_MISSING_PAIRS = [("' '", "null"), ("null", "' '"), ("' '", "''"), ("''", "' '"), ("' '", "undefined"), ("undefined", "' '")]
BLANK_NAME_PAIRS = [("' '", "'cap'"), ("'cap'", "' '"), ("' '", "'()'"), ("'()'", "' '"), ("' '", "'null'"), ("'null'", "' '")]
AS_IS_PAIRS = [("'()'", "'()'"), ("' cap '", "'Cap'"), ("'cap'", "'\\tCap '")]


class SamePersonBlank(unittest.TestCase):
    """(a): a name that is blank after trim counts as MISSING, so two whitespace-only names are never the same person; '()' stays as is."""

    def test_two_blank_names_are_never_the_same_person(self):
        for a, b in BLANK_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), False)

    def test_a_blank_name_and_a_missing_one_are_not_the_same_person(self):
        for a, b in BLANK_MISSING_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), False)

    def test_a_blank_name_is_nobody_beside_a_name(self):
        for a, b in BLANK_NAME_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), False)

    def test_brackets_stay_as_is_and_a_name_with_spaces_round_it_is_still_the_name(self):
        """'()' stays as is (R11 refuses it at the doors): samePerson('()', '()') is true as on the head; ' cap ' is cap by the case rule."""
        for a, b in AS_IS_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(same(a, b), True)


class NamesBlank(unittest.TestCase):
    """(a) and (b) for names(), which samePerson rests on: blank after trim is missing; '()' stays as is."""

    def test_blank_is_missing(self):
        for a, b in BLANK_PAIRS + BLANK_MISSING_PAIRS + BLANK_NAME_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(names(a, b), False)

    def test_brackets_stay_as_is(self):
        for a, b in AS_IS_PAIRS:
            with self.subTest(said=a, actor=b):
                self.assertIs(names(a, b), True)


def decide(st, by, ev):
    """One event replayed on a stored state (fold=True). -> (the new state, None), or (the state as it was, the reason it was refused)."""
    try:
        return XE.decide(st, by, ev, 1_750_000_000, fold=True), None
    except Rejected as r:
        return st, r.reason


def with_read(stage=6, actor="reader-1", **ctx):
    """A stored row of XT(stage) whose read is by `actor` (None: null; MISSING: no actor key) and whose context has `ctx` set."""
    t = XT(stage)
    c = stored(t, actor=actor)
    for k, v in ctx.items():
        c[k] = v
    return t


def kept(tc, st, why, before, head=H1):
    """The no-reader read clears nothing: the event folds, the read stands as it was, and it counts for nobody (NOBODY_READ only, no merge)."""
    tc.assertIsNone(why)
    s = view(st)
    tc.assertTrue(s.get("read"), "the read by nobody was cleared")
    tc.assertEqual({k: v for k, v in s["read"].items() if k not in ("head8", "carried_from")},
                   {k: v for k, v in before.items() if k not in ("head8", "carried_from")})
    tc.assertEqual((s["stage"], s["blocked_by"]), (5, NOBODY_READ))
    t = XT.__new__(XT)
    t.E, t._st, t.ts, t.log = XE, st, 1_800_000_000, []
    why = t.refused("Head", dict(MERGE, head=head))
    tc.assertIsNotNone(why)
    tc.assertIn(NOBODY_READ, why)
    tc.assertNotIn(OWN_READ, why)


def cleared(tc, st, why):
    """The control: a read by a person named at the event is cleared (the row is back at 4, no read yet)."""
    tc.assertIsNone(why)
    tc.assertFalse(view(st).get("read"))
    tc.assertEqual(view(st)["stage"], 4)


class BuilderAssignedNoReader(unittest.TestCase):
    """(b) at BUILDER_ASSIGNED (core.mjs:638 on b6682c5): a builder assigned who is missing or blank is not the reader of a read with no
    reader, so that read is not cleared as the new builder's own. Controls: reader-1 assigned as builder (also as READER-1) clears it."""

    def run_one(self, reader, builder):
        t = with_read(actor=reader)
        before = dict(t.s["read"])
        st, why = decide(t._st, "Head", {"kind": "BUILDER_ASSIGNED", "builder": builder, "points_hash": t.s["body_hash"]})
        return st, why, before

    def controls(self):
        for builder in ("reader-1", "READER-1", " reader-1 "):
            with self.subTest(control=builder):
                st, why, _ = self.run_one("reader-1", builder)
                cleared(self, st, why)

    def test_missing_vs_missing_is_not_equal(self):
        for reader in ("", None, MISSING):
            with self.subTest(read=reader, builder=""):
                kept(self, *self.run_one(reader, ""))
        self.controls()

    def test_blank_vs_blank_is_not_equal(self):
        for reader, builder in ((" ", " "), (" ", "\t"), ("\u00a0", "  "), ("\t\n", " ")):
            with self.subTest(read=reader, builder=builder):
                kept(self, *self.run_one(reader, builder))
        self.controls()

    def test_a_no_reader_read_clears_nothing(self):
        for reader in ("", " ", None, MISSING):
            for builder in ("", " ", "fde-7"):
                with self.subTest(read=reader, builder=builder):
                    kept(self, *self.run_one(reader, builder))


class NewCommitSameHeadNoReader(unittest.TestCase):
    """(b) at NEW_COMMIT, the same head told again with fixed_by (core.mjs:754 on b6682c5): a fixer who is missing or blank is not the
    reader of a read with no reader, so that read is not cleared. Controls: fixed_by reader-1 (also READER-1) clears a read by reader-1."""

    def run_one(self, reader, fixer):
        t = with_read(actor=reader)
        before = dict(t.s["read"])
        st, why = decide(t._st, "CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": fixer})
        return st, why, before

    def controls(self):
        for fixer in ("reader-1", "READER-1"):
            with self.subTest(control=fixer):
                st, why, _ = self.run_one("reader-1", fixer)
                cleared(self, st, why)

    def test_missing_vs_missing_is_not_equal(self):
        for reader in ("", None, MISSING):
            for fixer in ("", " "):
                with self.subTest(read=reader, fixed_by=fixer):
                    kept(self, *self.run_one(reader, fixer))
        self.controls()

    def test_blank_vs_blank_is_not_equal(self):
        for reader, fixer in ((" ", "  "), (" ", "\t"), ("\u00a0", " \n"), ("\t", "\u00a0")):
            with self.subTest(read=reader, fixed_by=fixer):
                kept(self, *self.run_one(reader, fixer))
        self.controls()

    def test_a_no_reader_read_clears_nothing(self):
        for reader in ("", " ", None, MISSING):
            for fixer in (" ", "\t", "fde-7"):
                with self.subTest(read=reader, fixed_by=fixer):
                    st, why, before = self.run_one(reader, fixer)
                    kept(self, st, why, before)
                    self.assertIn(fixer, view(st)["fixers"])


class NewCommitCarriedReadNoReader(unittest.TestCase):
    """(b) at NEW_COMMIT, a read carried to the new head by a pure merge of main (core.mjs:787 on b6682c5): a fixer who is missing or blank
    is not the reader of a read with no reader, so the carried read is not cleared. Controls: a fixer reader-1 (also READER-1) clears a read by
    reader-1; with no fixer the read by reader-1 is carried and the row is ready to merge at the new head."""

    def run_one(self, reader, fixers, fixed_by=None):
        t = with_read(actor=reader, fixers=fixers)
        before = dict(t.s["read"])
        ev = {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}
        if fixed_by is not None:
            ev["fixed_by"] = fixed_by
        st, why = decide(t._st, "CI", ev)
        return st, why, before

    def controls(self):
        for fixers in (["reader-1"], ["READER-1", "fde-3"]):
            with self.subTest(control=fixers):
                st, why, _ = self.run_one("reader-1", fixers)
                cleared(self, st, why)
        st, why, _ = self.run_one("reader-1", [])
        self.assertIsNone(why)
        self.assertEqual((view(st)["read"]["carried_from"], view(st)["stage"], view(st)["blocked_by"]), (H1[:8], 5, None))

    def test_missing_vs_missing_is_not_equal(self):
        for reader in ("", None, MISSING):
            for fixers in ([""], [None], ["", "fde-3"]):
                with self.subTest(read=reader, fixers=fixers):
                    kept(self, *self.run_one(reader, fixers), head=H2)
        self.controls()

    def test_blank_vs_blank_is_not_equal(self):
        for reader, fixers in ((" ", [" "]), (" ", ["\t\n"]), ("\t", ["\u00a0", "fde-3"]), ("\u00a0", ["  "])):
            with self.subTest(read=reader, fixers=fixers):
                kept(self, *self.run_one(reader, fixers), head=H2)
        self.controls()

    def test_a_no_reader_read_clears_nothing(self):
        for reader in ("", " ", None, MISSING):
            for fixers, fixed_by in (([], " "), ([None], "\t"), ([" "], "fde-7"), (["fde-7"], None)):
                with self.subTest(read=reader, fixers=fixers, fixed_by=fixed_by):
                    st, why, before = self.run_one(reader, fixers, fixed_by)
                    kept(self, st, why, before, head=H2)
                    self.assertEqual(view(st)["read"]["carried_from"], H1[:8])


AUTHOR_OWN = "the author cannot approve their own ticket"


def stamped(author, reviewer, reader="reader-1", stage=1):
    """XT(stage) as an old log, its author and its reviewer (and, from stage 5, its reader) given other values; replayed (fold=True)."""
    log = sub(sub(XT(stage).log, "CREATED", author_actor=author), "REVIEW_APPROVE", actor=reviewer)
    if stage >= 5:
        log = sub(log, "READ_APPROVE", actor=reader)
    return fold(log)


class ReviewApproveNoName(unittest.TestCase):
    """(b) at REVIEW_APPROVE (core.mjs:606 on b6682c5, `e.actor === s.author_actor` in a replay too): a reviewer who is missing or blank is
    not an author who is missing or blank, so the stamp is not refused as the author's own. Controls: pm-1 stamping the ticket of pm-1 is
    refused; fde-2 stamping it is not. REVIEW_APPROVE touches no read: the third test is a whole old log whose author, reviewer and reader have
    no name; nothing is refused as anyone's own and the read by nobody counts for nobody."""

    def controls(self):
        st, why = stamped("pm-1", "pm-1")
        self.assertEqual(why, AUTHOR_OWN)
        st, why = stamped("pm-1", "fde-2")
        self.assertIsNone(why)
        self.assertEqual(view(st)["stage"], XT(1).stage)

    def stamps(self, author, reviewer):
        st, why = stamped(author, reviewer)
        self.assertIsNone(why)
        self.assertEqual((view(st)["stage"], view(st)["lint"]["review_actor"]), (XT(1).stage, reviewer))

    def test_missing_vs_missing_is_not_equal(self):
        for author in ("", None, MISSING):
            with self.subTest(author=author, reviewer=""):
                self.stamps(author, "")
        self.controls()

    def test_blank_vs_blank_is_not_equal(self):
        for author, reviewer in ((" ", " "), ("\t", "  "), ("\u00a0", " "), ("", " "), (" ", "")):
            with self.subTest(author=author, reviewer=reviewer):
                self.stamps(author, reviewer)
        self.controls()

    def test_a_no_reader_read_clears_nothing(self):
        for author, reviewer, reader in (("", "", ""), (" ", " ", ""), (None, "", ""), ("", " ", ""), (MISSING, "\t", "")):
            with self.subTest(author=author, reviewer=reviewer, reader=reader):
                st, why = stamped(author, reviewer, reader, stage=6)
                FoldedReadWithNoReader.nobody(self, st, why)
                self.assertIsNone(why)
        st, why = stamped("pm-1", "fde-2", "reader-1", stage=6)
        FoldedReadWithNoReader.ready(self, st, why)


class FoldedReadBlank(unittest.TestCase):
    """(a) at the replay checks of read() (core.mjs:1321, :1324 on b6682c5): a read by a missing or blank reader is not the read of a blank
    builder or fixer; it folds and counts for nobody. (A blank reader beside a blank builder or author is refused in a replay by the entry test
    READER_IS_AUTHOR, machine.mjs:15, outside the four places: not tested here.)"""

    def test_a_missing_or_blank_read_beside_a_blank_builder_or_fixer(self):
        for builder in (" ", "\t\n", "\u00a0"):
            with self.subTest(read="", builder=builder):
                st, why = fold(sub(sub(XT(6).log, "BUILDER_ASSIGNED", builder=builder), "READ_APPROVE", actor=""))
                self.assertIsNone(why)
                FoldedReadWithNoReader.nobody(self, st, why)
        for reader, fixers in ((" ", ["  "]), ("\t", [" ", "fde-3"]), (" ", [""]), ("", ["\u00a0"])):
            with self.subTest(read=reader, fixers=fixers):
                t = XT(4)
                row(t)["fixers"] = fixers
                st, why = fold(sub(after_read(t), "READ_APPROVE", actor=reader), t._st)
                self.assertIsNone(why)
                FoldedReadWithNoReader.nobody(self, st, why)


if __name__ == "__main__":
    unittest.main()
