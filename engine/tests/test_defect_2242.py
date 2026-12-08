"""Row 2242 (builds on row 2110), the merge sha of the record-row rule of the merge tick board sweeper. A merge sha that is PRESENT (not None) must be a str of 8 to 40 lowercase hex characters; anything else is NOT CHECKED, exit 2, one line naming the ticket and the TYPE of the value (never the value), no board order, no KV write.
A row with NO sha (key absent or None) keeps row 2110: a record row (pr None, gh_state.pr None) exits 0; a merge row with a pr is NOT CHECKED (the 2110 line). Real tools/merge_tick.main on a fake bucket under the real KVLedger, a fake board file, a fake client. Nothing real is opened or sent."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import drift  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow, col  # noqa: E402
import merge_tick  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

REPO = "insyncalan/clark-plan"
BIG = "x" * 100000
NO_SHA = "NOT CHECKED: ticket 1: no merge sha on the row (no order)"
JUNK = ((12345678, "int"), ([], "list"), (True, "bool"), ([None], "list"), (" ", "str"))
GOOD = "ab12cd34"


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": REPO, "number": n}}


def bad_line(t, typ):
    return "NOT CHECKED: ticket %s: the merge sha is not 8 to 40 lowercase hex characters (type %s) (no order)" % (t, typ)


class Defect2242(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name

    def put(self, name, data):
        p = os.path.join(self.sd, name)
        Path(p).write_text(json.dumps(data))
        return p

    def run_tick(self, rows, status="4 In Review", events=None, send=False, items=None, k=None):
        k = k or fk.kvl(rows)
        self.calls = []

        def opener(by):
            n = with_fake_sender(fk.kv_ledger.KVLedger(k.bucket, k.guard, by="t"))
            n.bucket = k.bucket
            return n

        def client(op, payload, key):
            self.calls.append((op, payload, key))
            return {"status": "done"}
        argv = ["--kv", "--events", self.put("e.json", events or []), "--board-json", self.put("b.json", items or [item(1, status)])]
        if send:
            argv += ["--send", "--status-field", "99", "--options", self.put("o.json", {"status": {drift.STATUS["5"]: "OPT5"}})]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = merge_tick.main(argv, opener=opener, client=client)
        self.k = k
        return rc, out.getvalue()

    def nc(self, **k):
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, **k)})
        self.assertEqual(rc, 2, out)
        self.assertEqual(out.count(NO_SHA), 1, out)

    def bad(self, sha, typ, **k):
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, **k, gh_state={"pr": k.get("pr"), "merge_sha": sha})})
        self.assertEqual(rc, 2, out[:500])
        self.assertEqual(out.count(bad_line(1, typ)), 1, out[:500])
        self.assertIn("board sweep", out)      # the run line still prints
        self.assertNotIn("Traceback", out)
        self.assertLess(len(out), 2000)
        self.assertIn("orders=0", out)
        return out

    def ok(self, sha, **k):
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, **k, gh_state={"pr": k.get("pr"), "merge_sha": sha})})
        self.assertEqual((rc, out.count("would send ticket 1")), (0, 1), out[:500])
        self.assertNotIn("NOT CHECKED", out)

    def test_a_junk_present_sha_is_not_checked_rc_2(self):
        for sha, typ in JUNK:
            with self.subTest(sha=repr(sha)):
                self.bad(sha, typ, pr=7)
        self.ok("12345678", pr=7)

    def test_a_junk_sha_is_not_checked_whatever_the_board_card_says(self):
        # the validation does not depend on the board planning a move to Merged: a card already at 5 Merged (or beyond) still lists a junk present sha
        for status in ("5 Merged", "6 Released", "4 In Review", "no such status"):
            for pr in (7, None):
                for sha, typ in JUNK:
                    with self.subTest(status=status, pr=pr, sha=repr(sha)):
                        rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=pr, gh_state={"pr": pr, "merge_sha": sha})}, status=status)
                        self.assertEqual(rc, 2, out)
                        self.assertIn(bad_line("1", typ), out)
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None)}, status="5 Merged")
        self.assertEqual(rc, 0, out)      # a record row with no sha and a card already at Merged stays clean

    def test_a_junk_sha_on_a_record_row_is_not_checked(self):
        for sha, typ in JUNK:
            with self.subTest(sha=repr(sha)):
                self.bad(sha, typ, pr=None)
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None)})
        self.assertEqual(rc, 0, out)
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None, gh_state={"pr": None, "merge_sha": None})})
        self.assertEqual(rc, 0, out)

    def test_the_sha_length_and_case_bounds(self):
        for sha in ("a" * 7, "a" * 41, "ABCDEF12", "abcdefg1", "a" * 39 + "G", "a" * 100000):
            with self.subTest(sha=sha[:12], n=len(sha)):
                self.bad(sha, "str", pr=7)
        for sha in ("a" * 8, "a" * 40, "0123456789abcdef"):
            with self.subTest(sha=sha, n=len(sha)):
                self.ok(sha, pr=7)

    def test_the_line_names_the_row_and_the_type(self):
        for sha, typ in JUNK + ((BIG, "str"), ("a" * 100000, "str"), (None, None)):
            if typ is None:
                continue      # an absent sha keeps the row 2110 line (test_pr_wrong_shapes_with_no_sha_stay_not_checked); NoneType is never a present sha
            with self.subTest(typ=typ, n=len(repr(sha))):
                out = self.bad(sha, typ, pr=7)
                self.assertNotIn("xxxxxxxxxx", out)
                self.assertNotIn("aaaaaaaaaa", out)
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=7, gh_state={"pr": 7, "merge_sha": "a" * 41})})
        self.assertNotIn("a" * 41, out)

    def two_rows(self, junk, **kw):
        rows = {"1": krow(stage=5, sub=None, pr=7, gh_state={"pr": 7, "merge_sha": junk}), "2": dict(krow(pr=8), row=2)}
        ev = [col(ticket="2", pr=8, sha="b" * 40)]
        return rows, ev, [item(1, "4 In Review"), item(2, "4 In Review")]

    def test_a_junk_sha_row_makes_no_move_and_no_record(self):
        for junk in (12345678, [], True, " ", "ABCDEF12", "a" * 41):
            with self.subTest(junk=repr(junk)):
                rows, ev, items = self.two_rows(junk)
                before = json.loads(json.dumps(self.snap(rows)))
                rc, out = self.run_tick(rows, events=ev, items=items, send=True)
                self.assertEqual(rc, 2, out[:500])
                self.assertEqual([c[2] for c in self.calls], ["BOARD_SET:2:status:merged:" + "b" * 8], self.calls)      # the junk row 0 orders, the good row 1
                self.assertEqual(self.k.bucket.updates, ["2"])      # the junk row 0 writes, the good row 1 record
                self.assertEqual(self.k.bucket.row("2")["gh_state"]["merge_sha"], "b" * 40)
                self.assertEqual(self.k.bucket.row("2")["stage"], 5)
                self.assertEqual(self.k.bucket.row("1"), before["1"])
                self.assertEqual(out.count(bad_line(1, type(junk).__name__)), 1, out[:500])

    @staticmethod
    def snap(rows):
        return {k: dict(v) for k, v in rows.items()}

    def test_a_junk_sha_alone_edits_no_row(self):
        rows = {"1": krow(stage=5, sub=None, pr=7, gh_state={"pr": 7, "merge_sha": [None]})}
        k = fk.kvl(rows)
        before = k.bucket.row("1")
        rc, out = self.run_tick(None, send=True, k=k)
        self.assertEqual((rc, self.calls, k.bucket.updates, k.bucket.row("1")), (2, [], [], before), out)

    def test_a_failed_write_keeps_the_old_state(self):
        rows, ev, items = self.two_rows([])
        k = fk.kvl(rows)
        b1, b2 = k.bucket.row("1"), k.bucket.row("2")

        def boom(key):
            raise RuntimeError("write lost")
        k.bucket.before_update = boom
        rc, out = self.run_tick(None, events=ev, items=items, send=True, k=k)
        self.assertEqual(rc, 2, out[:500])
        self.assertEqual((k.bucket.row("1"), k.bucket.row("2"), k.bucket.updates), (b1, b2, []), out[:500])
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.calls, [], self.calls)      # the good row never reached stage 5 (old state), the junk row has no order

    def test_the_old_record_row_tests_pass_unedited(self):
        from tests import test_merge_tick_record_row as old
        names = ("test_no_sha_record_row_exits_0", "test_merge_row_without_sha_still_exit_2", "test_dry_tick_exit_0")
        suite = unittest.TestSuite(old.Record(n) for n in names)
        res = unittest.TestResult()
        suite.run(res)
        self.assertEqual((res.testsRun, res.failures, res.errors, res.skipped), (3, [], [], []))

    def test_pr_wrong_shapes_with_no_sha_stay_not_checked(self):
        for pr in (7, "7", -1, 0, "", True, False, [], [7], {}, 10 ** 30, 1.5, BIG, "7\x00\x1b[31m"):
            with self.subTest(pr=repr(pr)[:30]):
                self.nc(pr=pr)

    def test_sha_wrong_shapes_with_no_pr_are_not_checked_by_type(self):
        for sha in (12345678, [], ["abcdef12"], True, False, "", "abc", " " * 8, {}, BIG[:7], "\x00" * 3, 1.5, BIG):
            with self.subTest(sha=repr(sha)[:30]):
                self.bad(sha, type(sha).__name__, pr=None)

    def test_gh_state_pr_set_without_row_pr_stays_not_checked(self):
        for gp in (7, "7", 0, -1, True, "", []):
            with self.subTest(gp=repr(gp)):
                self.nc(pr=None, gh_state={"pr": gp})

    def test_gh_state_not_a_dict_with_no_pr(self):
        for g in ("x", 5, [], True):
            with self.subTest(g=repr(g)):
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None, gh_state=g)})
                self.assertEqual(rc, 0, out)      # a gh_state that is no dict reads as no sha and no gh pr: a record row
                self.assertIn("not_checked=0", out)
                self.assertNotIn("NOT CHECKED", out)
                self.assertNotIn("Traceback", out)

    def test_record_row_shapes_exit_0(self):
        for g in (None, {}, {"pr": None}, {"pr": None, "merge_sha": None}):
            with self.subTest(g=repr(g)):
                kw = {} if g is None else {"gh_state": g}
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None, **kw)})
                self.assertEqual(rc, 0, out)
                self.assertNotIn("NOT CHECKED", out)

    def test_odd_status_and_huge_title_no_crash(self):
        for st in (None, "", "\x00\x1b", BIG, 5, ["a"]):
            with self.subTest(st=repr(st)[:20]):
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=7, title=BIG)}, status=st)
                self.assertEqual(rc, 2, out[:300])
                self.assertIn("NOT CHECKED", out)
                self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
