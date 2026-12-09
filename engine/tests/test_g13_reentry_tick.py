"""G13 (plan C12): tools/reentry_tick.py is the dry caller for reentry_queue + pickup_plan over the live KV. It writes nothing and keeps no second ledger copy."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

HEAD = "a" * 40


STOP = {"at": 1000, "reason": "waiting on a ruling", "by": "Jarvis"}


def rows(stages, stops=None):
    """Plain KV row dicts: {ticket: {row, stage[, stopped]}}; no fake KV."""
    out = {t: {"row": int(t), "stage": s, "stage_numbering": 2} for t, s in stages.items()}
    for t, at in (stops or {}).items():
        out[t]["stopped"] = dict(STOP, at=at)
    return out


class FakeLedger:
    """A KVLedger stand-in with rows() only; any other attribute use (a write) raises."""
    def __init__(self, r):
        self.r, self.reads = r, 0

    def rows(self):
        self.reads += 1
        return self.r


class Tick(unittest.TestCase):
    def test_a_stopped_ticket_comes_first(self):
        r = rows({"7": 1, "3": 1}, {"7": 2000})
        code, got = reentry_tick.run_kv(FakeLedger(r), ["3", "7"])
        self.assertEqual(code, 0)
        self.assertEqual(got["queue"], ["7", "3"])
        self.assertEqual(got["stopped"], ["7"])

    def test_a_skipped_ticket_is_listed_with_its_reason(self):
        r = rows({"7": 1, "3": 1}, {"7": 2000})
        bad = {"ticket": "7", "head": HEAD, "stamp": "stale"}
        got = reentry_tick.plan(r, ["3"], {"7": bad}, "lead", 0, 10)
        self.assertEqual(got["enter"], [])
        skipped = {s["ticket"]: s["why"] for s in got["skipped"]}
        self.assertEqual(sorted(skipped), ["3", "7"])
        self.assertTrue(skipped["7"])
        self.assertTrue(skipped["3"][0].startswith("not checked"))

    def test_a_ticket_not_in_ready_in_the_kv_is_skipped(self):
        r = rows({"7": 2, "8": 1}, {"7": 1})
        got = reentry_tick.plan(r, ["8", "9"], None, "lead", 0, 10)
        why = {s["ticket"]: s["why"][0] for s in got["skipped"]}
        self.assertIn("not in Ready for Build", why["7"])
        self.assertIn("not in Ready for Build", why["9"])

    def test_a_malformed_stop_field_is_not_checked_exit_2(self):
        r = rows({"3": 1, "5": 1})
        r["5"]["stopped"] = {"at": 1}
        code, got = reentry_tick.run_kv(FakeLedger(r), ["3"])
        self.assertEqual(code, 2)
        self.assertEqual(got["not_checked"], [reentry_tick.BAD_STOP % "5"])
        self.assertEqual(got["stopped"], [])

    def test_no_stops_in_the_kv_is_checked_exit_0(self):
        self.assertEqual(reentry_tick.run_kv(FakeLedger(rows({"3": 1})), ["3"])[0], 0)

    def test_oldest_stop_first_from_the_kv_rows(self):
        r = rows({"7": 1, "8": 1, "3": 1}, {"7": 3000, "8": 2000})
        _, got = reentry_tick.run_kv(FakeLedger(r), ["3"])
        self.assertEqual(got["queue"], ["8", "7", "3"])

    def test_failed_read_keys_are_not_checked_exit_2(self):
        k = FakeLedger(rows({"3": 1}))
        k.failed_lines = lambda: ["NOT CHECKED: read of ticket 9 failed: Boom"]
        code, got = reentry_tick.run_kv(k, ["3"])
        self.assertEqual(code, 2)
        self.assertEqual(got["not_checked"], ["NOT CHECKED: read of ticket 9 failed: Boom"])

    def test_a_kv_stage_outside_0_8_is_not_checked_exit_2(self):
        r = rows({"3": 1, "4": 9})
        code, got = reentry_tick.run_kv(FakeLedger(r), ["3", "4"])
        self.assertEqual(code, 2)
        self.assertEqual(len(got["not_checked"]), 1)
        self.assertIn("ticket 4", got["not_checked"][0])
        self.assertIn("NOT CHECKED", got["not_checked"][0])

    def test_a_row_outside_the_stage_rules_is_not_checked_exit_2(self):
        r = rows({"3": 1, "4": 3})
        r["4"]["sub_state"] = "zzz"
        code, got = reentry_tick.run_kv(FakeLedger(r), ["4"])
        self.assertEqual(code, 2)
        self.assertIn("ticket 4", got["not_checked"][0])

    def test_there_is_no_stopped_override(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            reentry_tick.main(["--kv", "--stopped", "x.json"])
        self.assertNotIn("stopped=", Path(reentry_tick.__file__).read_text().split("def run_kv")[1].split("\n")[0])

    def test_it_reads_the_rows_once_and_changes_nothing(self):
        r = rows({"7": 1, "8": 1}, {"7": 1, "8": 2})
        before = repr(r)
        k = FakeLedger(r)
        reentry_tick.run_kv(k, ["3"])
        self.assertEqual((k.reads, repr(r)), (1, before))

    def test_no_second_copy_and_no_writer_in_the_source(self):
        # --apply and KVLedger.move are allowed now (row 2061); a second copy of the ledger and a direct guard write stay banned
        src = Path(reentry_tick.__file__).read_text()
        for bad in ("sqlite3", ":memory:", ".backup(", "guard.write"):
            self.assertNotIn(bad, src.split('"""', 2)[2])

    def test_unreadable_live_kv_exits_2_and_unreadable_input_too(self):
        d = tempfile.mkdtemp()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()) as out:
            code = reentry_tick.main(["--kv", "--queue", os.path.join(d, "missing.json")])
            bad = os.path.join(d, "q.json")
            Path(bad).write_text("{not json")
            code2 = reentry_tick.main(["--kv", "--queue", bad])
        self.assertEqual((code, code2), (2, 2))
        self.assertEqual(out.getvalue(), "")
        self.assertIn("not checked", err.getvalue())


class Owner(unittest.TestCase):
    def test_a_claim_lead_other_than_the_row_owner_is_skipped(self):
        from tests.test_pickup_path_stopped_lead import go, row
        out, _, _ = go({"7": row(1, owner="cap")}, ["7"], {"7": ["cap"]}, "go", apply=False)
        f = out["rows"][0]["facts"]
        r = rows({"7": 1})
        r["7"]["owner"] = "banner"
        got = reentry_tick.plan(r, ["7"], {"7": f}, "cap", 0, 10)
        self.assertEqual(got["enter"], [])
        why = {s["ticket"]: s["why"] for s in got["skipped"]}
        self.assertIn("claim lead cap is not the KV row owner banner", " ".join(why["7"]))
        r["7"]["owner"] = "CAP"
        got = reentry_tick.plan(r, ["7"], {"7": f}, "cap", 0, 10)
        self.assertEqual(got["enter"], [{"lead": "cap", "ticket": "7", "re_entry": False}])


if __name__ == "__main__":
    unittest.main()
