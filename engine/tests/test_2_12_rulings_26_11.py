"""Plan box 2.12, the Head's rulings (Wanda 26-11 08:05, WO-M22746, box owner; the title form stays PROVISIONAL, ALAN) on Lang's cb-2-12-v3,
landed WITHOUT Q1 (Wanda 26-11 08:48, WO-M22804: Q1 is its own change after Lang moves his three files):
F4: the words after ': ' are tested with SAYS; invisible-only and '-' are refused. Q1 NOT here: a live MERGED with no title on a y>1 row is accepted
as today (pinned in NoTitleUntilQ1, a LIMIT; Q1 replaces that class). Q3: y=1 and no-parts rows stay unchecked (the single-PR form waits on the
Human's sign-off). Q4: <id> must equal the row id (the ledger checks it: the machine does not know the row's name).
Q5: x=0 is refused. Q6: leading zeros are accepted as numbers. Q7: the form is 'Row <id> part <x> of <y>: <what>' (MERGE_ARGOS.json says it so).
Also the tests that kill the mutants O1-O5 of the read of cb-2-12-v3 (agents-26-11/rd-2-12): x compared as a number, a two-digit x, the exact
refusal words per reason, the single space after the colon, y=1 unchecked. Lang's tests/test_box_2_12_title_26_11.py is not edited."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, POINTS, XE, XT  # noqa: E402
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402

FORM = "Row <id> part <x> of <y>: <what>"
NOT_FORM = "merge refused: the PR title is not '%s' (%%s)" % FORM
SAYS_NOTHING = "merge refused: the PR title says nothing after the colon: <what> needs a letter or a digit that shows (%s)"


def js(t):
    """The title as the refusal shows it (JSON.stringify of a plain string)."""
    return json.dumps(t, ensure_ascii=False)


def row_at_merge(y=2, x=1, title_at_open=None, parts=True):
    """A row (part x of y, or no PARTS_SET) at stage 5 with every piece of merge evidence on H1, PR 2100."""
    t = XT(2)
    if parts:
        t.do("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T-next"})
    ev = {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 40}
    if title_at_open is not None:
        ev["title"] = title_at_open
    t.do("CI", ev)
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
    t.green(H1)
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    assert t.stage == 5, t.s.get("blocked_by")
    return t


def merged(title=None, absent=False):
    ev = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
    if not absent:
        ev["title"] = title
    return ev


def fold(log):
    st = None
    for by, ev, ts in log:
        st = XE.decide(st, by, ev, ts, fold=True)
    return view(st)


class Gate(unittest.TestCase):
    def refused(self, title, words, y=2, absent=False):
        t = row_at_merge(y)
        self.assertEqual(t.refused("Head", merged(title, absent)), words)
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.s["parts"]["merged"], [])

    def merges(self, title, y=2, parts=True, absent=False):
        t = row_at_merge(y, parts=parts)
        self.assertIsNone(t.refused("Head", merged(title, absent)))
        if parts:
            self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2100])
        else:
            self.assertEqual(t.stage, 6)
        return t


class F4WhatSaysSomething(Gate):
    """F4: the words after ': ' have a letter or a digit that shows (SAYS, core.mjs:45); pinned."""

    def test_invisible_only_and_dash_refused(self):
        for what in ("-", "​", "⁠", "​​", "ㅤ", "­", "- -", "#", "​-"):
            title = "Row 9 part 1 of 2: " + what
            with self.subTest(what=what):
                self.refused(title, SAYS_NOTHING % js(title))

    def test_a_letter_or_a_digit_merges(self):
        for what in ("x", "2", "Ä", "日本", "-a", "​first half"):
            with self.subTest(what=what):
                self.merges("Row 9 part 1 of 2: " + what)


class NoTitleUntilQ1(Gate):
    """Without Q1 (Wanda 26-11 08:48): a live MERGED that names no title is not checked and merges, as today (LIMIT, pinned; Q1 replaces this class).
    A title that is there is checked whole, null too (Q7). The title checked is the one MERGED names: PR_OPENED's is not kept or read."""

    def test_limit_no_title_merges_live_until_q1(self):
        self.merges(None, absent=True)

    def test_null_title_refused_as_not_the_form(self):
        self.refused(None, NOT_FORM % "null")

    def test_old_log_with_no_title_folds_unchanged(self):
        t = row_at_merge()
        log = t.log + [("Head", merged(absent=True), t.ts + 60)]
        got, want = fold(log), fold(t.log + [("Head", merged("Row 9 part 1 of 2: a"), t.ts + 60)])
        self.assertEqual(got["stage"], 5)
        self.assertEqual([p["pr"] for p in got["parts"]["merged"]], [2100])
        self.assertEqual(got["parts"], want["parts"])

    def test_limit_the_title_checked_is_the_one_merged_names(self):
        # LIMIT: PR_OPENED's title is not kept or read; a bad one there does not stop a good MERGED, a good one there does not excuse a bad MERGED
        t = row_at_merge(title_at_open="nonsense")
        self.assertIsNone(t.refused("Head", merged("Row 9 part 1 of 2: a")))
        t = row_at_merge(title_at_open="Row 9 part 1 of 2: a")
        self.assertEqual(t.refused("Head", merged("nonsense")), NOT_FORM % js("nonsense"))


class Q3SinglePrUnchecked(Gate):
    """Q3: a y=1 row and a row with no PARTS_SET are not checked (the single-PR form waits on the Human's sign-off); pinned. Kills O4."""

    def test_y1_row_merges_whatever_its_title(self):
        for title, absent in (("Row 9: one PR", False), ("nonsense", False), (None, True), ("Row 9 part 1 of 2: x", False)):
            with self.subTest(title=title, absent=absent):
                t = row_at_merge(1)
                self.assertIsNone(t.refused("Head", merged(title, absent)))
                self.assertEqual(t.stage, 6)

    def test_no_parts_row_merges_whatever_its_title(self):
        for title, absent in (("Row 9: one PR", False), ("nonsense", False), (None, True)):
            with self.subTest(title=title, absent=absent):
                self.merges(title, parts=False, absent=absent)


class Q5PartZero(Gate):
    """Q5: x=0 is refused (PARTS_SET refuses it too, core.mjs:835)."""

    def test_x0_refused(self):
        self.refused("Row 9 part 0 of 2: x", "merge refused: the PR title says part 0 of 2: parts count from 1")

    def test_x00_refused_as_a_number(self):
        self.refused("Row 9 part 00 of 2: x", "merge refused: the PR title says part 00 of 2: parts count from 1")


class Q6LeadingZeros(Gate):
    """Q6: leading zeros are numbers: 01 is 1, 02 is 2; pinned."""

    def test_leading_zeros_merge(self):
        for title in ("Row 9 part 01 of 2: x", "Row 9 part 1 of 02: x", "Row 09 part 001 of 0002: x"):
            with self.subTest(title=title):
                self.merges(title)

    def test_leading_zeros_still_compared_as_numbers(self):
        self.refused("Row 9 part 03 of 02: x", "merge refused: the PR title says part 03 of 02: x is more than y")
        self.refused("Row 9 part 1 of 03: x", "merge refused: the PR title says 03 parts, the Ledger row has 2")


class Q7TheForm(Gate):
    """Q7: the form is 'Row <id> part <x> of <y>: <what>'; the refusal and MERGE_ARGOS.json say it so."""

    def test_refusal_names_the_form(self):
        for title in ("Part 1/2 of row 9 - first half", "Row 9 part 1 of 2 first half", "Row 9 part 1 of 2:", "xRow 9 part 1 of 2: x"):
            with self.subTest(title=title):
                self.refused(title, NOT_FORM % js(title))

    def test_non_string_refused_with_the_form(self):
        self.refused(5, NOT_FORM % "5")
        self.refused(["Row 9 part 1 of 2: x"], NOT_FORM % '["Row 9 part 1 of 2: x"]')

    def test_old_log_with_a_title_out_of_the_form_folds(self):
        # at the door only: an old log's MERGED whose title is not the form, says nothing, or says part 0, folds as a merge (kills M7)
        for title in ("nonsense", "Row 9 part 1 of 2: -", "Row 9 part 0 of 2: x"):
            with self.subTest(title=title):
                t = row_at_merge()
                got = fold(t.log + [("Head", merged(title), t.ts + 60)])
                self.assertEqual([p["pr"] for p in got["parts"]["merged"]], [2100])

    def test_merge_argos_names_the_form(self):
        rs = json.loads((Path(__file__).resolve().parent.parent / "rulesets" / "MERGE_ARGOS.json").read_text())
        self.assertIn("title '%s'" % FORM, rs["approves"])


class O1NumericX(Gate):
    """Kills O1 (x compared as text)."""

    def test_part_10_of_2_refused(self):
        self.refused("Row 9 part 10 of 2: x", "merge refused: the PR title says part 10 of 2: x is more than y")

    def test_part_2_of_10_merges_on_a_10_part_row(self):
        t = row_at_merge(10, x=2)
        self.assertIsNone(t.refused("Head", merged("Row 9 part 2 of 10: x")))


class O2ExactWords(Gate):
    """Kills O2 (the reasons swapped): each reason in its own words."""

    def test_x_more_than_y(self):
        self.refused("Row 9 part 3 of 2: x", "merge refused: the PR title says part 3 of 2: x is more than y")

    def test_y_not_the_ledger_count(self):
        self.refused("Row 9 part 1 of 3: x", "merge refused: the PR title says 3 parts, the Ledger row has 2")
        self.refused("Row 9 part 1 of 1: x", "merge refused: the PR title says 1 parts, the Ledger row has 2")


class O3OneSpace(Gate):
    """Kills O3: one space after the colon, as the form has it (two are not the form); pinned."""

    def test_two_spaces_refused(self):
        for title in ("Row 9 part 1 of 2:  x", "Row 9 part 1 of 2:\tx", "Row 9 part 1 of 2:x"):
            with self.subTest(title=title):
                self.refused(title, NOT_FORM % js(title))


class O5TwoDigitX(Gate):
    """Kills O5 (x limited to one digit)."""

    def test_part_10_of_12_merges(self):
        t = row_at_merge(12, x=10)
        self.assertIsNone(t.refused("Head", merged("Row 9 part 10 of 12: x")))
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2100])


class Q4RowId(unittest.TestCase):
    """Q4: <id> is the row's id. The ledger checks it (ledger.submit), as it checks EVIDENCE_READ's row: the machine does not know the row's name.
    Numbers as numbers (Q6): 'Row 09' is row 9. A row whose id is not a number cannot be named so and is refused."""

    def ledger_row(self, ticket, y=2):
        t = row_at_merge(y)
        con = db.migrate(db.connect())
        for i, (by, ev, ts) in enumerate(t.log):
            r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": "o%d" % i, "ts": ts}, XE)
            self.assertEqual(r["status"], "accepted", r)
        return con, t.ts

    def merge(self, ticket, title, y=2):
        con, ts = self.ledger_row(ticket, y)
        r = ledger.submit(con, {"ticket": ticket, "event": merged(title), "signed_by": "Head", "order_ref": "m", "ts": ts + 60}, XE)
        return con, r

    def test_own_row_id_merges(self):
        for ticket, title in (("9", "Row 9 part 1 of 2: x"), ("74", "Row 74 part 1 of 2: x"), ("1234", "Row 1234 part 1 of 2: x"), ("9", "Row 09 part 1 of 2: x"), ("09", "Row 9 part 1 of 2: x")):
            with self.subTest(ticket=ticket, title=title):
                con, r = self.merge(ticket, title)
                self.assertEqual(r["status"], "accepted", r)
                self.assertEqual([p["pr"] for p in view(ledger.load_state(con, ticket))["parts"]["merged"]], [2100])

    def test_another_row_id_refused(self):
        for ticket, title, named in (("9", "Row 74 part 1 of 2: x", "74"), ("74", "Row 9 part 1 of 2: x", "9"), ("9", "Row 0 part 1 of 2: x", "0"), ("9", "Row 90 part 1 of 2: x", "90"),
                                     ("T9", "Row 9 part 1 of 2: x", "9")):
            with self.subTest(ticket=ticket, title=title):
                con, r = self.merge(ticket, title)
                self.assertEqual(r["status"], "rejected", r)
                self.assertEqual(r["reason"], "merge refused: the PR title names row %s, the row is %r" % (named, ticket))
                s = view(ledger.load_state(con, ticket))
                self.assertEqual((s["stage"], s["parts"]["merged"]), (5, []))

    def test_engine_words_come_first(self):
        # a title out of the form, or with x more than y, is refused by the machine with its own words, whatever row it names
        con, r = self.merge("9", "Row 74 part 3 of 2: x")
        self.assertEqual(r["reason"], "merge refused: the PR title says part 3 of 2: x is more than y")

    def test_y1_row_not_checked(self):
        con, r = self.merge("9", "Row 74 part 1 of 1: x", y=1)
        self.assertEqual(r["status"], "accepted", r)

    def test_old_log_with_another_row_id_folds(self):
        con, ts = self.ledger_row("9")
        db.append_event(con, "9", merged("Row 74 part 1 of 2: x"), "Head", "old", ts + 60)
        s = view(ledger.fold_ticket(con, "9", XE))
        self.assertEqual(s["stage"], 5)
        self.assertEqual([p["pr"] for p in s["parts"]["merged"]], [2100])


if __name__ == "__main__":
    unittest.main()
