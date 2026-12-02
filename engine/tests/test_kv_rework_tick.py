"""rework_tick --kv: the tickets at 4R are the KV rows with sub_state 'rework'; the decisions are the driver's over those rows. Dry only; nothing is opened or written."""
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
import rework_tick as rt  # noqa: E402

H, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}
R4 = {"stage": 4, "stage_numbering": 2, "sub_state": "rework", "stage_numbering": 2}


def facts(proofs=None, lead="Stark", **kw):
    f = {"lead": lead, "failed_head": OLD, "fixed_head": H, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD if proofs is None else proofs, "read_head": H}
    f.update(kw)
    return f


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed = rows, failed or {}
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


class Pure(unittest.TestCase):
    def test_only_sub_state_rework_rows_are_4r(self):
        rows = {"1": R4, "2": {"stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"}, "3": {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}, "4": {"stage": 2, "stage_numbering": 2}, "5": {"stage": 4, "stage_numbering": 2}}
        t, nc = rt.kv_tickets(rows, {"1": {"lead": "Stark"}})
        self.assertEqual((t, nc), ({"1": {"stage": "4R", "work": "active", "lead": "Stark"}}, []))

    def test_stopped_or_hold_row_is_held(self):
        rows = {"1": dict(R4, stopped={"at": "t", "reason": "r", "by": "b"}), "2": dict(R4, work="hold"), "3": R4}
        t, _ = rt.kv_tickets(rows, {})
        self.assertEqual([t[k]["work"] for k in "123"], ["hold", "hold", "active"])

    def test_outside_stage_and_pair_are_not_checked(self):
        t, nc = rt.kv_tickets({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "rework"}, "3": R4}, {})
        self.assertEqual(list(t), ["3"])
        self.assertEqual(len(nc), 2)
        self.assertTrue(all(x.startswith("NOT CHECKED: ticket") for x in nc))

    def test_rows_are_not_changed(self):
        rows = {"1": dict(R4)}
        rt.kv_tickets(rows, {})
        self.assertEqual(rows, {"1": R4})


class RunKv(unittest.TestCase):
    def test_pass_is_queued_and_nothing_is_written(self):
        out = rt.run_kv(Stub({"1": R4}), {"1": facts()})
        self.assertEqual(([q["ticket"] for q in out["queue"]], out["shadow"], out["writes"], out["applied"], out["not_checked"]), (["1"], True, 0, False, []))

    def test_fail_gives_the_lead_one_job(self):
        out = rt.run_kv(Stub({"1": R4}), {"1": facts(proofs={"honesty": None, "named_tests": H, "affected_tests": H})})
        self.assertEqual([(j["ticket"], j["lead"]) for j in out["jobs"]], [("1", "Stark")])

    def test_open_job_is_held_and_no_facts_is_not_checked(self):
        out = rt.run_kv(Stub({"1": dict(R4, rework_job={"head": OLD, "lead": "lead-a", "opened_at": "t", "closed_at": None}), "2": R4}), {"1": facts(proofs={"honesty": None, "named_tests": H, "affected_tests": H})})
        self.assertEqual((out["held"], [x["ticket"] for x in out["not_checked"]]), (["1"], ["2"]))

    def test_held_row_is_not_chased(self):
        out = rt.run_kv(Stub({"1": dict(R4, work="hold")}), {"1": facts()})
        self.assertEqual((out["queue"], out["jobs"], out["not_checked"]), ([], [], []))

    def test_failed_key_is_listed(self):
        out = rt.run_kv(Stub({}, {"2": "ConnectionError"}), {})
        self.assertIn("NOT CHECKED: read of ticket 2 failed: ConnectionError", [x["why"] for x in out["not_checked"]])

    def test_bad_prs_object_raises(self):
        with self.assertRaises(ValueError):
            rt.run_kv(Stub({}), {"1": "x"})


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.prs = os.path.join(self.d.name, "p.json")
        with open(self.prs, "w") as f:
            json.dump({"1": facts()}, f)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rt.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--prs", self.prs])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--prs", self.prs])
        self.assertEqual((rc, out, err.strip()), (2, "", line))
        op.assert_called_once_with(by="rework_tick")

    def test_apply_with_kv_is_not_built(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--prs", self.prs])
        self.assertEqual((rc, out, err.strip()), (2, "", rt.NO_OUTBOX_KV))

    def test_full_run_exit_2_on_failed_key_and_outside_stage(self):
        stub = Stub({"1": R4, "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--prs", self.prs])
        self.assertEqual(rc, 2)
        self.assertTrue(stub.closed)
        self.assertIn("read of ticket 3 failed: X", out)
        self.assertIn("ticket 2: KV stage 9", out)
        self.assertEqual(json.loads(out)["queue"], [{"ticket": "1", "event": "MERGE_QUEUED"}])

    def test_clean_run_exits_0(self):
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"1": R4})):
            rc, out, err = self.run_main(["--kv", "--prs", self.prs])
        self.assertEqual(rc, 0)

    def test_no_db_and_no_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main(["--prs", self.prs])


if __name__ == "__main__":
    unittest.main()
