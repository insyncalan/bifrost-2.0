"""Row 1892: a record signed by a relay login is refused (writer, tool, gate, tower patch text) and an owner or author text splits at & / U+3001 and ',and'; an unclosed '(' ends at the next separator."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import live_gates as lg, read_record as r  # noqa: E402
import read_record_write  # noqa: E402
import test_read_record as trr  # noqa: E402  (its Kvl fake: a recording guard.write, no bucket)

H8 = "a" * 8
NOW = 2100000000
REFUSAL = "REFUSED: '%s' is a relay login, not a reader: a record signed by it is not stored"


def rd(**kw):
    return trr.rd(**kw)


class Writer(unittest.TestCase):
    def test_relay_login_as_reader_is_refused(self):
        for by in ("dume", "insyncalan", "DUME", "InSyncAlan", "ｄｕｍｅ", "du​me", "dum­e"):
            for com in (by, "Poster"):
                new, notes = r.read_record_patch(trr.row(), rd(by=by, commenter=com))
                self.assertIsNone(new, by)
                self.assertEqual(len(notes), 1, notes)
                self.assertTrue(notes[0].startswith("REFUSED: '") and notes[0].endswith("is a relay login, not a reader: a record signed by it is not stored"), notes)
        new, notes = r.read_record_patch(trr.row(), rd(by="dume", commenter="dume"))
        self.assertEqual(notes, [REFUSAL % "dume"])

    def test_person_by_relayed_by_the_relay_account_still_stores(self):
        for com in ("dume", "insyncalan"):
            new, notes = r.read_record_patch(trr.row(), rd(by="Reader", commenter=com))
            self.assertEqual(notes, [])
            self.assertEqual((new["by"], new["commenter"]), ("Reader", com))

    def test_bot_suffixed_relay_login_is_not_stored(self):
        for by in ("dume[bot]", "insyncalan[bot]", "Dume[BOT]"):
            new, notes = r.read_record_patch(trr.row(), rd(by=by, commenter=by))
            self.assertIsNone(new, by)
            self.assertTrue(notes and notes[0].startswith(("REFUSED: ", "NOT CHECKED: ")), notes)

    def test_one_shared_relay_set(self):
        self.assertIs(lg.RELAY_LOGINS, r.RELAY_LOGINS)


class Tool(trr.Cli):
    def test_apply_writes_nothing_for_a_relay_signed_entry(self):
        for login in ("dume", "Reader"):
            k = self.K(trr.row())
            e = self.entry(line="READ 12 aaaaaaaa APPROVE (dume, 1-12)", login=login)
            rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([e])], kvl=k)
            self.assertEqual((rc, len(k.guard.write.calls)), (1, 0), login)
            self.assertIn(REFUSAL % "dume", out)

    # the inherited Cli tests are not rerun here
    for _n in [n for n in dir(trr.Cli) if n.startswith("test_")]:
        locals()[_n] = None


def _gate_row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x"), **kw)


def _facts(**kw):
    f = dict(pr=12, head_sha="a" * 40, merge_state="CLEAN", pr_author="Builder",
             checks=dict(runs=[["Tests passed", "success", 5], ["Scan", "success", 5], ["bifrost-point-map", "success", 5]], statuses=[["argos", "success", 5]]), reads=[])
    f.update(kw)
    return f


class Gate(unittest.TestCase):
    def read(self, rr, **kw):
        o = lg.open_gates(_gate_row(read_record=rr, **kw), _facts(), NOW)
        return o["gates"]["read"], o["basis"]["read"]

    def test_stored_record_by_a_relay_login_does_not_count(self):
        for by in ("dume", "insyncalan", "DUME", "\uff44\uff55\uff4d\uff45", "du\u200bme"):
            v, why = self.read(dict(sha8=H8, head="a" * 40, verdict="APPROVE", by=by, commenter=by, at=100))
            self.assertEqual(v, "not checked", by)
            self.assertEqual(why, "not checked: read_record by %s (a relay login) does not count" % by, by)
        v, _ = self.read(dict(sha8=H8, head="a" * 40, verdict="APPROVE", by="Reader", commenter="dume", at=100))
        self.assertEqual(v, "pass")

    BOTS = ("dume[bot]", "insyncalan[bot]", "Dume[BOT]", "\uff44\uff55\uff4d\uff45[bot]", "du\u200bme[b\u200bot]", "\uff24\uff55\uff4d\uff45\uff3b\uff22\uff2f\uff34\uff3d")

    def test_stored_record_by_a_bot_suffixed_relay_login_does_not_count(self):
        for by in self.BOTS:
            for com in (by, "Reader"):
                v, why = self.read(dict(sha8=H8, head="a" * 40, verdict="APPROVE", by=by, commenter=com, at=100))
                self.assertEqual(v, "not checked", by)
                self.assertEqual(why, "not checked: read_record by %s (a relay login) does not count" % by, by)

    def test_stored_record_by_a_name_that_is_not_a_plain_login_does_not_count(self):
        for by in ("Reader[bot]", "Re ader", "R\u00e9ader"):
            v, why = self.read(dict(sha8=H8, head="a" * 40, verdict="APPROVE", by=by, commenter="Reader", at=100))
            self.assertEqual((v, why), ("not checked", "not checked: read_record by %s is not a plain login: does not count" % by))
        v, why = self.read(dict(sha8=H8, head="a" * 40, verdict="APPROVE", by="Reader", commenter="x[bot]", at=100))
        self.assertEqual(v, "not checked")

    def test_a_changes_record_by_a_relay_or_bot_login_still_blocks(self):
        for by in ("dume", "dume[bot]", "Reader[bot]"):
            v, _ = self.read(dict(sha8=H8, verdict="CHANGES", by=by, commenter=by, at=100))
            self.assertEqual(v, "fail", by)


class Patch(unittest.TestCase):
    BASE, PATCH = ("..", "..", "tower-ref", "ledger_guard.py"), "stage7_read_record.patch"      # PatchCombined: the live-01-12-41a07ef8 fixture and the combined patch

    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        ref = os.path.join(HERE, "..", "..", "tower-ref")
        f = os.path.join(c.tmp, "ledger_guard_rr.py")
        shutil.copy(os.path.join(HERE, *c.BASE), f)
        subprocess.run(["patch", "-s", f, os.path.join(HERE, "..", "..", "tower-patch", c.PATCH)], check=True)
        sys.path.insert(0, ref)
        try:
            spec = importlib.util.spec_from_file_location("ledger_guard_rr", f)
            c.m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c.m)
        finally:
            sys.path.remove(ref)

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def test_rr_counts_refuses_a_relay_by(self):
        rr = lambda **kw: dict(dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100), **kw)
        self.assertTrue(self.m.rr_counts(rr(), "Owner-x", 1000))
        for by in ("dume", "insyncalan", "DUME", "ｄｕｍｅ", "du​me"):
            self.assertFalse(self.m.rr_counts(rr(by=by, commenter=by), "Owner-x", 1000), by)
        self.assertTrue(self.m.rr_counts(rr(commenter="Reader"), "Owner-x", 1000))


    def test_rr_counts_keeps_a_relay_signed_changes(self):
        rr = lambda **kw: dict(dict(sha8=H8, verdict="CHANGES", by="dume", commenter="dume", at=100), **kw)
        for by in ("dume", "insyncalan", "DUME"):
            self.assertTrue(self.m.rr_counts(rr(by=by, commenter=by), "Owner-x", 1000), by)
        self.assertFalse(self.m.rr_counts(rr(verdict="APPROVE"), "Owner-x", 1000))

    def test_rr_counts_a_changes_by_a_non_plain_login_blocks_an_approve_never_counts(self):
        rr = lambda **kw: dict(dict(sha8=H8, verdict="CHANGES", by="dume[bot]", commenter="dume[bot]", at=100), **kw)
        for by in ("dume[bot]", "insyncalan[bot]", "Dume[BOT]", "the dume", "\uff44\uff55\uff4d\uff45[bot]", "du\u200bme[bot]"):
            self.assertTrue(self.m.rr_counts(rr(by=by, commenter=by), "Owner-x", 1000), by)
            self.assertTrue(self.m.rr_counts(rr(by=by, commenter="Poster"), "Owner-x", 1000), by)
            self.assertFalse(self.m.rr_counts(rr(by=by, commenter=by, verdict="APPROVE"), "Owner-x", 1000), by)
            self.assertTrue(self.m.rr_counts(rr(by=by, commenter=by, at=5000), "Owner-x", 1000), by)      # a CHANGES with a future time is a blocker (round 5)
        self.assertFalse(self.m.rr_counts(rr(by="Reader", commenter="Other"), "Owner-x", 1000))      # a person's CHANGES unchanged: by and commenter must be equal
        self.assertTrue(self.m.rr_counts(rr(by="Reader", commenter="Reader"), "Owner-x", 1000))

    def test_a_changes_record_with_no_readable_time_counts_in_the_applied_patch(self):
        for at in (None, 0, -1, "x", float("nan"), 5e12, True):
            for by, com in (("dume", "dume"), ("dume", "Poster"), ("dume[bot]", "dume[bot]"), ("Reader", "Reader")):
                self.assertTrue(self.m.rr_counts(dict(sha8=H8, verdict="CHANGES", by=by, commenter=com, at=at), "Owner-x", 1000), (at, by, com))
            self.assertFalse(self.m.rr_counts(dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=at), "Owner-x", 1000), at)
        self.assertFalse(self.m.rr_counts(dict(sha8=H8, verdict="CHANGES", by="Reader", commenter="Poster", at=None), "Owner-x", 1000))

    def test_rr_counts_a_relay_by_changes_counts_whatever_the_commenter(self):
        rr = lambda **kw: dict(dict(sha8=H8, verdict="CHANGES", by="dume", commenter="Poster", at=100), **kw)
        for by in ("dume", "insyncalan", "DUME", "\uff44\uff55\uff4d\uff45", "du\u200bme"):
            self.assertTrue(self.m.rr_counts(rr(by=by), "Owner-x", 1000), by)
            self.assertFalse(self.m.rr_counts(rr(by=by, verdict="APPROVE"), "Owner-x", 1000), by)
            self.assertTrue(self.m.rr_counts(rr(by=by, at=5000), "Owner-x", 1000), by)      # a CHANGES with a future time is a blocker (round 5)
        self.assertFalse(self.m.rr_counts(rr(by="Reader"), "Owner-x", 1000))

    def test_stage7_gate_with_the_applied_patch_a_non_plain_changes_blocks(self):
        g = self.m
        head = "a" * 40
        gh = dict(pr=7, pr_state="merged", merged_at="t", head_sha=head, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]})
        ks = {"reads": {"by_cid": {}}, "closed_prs": {}}
        def miss(rec, wo):
            old = dict(row=1, stage=6, pr=7, owner="Owner-x", gh_state=gh, read_record=rec)
            return g.stage7_check(old, {"stage": 7}, ks=ks, by="x", now=None, wo=wo, commits={})[1]
        rec = lambda **kw: dict(dict(sha8=H8, verdict="CHANGES", by="dume[bot]", commenter="dume[bot]", at=300), **kw)
        self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss(rec(), [(200, H8, "APPROVE", "reviewer-b")])))
        self.assertEqual(miss(rec(at=100), [(200, H8, "APPROVE", "reviewer-b")]), [])
        self.assertTrue(any("none recorded" in m for m in miss(rec(verdict="APPROVE"), [])))

    def test_patch_relay_names_equal_the_shared_set(self):
        import re
        for name in ("stage7_read_record.patch", "ledger_guard_read_record_and_numbering.patch"):
            with open(os.path.join(HERE, "..", "..", "tower-patch", name)) as fh:
                line = [l for l in fh.read().splitlines() if l.startswith("+") and "by not in (" in l]
            self.assertEqual(len(line), 1, name)
            self.assertEqual(tuple(re.search(r"by not in \(([^)]*)\)", line[0]).group(1).replace('"', "").replace(" ", "").split(",")), r.RELAY_LOGINS, name)


class PatchCombined(Patch):
    """the same tests against the combined patch (row 1878) applied to the live-01-12-41a07ef8 fixture."""
    BASE, PATCH = ("..", "..", "tower-patch", "fixtures", "ledger_guard.live-01-12-41a07ef8.py"), "ledger_guard_read_record_and_numbering.patch"


class Comments(unittest.TestCase):
    """ONE RULE (row 1892): a relay / [bot] / non-plain APPROVE never counts; any CHANGES blocks (comment path and record path)."""
    OLD, NEW = "2033-05-18T03:00:00Z", "2033-05-18T04:00:00Z"

    def c(self, verb, by, login, at, cid):
        return dict(id=cid, user=dict(login=login), body="READ 12 aaaaaaaa %s (%s, x)" % (verb, by), created_at=at)

    def gate(self, reads, rr=None):
        r_ = _gate_row(**(dict(read_record=rr) if rr else {}))
        o = lg.open_gates(r_, _facts(reads=reads), NOW)
        return o["gates"]["read"], o["basis"]["read"]

    NAMES = ("dume", "insyncalan", "DUME", "dume[bot]", "insyncalan[bot]", "Dume[BOT]", "\uff44\uff55\uff4d\uff45[bot]", "du\u200bme[b\u200bot]")

    def test_a_relay_changes_comment_alone_blocks(self):
        for by in self.NAMES:
            for login in ("dume", by):
                self.assertEqual(self.gate([self.c("CHANGES", by, login, self.OLD, 1)])[0], "fail", (by, login))

    def test_a_newer_relay_changes_comment_beats_an_older_person_approve(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        for by in self.NAMES:
            self.assertEqual(self.gate([person, self.c("CHANGES", by, "dume", self.NEW, 2)])[0], "fail", by)
        rec = dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100)
        self.assertEqual(self.gate([self.c("CHANGES", "dume", "dume", self.NEW, 2)], rec)[0], "fail")

    def test_a_relay_changes_record_beats_an_older_person_approve_comment(self):
        person = self.c("APPROVE", "Reader", "Reader", "2020-01-01T00:00:00Z", 1)
        for by in self.NAMES:
            rec = dict(sha8=H8, verdict="CHANGES", by=by, commenter=by, at=1893456000)
            self.assertEqual(self.gate([person], rec)[0], "fail", by)
            self.assertEqual(self.gate([], rec)[0], "fail", by)

    def test_a_relay_account_posting_changes_for_a_person_blocks(self):
        for login in ("dume[bot]", "insyncalan[bot]"):
            self.assertEqual(self.gate([self.c("CHANGES", "Reader", login, self.OLD, 1)])[0], "fail", login)

    def test_a_relay_approve_comment_never_counts(self):
        for by in self.NAMES:
            for login in ("dume", by):
                self.assertEqual(self.gate([self.c("APPROVE", by, login, self.OLD, 1)])[0], "not checked", (by, login))
        self.assertEqual(self.gate([self.c("APPROVE", "Reader", "dume[bot]", self.OLD, 1)])[0], "not checked")

    def test_a_retraction_naming_a_relay_login_cancels_nothing(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        for by in ("dume", "insyncalan", "dume[bot]"):
            ret = dict(id=2, user=dict(login="dume"), body="READ 12 aaaaaaaa RETRACTED (%s, x)" % by, created_at=self.NEW)
            self.assertEqual(self.gate([person, ret])[0], "pass", by)

    def test_equal_time_changes_still_wins(self):
        self.assertEqual(self.gate([self.c("APPROVE", "Reader", "Reader", self.OLD, 1), self.c("CHANGES", "dume", "dume", self.OLD, 2)])[0], "fail")


class NonPersonChanges(unittest.TestCase):
    """F1: ANY CHANGES whose named reader or poster is a relay, [bot] or non-plain name blocks; F2: a CHANGES with no usable time never lets an APPROVE pass."""
    OLD, NEW, c, gate = Comments.OLD, Comments.NEW, Comments.c, Comments.gate

    def test_any_non_person_changes_comment_newer_than_an_approve_blocks(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        cases = [("ci-helper[bot]", "ci-helper[bot]"), ("the dume", "Reader"), ("Reader", "ci-helper[bot]"), ("Reader", "dume[bot]"), ("dume", "dume"), ("Dume[BOT]", "x"), ("Re ader", "Re ader")]
        for by, login in cases:
            self.assertEqual(self.gate([person, self.c("CHANGES", by, login, self.NEW, 2)])[0], "fail", (by, login))
            self.assertEqual(self.gate([self.c("CHANGES", by, login, self.NEW, 2)])[0], "fail", (by, login))
            self.assertEqual(self.gate([person, self.c("CHANGES", by, login, self.OLD, 2)])[0], "fail", (by, login))      # equal time: CHANGES wins
            self.assertEqual(self.gate([self.c("APPROVE", "Reader", "Reader", self.NEW, 1), self.c("CHANGES", by, login, self.OLD, 2)])[0], "pass", (by, login))      # an older CHANGES does not block a newer APPROVE

    def test_a_changes_with_no_usable_time_never_lets_an_approve_pass(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        times = ("not a time", "", None, "2099-01-01T00:00:00Z", "1970-01-01T00:00:00Z")
        for by, login in (("Other", "Other"), ("dume", "dume"), ("ci-helper[bot]", "ci-helper[bot]"), ("Other", "dume[bot]")):
            for t in times:
                v, why = self.gate([person, self.c("CHANGES", by, login, t, 2)])
                self.assertNotEqual(v, "pass", (by, login, t))
                self.assertIn("has no readable time", why) if v == "not checked" else None
        v, why = self.gate([person, self.c("CHANGES", "Other", "Other", "bad", 2)])
        self.assertEqual((v, why), ("not checked", "not checked: READ CHANGES by Other has no readable time: not checked"))
        for by in ("Other", "dume", "ci-helper[bot]"):
            for at in ("bad", None, 0, -5):
                rec = dict(sha8=H8, verdict="CHANGES", by=by, commenter=by, at=at)
                v, _ = self.gate([person], rec)
                self.assertNotEqual(v, "pass", (by, at))

    def test_a_changes_record_with_a_future_time_is_not_checked_and_never_lets_an_approve_pass(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        for by in ("Other", "dume", "dume[bot]"):
            rec = dict(sha8=H8, verdict="CHANGES", by=by, commenter=by, at=4000000000)
            v, why = self.gate([person], rec)
            self.assertEqual(v, "not checked", by)
            self.assertIn("READ CHANGES by %s has no readable time: not checked" % by, why)
            self.assertEqual(self.gate([], rec)[0], "not checked", by)

    def test_a_changes_with_no_time_on_another_head_does_not_matter(self):
        person = self.c("APPROVE", "Reader", "Reader", self.OLD, 1)
        other = dict(id=2, user=dict(login="Other"), body="READ 12 bbbbbbbb CHANGES (Other, x)", created_at="bad")
        self.assertEqual(self.gate([person, other])[0], "pass")


class Split(unittest.TestCase):
    def names(self, t):
        return lg._names(t)

    def test_ampersand_slash_ideographic_comma_and_comma_and_split(self):
        for t in ("Alpha&Beta", "Alpha & Beta", "Alpha/Beta", "Alpha、Beta", "Alpha,and Beta", "Alpha;and Beta", "Alpha&and Beta", "Alpha/and Beta", "Alpha、and Beta", "Alpha,and,Beta"):
            self.assertEqual(self.names(t), {"alpha", "beta"}, t)
            for who in ("Alpha", "Beta"):
                v = lg.open_gates(_gate_row(owner=t), _facts(reads=[dict(id=1, user=dict(login=who), body="READ 12 aaaaaaaa APPROVE (%s, x)" % who, created_at="2033-05-18T03:00:00Z")]), NOW)["gates"]["read"]
                self.assertEqual(v, "not checked", (t, who))
                v = lg.open_gates(_gate_row(), _facts(pr_author=t, reads=[dict(id=1, user=dict(login=who), body="READ 12 aaaaaaaa APPROVE (%s, x)" % who, created_at="2033-05-18T03:00:00Z")]), NOW)["gates"]["read"]
                self.assertEqual(v, "not checked", (t, who))

    def test_unclosed_paren_does_not_swallow_the_next_name(self):
        self.assertEqual(self.names("Alpha (x, Beta"), {"alpha", "beta", "alpha (x"})
        self.assertIn("beta", self.names("Alpha (x; Beta"))
        self.assertIn("beta", self.names("Alpha (x & Beta"))
        self.assertEqual(self.names("Alpha (x, Beta (role)"), {"alpha", "alpha (x", "beta", "beta (role)"})      # a later ')' belongs to the later '('
        self.assertEqual(self.names("Alpha (x, y), Beta"), {"alpha", "alpha (x, y)", "beta"})      # a closed paren still holds its comma

    def test_plain_names_unchanged(self):
        want = {"Alpha": {"alpha"}, "Alpha (role)": {"alpha", "alpha (role)"}, "A, B": {"a", "b"}, "A and B": {"a", "b"}, "A; B": {"a", "b"}, "A, B and C": {"a", "b", "c"},
                "Sandra": {"sandra"}, "Andy": {"andy"}, "Anderson": {"anderson"}, "brand": {"brand"}, "Alpha (a, b)": {"alpha", "alpha (a, b)"}, "Sandra and Andy": {"sandra", "andy"}}
        for t, w in want.items():
            self.assertEqual(self.names(t), w, t)

    def test_cost_is_linear(self):
        for text in (",;&/" * 250000, "(," * 500000, "(," * 1000000, "a," * 100000, "(" * 1000000, "x (" + ", a" * 300000, " and" * 250000):
            t0 = time.time()
            lg._names(text)
            self.assertLess(time.time() - t0, 3, text[:8])
        t0 = time.time()
        self.assertEqual(len(lg._pieces(",".join("n%d" % i for i in range(100000)))), 100000)
        self.assertLess(time.time() - t0, 3)


if __name__ == "__main__":
    unittest.main()
