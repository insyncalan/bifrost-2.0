"""release_tick --kv: tickets and stage from KV rows (engine 5 = KV 5 under numbering 2), merge sha only from row gh_state.merge_sha, the published tag only from a caller file; dry only. Nothing is opened, nothing is written."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import release_tick as rt  # noqa: E402

SHA, TAG = "a" * 40, "v2.0.1"
PUB = {"tag": TAG, "actor": "bot", "when": "2026-11-30T10:00:00+04:00"}


def row(stage=5, sha=SHA, **kw):
    r = {"stage": stage, "stage_numbering": 2, **kw}
    if sha is not None:
        r["gh_state"] = {"merge_sha": sha}
    return r


class Git:
    def __init__(self, code=0):
        self.code, self.calls = code, []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        return type("R", (), {"returncode": self.code})()


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed, self.closed, self.reads = rows, failed or {}, False, 0

    def rows(self):
        self.reads += 1
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


def tick(rows, pub=PUB, done=(), code=0):
    stub = Stub(rows)
    from release import in_tag
    return rt.run_kv(stub, pub, set(done), lambda tag, rs: in_tag.check_tag(rs, tag, ".", run=Git(code)))


class Pure(unittest.TestCase):
    def test_stage_7_is_engine_5_and_the_sha_comes_from_gh_state(self):
        t, nc = rt.kv_tickets({"1": row(5), "2": row(6), "3": row(3)})
        self.assertEqual(nc, [])
        self.assertEqual(t["1"], {"stage": 5, "events": [{"kind": "MERGED", "evidence": SHA}]})
        self.assertEqual((t["2"]["stage"], t["3"]["stage"]), (6, 3))

    def test_a_row_without_gh_state_has_no_merge_event(self):
        t, _ = rt.kv_tickets({"1": row(5, sha=None), "2": {"stage": 5, "stage_numbering": 2, "gh_state": "x"}, "3": {"stage": 5, "stage_numbering": 2, "gh_state": {"merge_sha": ""}}})
        self.assertEqual([t[k]["events"] for k in "123"], [[], [], []])

    def test_stage_out_of_range_and_pair_outside_rules_are_not_checked_and_left_out(self):
        t, nc = rt.kv_tickets({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 5, "stage_numbering": 2, "sub_state": "qa"}, "3": row(5)})
        self.assertEqual(sorted(t), ["3"])
        self.assertEqual(len(nc), 2)
        self.assertTrue(all(x.startswith("NOT CHECKED: ticket ") for x in nc))

    def test_published_absent_or_bad_is_not_checked(self):
        for p in (None, {}, {"tag": ""}, [1]):
            ev, fact, why = rt.kv_published(p)
            self.assertEqual((ev, fact), ([], None))
            self.assertTrue(why.startswith("NOT CHECKED"))
        ev, fact, why = rt.kv_published(PUB)
        self.assertEqual((ev[0]["evidence"], fact["tag"], why), (TAG, TAG, None))

    def test_dry_plan_for_a_merged_ticket_in_the_tag(self):
        rep, nc = tick({"1": row(5)})
        self.assertEqual((nc, rep["shadow"], rep["trigger"], rep["tag"], rep["writes"]), ([], True, "event", TAG, 0))
        self.assertEqual([s["kind"] for s in rep["plan"]], ["ledger", "board", "board", "issue_close"])

    def test_no_merge_sha_is_not_checked(self):
        rep, _ = tick({"1": row(5, sha=None)})
        self.assertEqual(rep["not_checked"], [{"ticket": "1", "why": "no merge sha"}])
        self.assertEqual(rep["plan"], [])

    def test_not_in_tag_is_planned_as_a_failed_check(self):
        rep, _ = tick({"1": row(5)}, code=1)
        self.assertEqual([s["kind"] for s in rep["plan"]], ["ledger"])

    def test_only_engine_5_is_taken(self):
        rep, _ = tick({"1": row(6), "2": row(4, sub_state="ready_to_merge"), "3": row(2)})
        self.assertEqual((rep["plan"], rep["not_checked"], rep["tag"]), ([], [], None))

    def test_done_ticket_is_not_repeated(self):
        rep, _ = tick({"1": row(5)}, done=[("1", TAG)])
        self.assertEqual((rep["plan"], rep["tag"]), ([], None))

    def test_no_published_tag_runs_nothing(self):
        rep, nc = tick({"1": row(5)}, pub=None)
        self.assertEqual((rep["plan"], rep["trigger"]), ([], None))
        self.assertEqual(len(nc), 1)

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": row(5)}
        before = json.dumps(rows, sort_keys=True)
        tick(rows)
        self.assertEqual(json.dumps(rows, sort_keys=True), before)


class RunKv(unittest.TestCase):
    def test_failed_key_is_listed_and_rows_are_read_once(self):
        stub = Stub({"1": row(5)}, {"2": "ConnectionError"})
        rep, nc = rt.run_kv(stub, PUB, set(), lambda tag, rs: None)
        self.assertIn("NOT CHECKED: read of ticket 2 failed: ConnectionError", nc)
        self.assertEqual(stub.reads, 1)
        self.assertTrue(rep["shadow"])


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.pub = os.path.join(self.d.name, "p.json")
        with open(self.pub, "w") as f:
            json.dump(PUB, f)
        self.state = os.path.join(self.d.name, "s.json")

    def run_main(self, args, git=None):
        out, err = [], io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = rt.main(args, out=out.append, git=git or Git())
        return rc, out, err.getvalue()

    def opened(self, stub):
        return mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub)

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--state", "s"])
        self.assertEqual((rc, out, err.strip()), (2, [], kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--published", self.pub])
        self.assertEqual((rc, err.strip(), out), (2, line, []))
        op.assert_called_once_with(by="release-tick")

    def test_apply_with_kv_is_not_built(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--published", self.pub])
        self.assertEqual((rc, out, err.strip()), (2, [], "NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened"))      # CHANGED (row 1890 piece B): the text; a --published run is still refused
        self.assertFalse(os.path.exists(self.state))

    def test_clean_run_is_dry_exit_0_and_writes_no_state(self):
        stub = Stub({"1": row(5)})
        with self.opened(stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--published", self.pub, "--state", self.state])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertTrue(stub.closed)
        self.assertFalse(os.path.exists(self.state))
        self.assertIn("kv dry-run", out[-1])

    def test_failed_key_and_outside_stage_exit_2(self):
        stub = Stub({"1": row(5), "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with self.opened(stub):
            rc, out, err = self.run_main(["--kv", "--published", self.pub, "--state", self.state])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertTrue(any("ticket 2: KV stage 9" in x for x in out))

    def test_missing_or_bad_published_file_is_not_checked_exit_2(self):
        for args in ([], ["--published", os.path.join(self.d.name, "none.json")]):
            with self.opened(Stub({"1": row(5)})):
                rc, out, err = self.run_main(["--kv", "--state", self.state] + args)
            self.assertEqual(rc, 2)
            self.assertTrue(any(x.startswith("NOT CHECKED: ") and "published" in x for x in out), out)

    def test_missing_sha_row_is_listed_as_no_merge_sha(self):
        with self.opened(Stub({"1": row(5, sha=None)})):
            rc, out, err = self.run_main(["--kv", "--published", self.pub, "--state", self.state])
        self.assertEqual(rc, 1)
        self.assertIn("not_checked: 1 no merge sha", out)

    def test_no_state_is_said(self):
        with self.opened(Stub({"1": row(5)})):
            rc, out, err = self.run_main(["--kv", "--published", self.pub])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: --state not given: done/moved taken as empty", out)

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main([])


if __name__ == "__main__":
    unittest.main()
