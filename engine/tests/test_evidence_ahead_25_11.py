"""25-11 05:59, the Head (M19839, no. 5 as corrected): the machine takes an event whatever its time (a fact is never lost); the SWEEP, the only clock, ignores evidence dated after its own now and lists the row as 'evidence dated ahead'.
The first wording (refuse a time more than a day past any event seen) would lock a quiet row for good: the quiet weekend is pinned here. LIMIT: a stage entered by an event dated ahead has its clocks start then; that row is listed too."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

H = 3600
PUSH = {"kind": "ACTIVITY", "what": "a push"}
LOG = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


class L:
    def __init__(self, step):
        t = XT(step)
        self.con, self.n = db.migrate(db.connect()), 0
        for by, ev, ts in t.log:
            assert self.send(by, ev, ts) == "accepted"
        self.e = t.s["stage_since"]

    def send(self, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": int(ts)}, XE)["status"]

    def at(self, by, ev, h):
        return self.send(by, ev, self.e + h * H)

    def sweep(self, h):
        return scheduler.run_once(self.con, int(self.e + h * H), XE)

    @property
    def s(self):
        return view(ledger.load_state(self.con, "T"))

    def kinds(self, *only):
        return [k for (k,) in self.con.execute("SELECT json_extract(event,'$.kind') FROM events WHERE signed_by='Scheduler' ORDER BY seq") if k in only]

    def rebuilt_equal(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


class Ahead(unittest.TestCase):
    def test_the_quiet_weekend_works(self):
        for days in (1.1, 3, 30):
            t = L(4)
            self.assertEqual(t.send("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}, t.e + days * 24 * H), "accepted")
            self.assertEqual(t.send("Head", {"kind": "OWNER_SET", "owner": "banner"}, t.e + (days + 3) * 24 * H), "accepted")

    def test_a_row_with_evidence_dated_ahead_still_stalls_and_is_chased(self):
        t = L(2)
        self.assertEqual(t.at("FDE", dict(PUSH), 1000), "accepted")
        for h in (1, 2, 3, 4, 5):
            t.sweep(h)
        self.assertEqual(t.kinds("STALLED", "CHASE"), ["STALLED", "CHASE", "CHASE"])
        self.assertEqual(t.s["work_state"], "stalled")
        self.assertTrue(t.rebuilt_equal())

    def test_a_real_push_after_it_counts_and_the_quiet_time_runs_from_the_push(self):
        t = L(2)
        t.at("FDE", dict(PUSH), 1000)
        t.at("FDE", dict(PUSH), 1)
        for h in (2, 2.9):
            t.sweep(h)
        self.assertEqual(t.kinds("STALLED"), [])
        t.sweep(3)
        self.assertEqual(t.kinds("STALLED"), ["STALLED"])
        t.at("FDE", dict(PUSH), 3.5)
        self.assertEqual(t.s["work_state"], "active")
        t.sweep(5.4)
        self.assertEqual(t.kinds("STALLED"), ["STALLED"])
        t.sweep(5.5)
        self.assertEqual(t.kinds("STALLED"), ["STALLED", "STALLED"])
        self.assertTrue(t.rebuilt_equal())

    def test_an_ahead_line_that_ends_a_stall_does_not_silence_the_next(self):
        t = L(2)
        t.sweep(2)
        self.assertEqual(t.s["work_state"], "stalled")
        t.at("FDE", dict(PUSH), 1000)
        t.sweep(2.5)
        self.assertEqual((t.s["work_state"], t.kinds("STALLED")), ("stalled", ["STALLED", "STALLED"]))
        self.assertEqual(t.sweep(2.5)["accepted"], 0)

    def test_when_the_time_comes_it_counts(self):
        t = L(2)
        t.at("FDE", dict(PUSH), 5)
        t.sweep(2)
        self.assertEqual(t.kinds("STALLED"), ["STALLED"])
        t.sweep(5.1)
        t.sweep(6.9)
        self.assertEqual(t.kinds("STALLED"), ["STALLED"])

    def test_evidence_of_a_time_to_come_keeps_the_build(self):                                          # ALAN 25-11 08:50 (line 32, A, FINAL): 2cd7a68's 'stays': evidence after the second log counts whatever its date, no return at that sweep
        for hours in (6 + 1 / 3600, 6.5, 7, 1000):
            t = L(2)
            t.at("CI", dict(LOG), 2)
            t.at("CI", dict(LOG), 5)
            t.at("FDE", dict(PUSH), hours)
            t.sweep(6)
            self.assertEqual((t.kinds("STAGE_RETURN", "BUILD_STAYS"), t.s["stage"], t.s["builder"]["actor"]), (["BUILD_STAYS"], 2, "fde-9"), hours)
            self.assertTrue(scheduler.log_due(t.s, t.s["stage_since"] + 8 * H, [2, 5, 6]), hours)      # the next pair starts 2 h after the sweep it was counted at, whatever its date (ALAN 25-11 12:47, R9c)
            self.assertFalse(scheduler.log_due(t.s, t.s["stage_since"] + 8 * H - 1, [2, 5, 6]), hours)
        t = L(2)                                                                                        # none at all: the build is stopped, as before
        t.at("CI", dict(LOG), 2)
        t.at("CI", dict(LOG), 5)
        t.sweep(6)
        self.assertEqual((t.kinds("STAGE_RETURN", "BUILD_STAYS"), t.s["stage"]), (["STAGE_RETURN"], 1))
        t = L(2)
        t.at("CI", dict(LOG), 2)
        t.at("FDE", dict(PUSH), 3)
        t.at("CI", dict(LOG), 5)
        t.at("FDE", dict(PUSH), 1000)
        t.sweep(6)
        self.assertEqual((t.kinds("STAGE_RETURN", "BUILD_STAYS"), t.s["stage"]), (["BUILD_STAYS"], 2))

    def test_the_row_is_listed(self):
        t = L(2)
        t.at("FDE", dict(PUSH), 1000)
        self.assertEqual(t.sweep(1).get("ahead"), ["T"])
        self.assertIn("evidence dated ahead", scheduler.build_activity(t.con, int(t.e + H))[0][1])
        self.assertNotIn("ahead", t.sweep(1001))
        self.assertNotIn("evidence dated ahead", scheduler.build_activity(t.con, int(t.e + 1001 * H))[0][1])
        self.assertNotIn("ahead", L(2).sweep(1))

    def test_a_hold_is_taken_off_the_quiet_time_of_the_last_evidence_that_counts(self):
        t = L(2)
        t.at("FDE", dict(PUSH), 0.5)
        t.at("FDE", dict(PUSH), 1000)
        t.at("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "x"}, 1)
        t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 4)
        self.assertNotIn("STALLED", [x["event"]["kind"] for x in scheduler.due("T", t.s, int(t.e + 5.4 * H))])          # the sweep's rule
        self.assertEqual(t.at("Scheduler", {"kind": "STALLED"}, 5.4), "rejected")                                      # the machine's rule, asked on its own
        t.sweep(5.5)
        self.assertEqual(t.kinds("STALLED"), ["STALLED"])

    def test_a_new_stage_starts_with_no_evidence_of_the_one_before(self):
        t = L(3)
        t.at("FDE", dict(PUSH), 1000)
        t.at("CI", {"kind": "PR_CLOSED_UNMERGED"}, 1)
        self.assertEqual((t.s["stage"], t.s["evidence_times"], t.s["evidence_ts"]), (2, [], None))
        self.assertNotIn("ahead", t.sweep(1.5))

    def test_a_row_stored_before_this_reads_its_one_time(self):
        t = XT(2)
        t.do("FDE", dict(PUSH))
        st = dict(t._st, context={k: v for k, v in t._st["context"].items() if k != "evidence_times"})
        e = view(st)["evidence_ts"]
        self.assertEqual(scheduler.quiet_for(view(st), e + H), H)
        XE.decide(st, "Scheduler", {"kind": "STALLED"}, e + 2 * H)


if __name__ == "__main__":
    unittest.main()
