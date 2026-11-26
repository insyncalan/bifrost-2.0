"""PLAN 2.11, the follow-up check for a 1-of-1 PR that names a follow-up id. Co-build tests, Lang, head b83ebb3, 26-11. Author: not the builder.
Follows test_lang_2_11_p0_1of1_26_11.py (md5 40314284cc47086c15947db7b661f926), which stays as it is; same c01-c06, c07 now ASSERTS (Jarvis 11:20), c08-c11 added.

RULING, quoted verbatim (Jarvis, 2.11, 26-11 10:57, WO-M23218):
"YES, checked. Any PR on a P0 row that names a follow-up id is checked the same way, whether it is part x-of-y or 1-of-1: if the
follow-up lacks priority:p0 -> the same refusal words ('REFUSED: follow-up row <F> of P0 row <N> is not P0 (label priority:p0): <rule>');
if the follow-up cannot be read -> pass with the NOT CHECKED marker (option B, as ruled). Reason: a named follow-up on a P0 is unfinished
P0 work, however the PR counts its parts. Pin it with a test (1-of-1 + non-P0 follow-up -> refused; 1-of-1 + P0 follow-up -> pass); the
surviving mutant then dies. R4: new test, no existing assert moves."

RULING, quoted verbatim (Jarvis, 26-11 11:20, WO-M23264):
"(b) ALL 2.11 follow-up checks: my 10:57 says 'checked like x-of-y', so a 1-of-1 P0 gets the same checks as x-of-y (label p0, stage-0, release 1.3;
a P0 follow-up with no release is refused); unreadable follow-up -> NOT CHECKED marker. Your fix y > 1 -> y >= 1 is the right shape. (a) YES, Hawkeye's
test_2_11_labels_26_11.py:229-232 'part 1 of 1' assert moves to expect the NOT CHECKED marker, BUT ... Romanoff signs that one assert move first ...;
then the fix, your new test (md5 40314284) and that assert land in ONE change. No other assert moves."

CONDITION of Romanoff's signature of the R4 move (Jarvis 11:20, WO-M23267, as relayed): "add or keep a control where a 1-of-1 with a READABLE p0
follow-up row gives NO marker (so the fix cannot flag everything)" -> c11.

The refusal <rule> words for stage and release are the head's existing x-of-y words (bifrost/ledger.py _follow_up_p0 at b83ebb3, pinned for x-of-y by
test_2_11_labels_26_11.py test_a_follow_up_past_stage_0_is_refused / test_a_follow_up_of_another_release_is_refused):
  "a 'Part of' merge needs its follow-up at stage 0; row <F> is at stage <s>"
  "a 'Part of' merge needs its follow-up in release 1.3; row <F> has no release" / "... row <F> has release <r>"
The NOT CHECKED words are the head's (as asserted for x-of-y at test_2_11_labels_26_11.py:225):
  "NOT CHECKED: follow-up row <F> of row <N> is not in the ledger: its P0 (label priority:p0), stage 0 and release 1.3 are not checked"

What this file asserts (PARTS_SET x=1, y=1, follow_up_id named):
  c01 follow-up without priority:p0 (['bug'], [], never looked at, ['PRIORITY:P1']) -> MERGED refused, the 09:21 (e) words, one line; nothing merged, no event on R.
  c02 the refusal line is the one kept in `rejected` (AS BUILT, as b06 of 11d).
  c03 <F> and <N> in the words: row 1500, follow-up 1604 (09:21 (e)).
  c04 follow-up with priority:p0 (any case, 08:38) -> MERGED accepted, merged [3001], no `not_checked`.
  c05 follow-up with no row in the ledger -> MERGED accepted, merged [3001], one NOT CHECKED line naming <F> and <N> (09:34 Q2 = B; as b20 of 11d).
  c06 control: 1-of-1 with no follow-up id -> merged, no `not_checked` (as b12/b21 of 11d).
  c07 RULING 11:20: P0 follow-up with no release -> refused, the words with the head's 'no release' rule; nothing merged, no event on R.
  c08 RULING 11:20 (stage-0): P0 follow-up at stage 1 -> refused, the words with the head's stage rule.
  c09 RULING 11:20 (release 1.3): P0 follow-up in release 1.4 / 1.30 / none -> refused, the words with the head's release rule; 1.3.6 merges (as the x-of-y test).
  c10 RULING 11:20 (unreadable -> NOT CHECKED): the answer's line is exactly the head's x-of-y NOT CHECKED line, for F-9 of R.
  c11 Romanoff's condition: follow-up row readable, priority:p0, stage 0, release 1.3 -> merged [3001], the answer has NO `not_checked` key and no
      'NOT CHECKED' text anywhere in it.

Run: BIFROST_BUILD=<tree>/build python3 -m unittest -v test_lang_2_11_p0_1of1_26_11b
"""
import os
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent).resolve()   # default: the folder above tests/ (run_tests.py sets no BIFROST_BUILD)
sys.path[:0] = [str(BUILD / "tests"), str(BUILD)]
from xhelpers import XE  # noqa: E402
from bifrost import db, ledger, readapi  # noqa: E402

REQ = ("Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards")
LATE = "Scan"
POINTS = ["AP1", "AP2"]
T0 = 1_700_000_000
P0 = "priority:p0"
RECORD = []            # lines printed at the end (what the refusal / NOT CHECKED lines were)
# RULING 09:21 (e), the words, kept by 10:57; <F> = the follow-up, <N> = the row whose MERGED is refused
WORDS_RE = r"REFUSED: follow-up row {f} of P0 row {n} is not P0 \(label priority:p0\): \S[^\n]*"


def sha(n):
    return f"{n:08x}" * 5


def tearDownModule():
    for line in RECORD:
        print("RECORD", line)
    # XE is not closed here: it is the shared engine of tests/xhelpers.py, and XEngine.close() (xengine.py:147-155) leaves _p set,
    # so the next test module of a run_tests.py run would write to a closed pipe (ValueError: I/O operation on closed file).


class Db:
    def __init__(self):
        self.con, self.n = db.migrate(db.connect()), 0

    def send(self, t, by, kind, **kw):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": t, "event": dict(kind=kind, **kw), "signed_by": by, "order_ref": f"o{self.n}", "ts": T0 + 60 * self.n}, XE)
        return None if r["status"] == "accepted" else r.get("reason", r["status"])

    def submit(self, t, by, event):
        """ledger.submit's whole answer (for `not_checked`)."""
        self.n += 1
        return ledger.submit(self.con, {"ticket": t, "event": event, "signed_by": by, "order_ref": f"o{self.n}", "ts": T0 + 60 * self.n}, XE)

    def brief(self, t):
        return readapi.ticket(self.con, t) or {}

    def look(self, t, labels):
        r = self.send(t, "CI", "ISSUE_OBSERVED", state="open", seen_ts=T0 + 60 * self.n, labels=list(labels))
        assert r is None, ("the look was refused", r)

    def events(self, t):
        return self.con.execute("SELECT COUNT(*) FROM events WHERE ticket = ?", (t,)).fetchone()[0]

    def follow(self, t="F-1", labels=(P0,), release="1.3", stage=0):
        """The follow-up ticket: created (stage 0), release set, looked at with `labels` (None = never looked at); stage 1 as the x-of-y test makes it."""
        assert self.send(t, "Head", "CREATED", hash="f1", points=["AP2"], author_actor="pm-1") is None
        if release:
            assert self.send(t, "Head", "RELEASE_SET", release=release) is None
        if labels is not None:
            self.look(t, labels)
        if stage >= 1:
            assert self.send(t, "FDE", "REVIEW_APPROVE", hash="f1", actor="fde-2", lint_ok=True) is None
            assert self.send(t, "Product Manager", "READY_SIGNED", hash="f1") is None
        return t

    def stage(self, t):
        return (readapi.ticket(self.con, t) or {}).get("stage")


class Row:
    """Row R on a Db: heads sha(1), sha(2)..., PRs 3001, 3002..."""

    def __init__(self, d, t="R", y=1, x=1, follow="F-1"):
        self.d, self.t, self.k, self.pr, self.head = d, t, 0, 3000, None
        for by, k, kw in (("Head", "CREATED", dict(hash="v1", points=list(POINTS), author_actor="pm-1")), ("FDE", "REVIEW_APPROVE", dict(hash="v1", actor="fde-2", lint_ok=True)),
                          ("Product Manager", "READY_SIGNED", dict(hash="v1")), ("Head", "BUILDER_ASSIGNED", dict(builder="fde-9", points_hash="v1"))):
            assert self.send(by, k, **kw) is None, k
        self.set_reason = self.set(x, y, follow) if y else None

    def send(self, by, kind, **kw):
        return self.d.send(self.t, by, kind, **kw)

    def set(self, x, y, follow="F-1"):
        return self.send("Head", "PARTS_SET", x=x, y=y, follow_up_id=follow)

    def open(self, size=40, **kw):
        self.k += 1
        self.pr += 1
        self.head = sha(self.k)
        return self.send("CI", "PR_OPENED", pr=self.pr, head=self.head, size=size, **kw)

    def give(self):
        h, k = self.head, dict(pr=self.pr)
        for by, kind, kw in (("FDE", "MAP_DRAFTED", dict(points={a: "Covered" for a in POINTS}, pr=self.pr, head=h)), ("CI", "CI_SCAN_GREEN", dict(head=h, **k)),
                             *(("CI", "CHECK_GREEN", dict(name=n, head=h, **k)) for n in REQ),
                             ("FDE", "READ_APPROVE", dict(head=h, actor="reader-1", points=list(POINTS), **k)), ("CI", "CHECK_GREEN", dict(name=LATE, head=h, **k)),
                             ("CI", "MERGE_STATE", dict(state="clean", pr=self.pr, head=h))):
            r = self.send(by, kind, **kw)
            assert r is None, (kind, r)

    def ready(self):
        self.open()
        self.give()
        return self

    def merged_event(self):
        return dict(kind="MERGED", head=self.head, merge_sha="m" * 40, pr=self.pr)

    def merge(self):
        return self.send("Head", "MERGED", head=self.head, merge_sha="m" * 40, pr=self.pr)

    def submit_merge(self):
        return self.d.submit(self.t, "Head", self.merged_event())

    def brief(self):
        return self.d.brief(self.t)

    def merged(self):
        p = (self.brief().get("evidence") or {}).get("parts")
        return None if p is None else [m["pr"] for m in p.get("merged", [])]


def one_of_one(labels, follow="F-1", t="R", **kw):
    """Follow-up `follow` looked at with `labels` (no row at all when labels == 'absent'); R: PARTS_SET 1 of 1 naming it, ready to merge."""
    d = Db()
    if labels != "absent":
        d.follow(t=follow, labels=labels, **kw)
    r = Row(d, t=t, y=1, follow=follow)
    assert r.set_reason is None, ("PARTS_SET 1 of 1 naming a follow-up was refused", r.set_reason)
    r.ready()
    return d, r


class P0OneOfOne(unittest.TestCase):
    def assertWords(self, why, n="R", f="F-1"):
        self.assertIsNotNone(why, "the merge was not refused")
        self.assertNotIn("\n", why, "the refusal is more than one line")
        self.assertRegex(why, "^" + WORDS_RE.format(f=re.escape(f), n=re.escape(n)) + "$")

    def assertRefusedWith(self, d, r, rule, n="R", f="F-1"):
        """Refused with the 09:21 (e) words and the head's x-of-y <rule>, exactly; nothing merged; no event written on R."""
        before = d.events(n)
        why = r.merge()
        self.assertWords(why, n=n, f=f)
        self.assertEqual(why, f"REFUSED: follow-up row {f} of P0 row {n} is not P0 (label priority:p0): {rule}")
        self.assertEqual((r.merged(), d.events(n)), ([], before))

    # ---------- the 10:57 ruling: 1-of-1 + non-P0 follow-up -> refused
    def test_c01_1_of_1_non_p0_follow_up_refused_with_the_words(self):
        """RULING 10:57 '1-of-1 + non-P0 follow-up -> refused', 'the same refusal words': no P0 label ([bug], [], never looked at, as b05/b07 of 11d):
        the words, one line; nothing merged; no event written on R."""
        for labels in (["bug"], [], None, ["PRIORITY:P1"]):
            with self.subTest(labels=labels):
                d, r = one_of_one(labels)
                before = d.events("R")
                why = r.merge()
                RECORD.append(f"c01 labels {labels!r}: the refusal line: {why!r}")
                self.assertWords(why)
                self.assertEqual((r.merged(), d.events("R")), ([], before))

    def test_c02_the_line_is_kept_in_rejected(self):
        """AS BUILT (ledger.submit keeps a refused event in `rejected` with its reason, b06 of 11d): for 1-of-1 the ruled line is kept."""
        d, r = one_of_one(["bug"])
        why = r.merge()
        row = d.con.execute("SELECT reason FROM rejected WHERE ticket = 'R' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertWords(why)
        self.assertIsNotNone(row)
        self.assertEqual(row[0], why)

    def test_c03_the_row_in_the_words_is_the_row_refused(self):
        """RULING 09:21 (e), kept by 10:57: <F> is the follow-up, <N> the row refused: 1-of-1 row 1500 naming 1604 (['bug'])."""
        d, r = one_of_one(["bug"], follow="1604", t="1500")
        self.assertWords(r.merge(), n="1500", f="1604")

    # ---------- the 10:57 ruling: 1-of-1 + P0 follow-up -> pass
    def test_c04_1_of_1_p0_follow_up_merges(self):
        """RULING 10:57 '1-of-1 + P0 follow-up -> pass' + RULING 08:38 (any case): merged [3001], accepted with no `not_checked`."""
        for labels in ([P0], ["Priority:P0"], ["bug", "PRIORITY:P0"]):
            with self.subTest(labels=labels):
                d, r = one_of_one(labels)
                ans = r.submit_merge()
                self.assertEqual((ans["status"], ans.get("reason"), ans.get("not_checked")), ("accepted", None, None))
                self.assertEqual(r.merged(), [3001])

    # ---------- the 10:57 ruling: the follow-up cannot be read -> pass with NOT CHECKED (option B)
    def test_c05_1_of_1_unknown_follow_up_merges_not_checked(self):
        """RULING 10:57 'if the follow-up cannot be read -> pass with the NOT CHECKED marker (option B, as ruled)'; RULING 09:34 Q2 = B:
        1-of-1 naming F-9, which has no row in the ledger: accepted, merged [3001], one NOT CHECKED line naming F-9 and row R (as b20 of 11d)."""
        d, r = one_of_one("absent", follow="F-9")
        self.assertIsNone(d.con.execute("SELECT 1 FROM tickets WHERE ticket = 'F-9'").fetchone(), "F-9 has a row")
        ans = r.submit_merge()
        self.assertEqual(ans["status"], "accepted", f"the P0 check refused an unknown follow-up id: {ans.get('reason')!r}")
        self.assertEqual(r.merged(), [3001])
        line = ans.get("not_checked")
        RECORD.append(f"c05 the NOT CHECKED line: {line!r}")
        self.assertIsInstance(line, str, f"a silent pass: the answer has no NOT CHECKED line: {ans!r}")
        self.assertNotIn("\n", line)
        self.assertIn("NOT CHECKED", line)
        self.assertRegex(line, r"\bF-9\b")
        self.assertRegex(line, r"\brow R\b")
        self.assertIn("priority:p0", line)

    # ---------- what must stay
    def test_c06_1_of_1_with_no_follow_up_id_is_not_checked_at_all(self):
        """RULING 10:57 ('a PR that names a follow-up id') + AS BUILT (b12, b21 of 11d): 1 of 1 with no follow-up id merges, no `not_checked`."""
        d = Db()
        r = Row(d, y=1, follow=None)
        self.assertIsNone(r.set_reason)
        r.ready()
        ans = r.submit_merge()
        self.assertEqual((ans["status"], ans.get("not_checked")), ("accepted", None))
        self.assertEqual(r.merged(), [3001])

    # ---------- the 11:20 ruling: ALL 2.11 follow-up checks for 1-of-1, the head's x-of-y words
    def test_c07_p0_follow_up_without_release_refused(self):
        """RULING 11:20 'a P0 follow-up with no release is refused': 1-of-1 naming F-1 [P0], stage 0, no release -> the words, the head's 'no release' rule."""
        d, r = one_of_one([P0], release=None)
        self.assertRefusedWith(d, r, "a 'Part of' merge needs its follow-up in release 1.3; row F-1 has no release")

    def test_c08_p0_follow_up_not_at_stage_0_refused(self):
        """RULING 11:20 'the same checks as x-of-y (... stage-0 ...)': 1-of-1 naming F-1 [P0], release 1.3, at stage 1 -> the head's stage rule."""
        d, r = one_of_one([P0], stage=1)
        self.assertEqual(d.stage("F-1"), 1)
        self.assertRefusedWith(d, r, "a 'Part of' merge needs its follow-up at stage 0; row F-1 is at stage 1")

    def test_c09_p0_follow_up_release_not_1_3_refused(self):
        """RULING 11:20 'the same checks as x-of-y (... release 1.3)': 1-of-1 naming F-1 [P0], stage 0, release 1.4 / 1.30 / none -> the head's release rule;
        1.3.6 (the 1.3 group, as test_a_release_of_the_1_3_group_is_v1_3) merges."""
        for rel in ("1.4", "1.30", "none"):
            with self.subTest(release=rel):
                d, r = one_of_one([P0], release=rel)
                self.assertRefusedWith(d, r, f"a 'Part of' merge needs its follow-up in release 1.3; row F-1 has release {rel}")
        d, r = one_of_one([P0], release="1.3.6")
        ans = r.submit_merge()
        self.assertEqual((ans["status"], ans.get("not_checked")), ("accepted", None))
        self.assertEqual(r.merged(), [3001])

    def test_c10_unreadable_follow_up_has_the_head_not_checked_line(self):
        """RULING 11:20 'unreadable follow-up -> NOT CHECKED marker': 1-of-1 naming F-9 (no row) -> accepted, merged [3001], `not_checked` is exactly the
        head's x-of-y line (test_2_11_labels_26_11.py:225 words, for F-9 of R)."""
        d, r = one_of_one("absent", follow="F-9")
        ans = r.submit_merge()
        self.assertEqual((ans["status"], r.merged()), ("accepted", [3001]))
        self.assertEqual(ans.get("not_checked"), "NOT CHECKED: follow-up row F-9 of row R is not in the ledger: its P0 (label priority:p0), stage 0 and release 1.3 are not checked")

    # ---------- Romanoff's condition (WO-M23267): the fix cannot flag everything
    def test_c11_control_readable_p0_follow_up_gives_no_marker(self):
        """CONDITION (Romanoff, 11:20 R4 move): 1-of-1, follow-up row F-1 readable, labelled priority:p0, at stage 0, release 1.3 -> merges, and the answer
        has NO `not_checked` key and no 'NOT CHECKED' text anywhere."""
        d, r = one_of_one([P0], release="1.3")
        self.assertEqual(d.stage("F-1"), 0)
        self.assertIsNotNone(d.con.execute("SELECT 1 FROM tickets WHERE ticket = 'F-1'").fetchone(), "F-1 has no row")
        ans = r.submit_merge()
        self.assertEqual((ans["status"], ans.get("reason")), ("accepted", None))
        self.assertNotIn("not_checked", ans)
        self.assertNotIn("NOT CHECKED", repr(ans))
        self.assertEqual(r.merged(), [3001])

if __name__ == "__main__":
    unittest.main()
