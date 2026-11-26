"""Lang W1 item 6 (B4), 26-11, the build. Ruling: Wanda (design owner) 26-11 03:41, PROVISIONAL: "build a NEW Scheduler event, written once by the first sweep that reads evidence dated past it
(names the row, the evidence ts and the sweep ts); the machine counts from that event. No stored sweep state outside the log: a rebuild must give the same clocks." R9c (ALAN 25-11 14:31, relayed): the clock
starts at "the sweep that first reads the evidence". The event: EVIDENCE_READ {row, evidence_ts, sweep_ts}, signed by the Scheduler only.
READING (forced by Lang's own control in test_l6_r9c_26_11: a push dated 3 h told before the 0.5 h sweep still keeps the build at 6 h): a sweep reads the evidence of the 3.12 rule when it asks
the rule, from 6 h of building on (not held, not waiting); the sweeps before that write nothing."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, scheduler  # noqa: E402
from test_clocks_r9_r10_25_11 import B, DECIDED, H, HOLD  # noqa: E402
from test_evidence_ahead_25_11 import LOG  # noqa: E402
from test_l6_r9c_26_11 import run  # noqa: E402

NOT_SCHEDULER = ("FDE", "Product Manager", "Head", "Human", "CI", "wanda")      # every role but the Scheduler (bifrost/roles.py ROLES, 26-11)


def reads(t):
    """[(signed_by, envelope ts in h, row, evidence_ts in h, sweep_ts in h)] of every EVIDENCE_READ in the log."""
    out = []
    for e, by, ts in t.con.execute("SELECT event, signed_by, ts FROM events ORDER BY seq"):
        ev = json.loads(e)
        if ev["kind"] == "EVIDENCE_READ":
            out.append((by, (ts - t.e) / H, ev["row"], (ev["evidence_ts"] - t.e) / H, (ev["sweep_ts"] - t.e) / H))
    return out


def mark(t, h, ev_h, row="T"):
    return {"kind": "EVIDENCE_READ", "row": row, "evidence_ts": t.sec(ev_h), "sweep_ts": t.sec(h), "since": t.s["stage_since"], "stage": 2}


def owed_from(t, frm, to, step=0.25):
    return [h for h in (frm + i * step for i in range(int((to - frm) / step) + 1)) if t.owed(h)][:1]


class TheEvent(unittest.TestCase):
    def test_lang_probe_writes_one_event_naming_row_evidence_and_sweep(self):
        for step, sweep in ((0.5, 6.5), (1.0, 7.0)):
            t, _ = run(step, 1000)
            self.assertEqual(reads(t), [("Scheduler", sweep, "T", 1000.0, sweep)], step)
            self.assertEqual(t.con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0, step)

    def test_no_event_when_nothing_is_dated_past_the_sweep(self):
        for step in (0.5, 1.0):
            t, _ = run(step, 6.5)
            self.assertEqual(reads(t), [], step)
            self.assertEqual(t.con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0, step)      # nor one the machine refuses (a refusal counts for the breaker)

    def test_written_once_a_second_sweep_writes_nothing(self):
        t = B(("log", 2), ("log", 5), ("push", 1000))
        t.sweep(6)
        self.assertEqual(len(reads(t)), 1)
        scheduler.run_once(t.con, t.sec(6), XE)                       # the same sweep again (it writes a BUILD_NOT_CHECKED, as the code before did: not of this item)
        self.assertEqual(len(reads(t)), 1)
        for h in (6.5, 7, 7.5, 9, 12):
            t.hour(h)
        self.assertEqual(len(reads(t)), 1)
        self.assertEqual(t.at("Scheduler", mark(t, 12.5, 1000), 12.5), "rejected")   # sent by hand once more: the machine refuses it (nothing dated past is waiting)
        self.assertEqual(t.at("Scheduler", mark(t, 12.5, 6), 12.5), "rejected")      # naming the time it is counted at now: not dated past this sweep

    def test_refused_from_every_other_role(self):
        for by in NOT_SCHEDULER:
            t = B(("log", 2), ("log", 5), ("push", 1000))
            n = t.con.execute("SELECT count(*) FROM rejected").fetchone()[0]
            self.assertEqual(t.at(by, mark(t, 6, 1000), 6), "rejected", by)
            why = t.con.execute("SELECT reason FROM rejected ORDER BY rowid DESC LIMIT 1").fetchone()[0]
            self.assertIn("EVIDENCE_READ may be signed by [\"Scheduler\"]", why, by)
            self.assertEqual(t.con.execute("SELECT count(*) FROM rejected").fetchone()[0], n + 1, by)
            self.assertEqual(t.at("Scheduler", mark(t, 6, 1000), 6), "accepted", by)

    def test_the_machine_refuses_a_wrong_one(self):
        t = B(("log", 2), ("log", 5), ("push", 1000))
        self.assertEqual(t.at("Scheduler", mark(t, 5.5, 1000), 5.5), "rejected")               # before 6 h of building no sweep reads it
        self.assertEqual(t.at("Scheduler", mark(t, 6, 999), 6), "rejected")                     # not the evidence dated past it
        self.assertEqual(t.at("Scheduler", dict(mark(t, 6, 1000), sweep_ts=t.sec(7)), 6), "rejected")      # not this sweep's time
        self.assertEqual(t.at("Scheduler", mark(t, 6, 1000, row="U"), 6), "rejected")           # another row
        self.assertEqual(t.at("Scheduler", {k: v for k, v in mark(t, 6, 1000).items() if k != "row"}, 6), "rejected")
        self.assertEqual(t.at("Scheduler", mark(t, 6, 1000), 6), "accepted")
        self.assertEqual(t.s["build_evidence"], [[t.sec(6), 6 * H]])

    def test_a_held_row_writes_none_its_first_sweep_after_the_clear_does(self):
        t = B(("log", 2), ("log", 5))
        t.at("Head", dict(HOLD), 5.5)
        t.add(("push", 1000))
        t.sweep(6)
        t.sweep(7)
        self.assertEqual(reads(t), [])
        t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 8)
        t.sweep(8.5)
        self.assertEqual(reads(t), [("Scheduler", 8.5, "T", 1000.0, 8.5)])

    def test_the_report_line(self):
        t, _ = run(0.5, 1000)
        got = [x for _, _, x in scheduler.report_lines(t.con) if "evidence dated ahead" in x]
        self.assertEqual(got, [f"ticket T: evidence dated ahead ({t.sec(1000)}) is read at this sweep ({t.sec(6.5)}): the build clock counts it from the sweep"])


class Rebuild(unittest.TestCase):
    def test_a_rebuild_gives_the_same_clocks(self):
        for step in (0.5, 1.0):
            t, _ = run(step, 1000, end=9)
            owed = [t.owed(h) for h in (8.25, 8.5, 9, 9.5)]
            was = t.s["build_evidence"]
            self.assertTrue(t.rebuilt_equal(), step)
            self.assertEqual((t.s["build_evidence"], [t.owed(h) for h in (8.25, 8.5, 9, 9.5)]), (was, owed), step)
            for h in range(10, 30):
                t.hour(h)
            self.assertTrue(t.rebuilt_equal(), step)

    def test_the_clock_is_the_events_not_the_sweep_runs(self):
        t, got = run(0.5, 1000)
        n = t.con.execute("SELECT count(*) FROM events").fetchone()[0]
        ledger.rebuild(t.con, XE)
        self.assertEqual((t.con.execute("SELECT count(*) FROM events").fetchone()[0], t.when("BUILD_LOG", *DECIDED)), (n, got))


class OldLogs(unittest.TestCase):
    def test_a_log_without_the_event_folds_and_counts_at_its_build_stays(self):
        """The log the code before wrote for Lang's probe: no EVIDENCE_READ. It folds; what is dated ahead is counted at the BUILD_STAYS that kept the build (10 h), the clock of 25-11 12:47."""
        t = B(("push", 3))
        for by, ev, h in (("CI", LOG, 2), ("CI", LOG, 5), ("Scheduler", {"kind": "BUILD_STAYS", "why": "x"}, 6), ("CI", LOG, 6), ("FDE", {"kind": "ACTIVITY", "what": "a push"}, 1000),
                          ("CI", LOG, 6.5), ("CI", LOG, 9.5), ("Scheduler", {"kind": "BUILD_STAYS", "why": "x"}, 10)):
            self.assertEqual(t.at(by, dict(ev), h), "accepted", (by, ev["kind"], h))
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["build_evidence"], [[t.sec(10), 10 * H]])
        self.assertEqual(owed_from(t, 10.25, 13), [12.0])
        t.hour(10.5)
        self.assertEqual(reads(t), [])                                   # counted already: nothing dated past the new sweep

    def test_an_old_log_with_evidence_ahead_and_no_stay_yet_counts_from_the_first_sweep_of_this_code(self):
        t = B(("push", 3), ("log", 2), ("log", 5))
        self.assertEqual(t.at("Scheduler", {"kind": "BUILD_STAYS", "why": "x"}, 6), "accepted")
        t.add(("log", 6), ("push", 1000))                                # the code before swept 6.5 to 8 and wrote nothing of it
        t.hour(8.5)
        self.assertEqual(reads(t), [("Scheduler", 8.5, "T", 1000.0, 8.5)])
        self.assertTrue(t.rebuilt_equal())


from xhelpers import XE  # noqa: E402

if __name__ == "__main__":
    unittest.main()
