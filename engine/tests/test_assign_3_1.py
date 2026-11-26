"""Plan item 3.1 (Wanda 24-11: 'assign an FDE at once'): a stage 0 ticket over 4 h is alerted at the FIRST sweep after 4 h, once, and the report line names the lead to assign now:
the lead with the fewest rows in stages 1-2 (a lead with 10 or more is full); when every lead is full the line escalates to the Head. Scratch database only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def fresh_with(rows_by_owner):
    """A database with one stage 0 ticket T0 and, for each owner, that many rows in stage 1 (ready to build)."""
    con = db.migrate(db.connect())
    t0 = XT()
    for by, ev, ts in t0.log:
        ledger.submit(con, {"ticket": "T0", "event": ev, "signed_by": by, "order_ref": f"T0-{ts}", "ts": ts}, XE)
    n = 0
    for owner, count in rows_by_owner.items():
        for _ in range(count):
            n += 1
            t = XT(1)
            for by, ev, ts in t.log:
                ledger.submit(con, {"ticket": f"R{n}", "event": ev, "signed_by": by, "order_ref": f"R{n}-{ts}", "ts": ts}, XE)
            ledger.submit(con, {"ticket": f"R{n}", "event": {"kind": "OWNER_SET", "owner": owner}, "signed_by": "Head", "order_ref": f"R{n}-own", "ts": ts + 1}, XE)
    return con, t0


class AssignAtOnce(unittest.TestCase):
    def test_the_alert_comes_at_the_first_sweep_after_4_h_even_when_it_is_late_and_only_once(self):
        con, t0 = fresh_with({})
        since = t0.s["stage_since"]
        self.assertEqual(scheduler.run_once(con, since + 4 * H - 1, XE)["accepted"], 0)
        self.assertEqual(scheduler.run_once(con, since + 9 * H, XE)["accepted"], 1)          # the sweep was late: it still fires on that sweep
        self.assertEqual(scheduler.run_once(con, since + 12 * H, XE)["accepted"], 0)         # once per stage entry

    def test_the_line_names_the_lightest_lead(self):
        con, t0 = fresh_with({"cap": 3, "banner": 1, "stark": 2})
        scheduler.run_once(con, t0.s["stage_since"] + 5 * H, XE)
        lines = [t for _, tk, t in scheduler.report_lines(con) if tk == "T0"]
        self.assertEqual(len(lines), 1)
        self.assertIn("assign banner now (lightest load: 1 rows in stages 1-2)", lines[0])

    def test_a_tie_goes_to_the_first_lead_in_the_build_order(self):
        self.assertEqual(scheduler.lightest_lead({"cap": 2, "banner": 2, "stark": 5}), "cap")

    def test_a_lead_at_ten_is_full_and_when_all_are_full_the_line_escalates(self):
        self.assertEqual(scheduler.lightest_lead({"cap": 10, "banner": 9, "stark": 12}), "banner")
        self.assertIsNone(scheduler.lightest_lead({"cap": 10, "banner": 10, "stark": 11}))
        con, t0 = fresh_with({"cap": 10, "banner": 10, "stark": 10})
        scheduler.run_once(con, t0.s["stage_since"] + 5 * H, XE)
        line = [t for _, tk, t in scheduler.report_lines(con) if tk == "T0"][0]
        self.assertIn("ESCALATE to wanda", line)
        self.assertIn("every lead has 10 or more", line)

    def test_only_rows_in_stages_1_and_2_count_and_a_closed_row_does_not(self):
        s1 = XT(1).s; s2 = XT(2).s; s3 = XT(3).s
        for s in (s1, s2, s3):
            s["owner"] = "cap"
        self.assertEqual(scheduler.lead_load([s1, s2, s3]), {"cap": 2, "banner": 0, "stark": 0})
        s2c = dict(s2, closed={"kind": "withdrawn"})
        self.assertEqual(scheduler.lead_load([s1, s2c]), {"cap": 1, "banner": 0, "stark": 0})
        s1["owner"] = "Banner"                                                               # owners are compared in lower case
        self.assertEqual(scheduler.lead_load([s1])["banner"], 1)


if __name__ == "__main__":
    unittest.main()
