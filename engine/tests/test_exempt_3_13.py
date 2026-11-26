"""Plan item 3.13: hold and waiting_on rows are exempt from the stage 0 assignment and from the stage 2 stop rule. Built for the rules that exist (3.1 and the third stage 2 check);
the reassignments of 3.11 are not built: their exemption comes with them. Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def kinds(t, h):
    return [e["event"]["kind"] for e in scheduler.due("T", t.s, t.s["stage_since"] + int(h * H))]


def logs(t):
    """CI's two logs of a build that says zero, at 2 h and 5 h (3.12); taken before the hold or the wait of `put`."""
    since = t.s["stage_since"]
    for n, h in ((1, 2), (2, 5)):
        t.ts = since + h * H
        t.do("CI", {"kind": "BUILD_LOG", "n": n, "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0})
    return t


def put(t, how):
    t.ts = t.s["stage_since"]
    if how in ("hold", "both"):
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
    if how in ("waiting_on", "both"):
        t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1594", "since": 1, "set_by": "Head"})
    if how == "stalled":
        t.ts += 2 * H                                                       # RR:133: not before the stage's 2 h
        t.do("Scheduler", {"kind": "STALLED"})
    if how == "active":
        t.do("FDE", {"kind": "ACTIVITY", "what": "a push"})
    return t


class Stage0(unittest.TestCase):
    def test_only_a_row_that_is_not_held_or_waiting_is_assigned(self):
        self.assertEqual({w: kinds(put(XT(), w), 30) for w in ("queued", "hold", "waiting_on", "both")},
                         {"queued": ["UNASSIGNED_ALERT"], "hold": [], "waiting_on": [], "both": []})

    def test_the_assignment_comes_when_the_wait_is_over(self):
        t = put(XT(), "waiting_on")
        t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "pushed"})
        self.assertEqual(kinds(t, 30), ["UNASSIGNED_ALERT"])


class Stage2(unittest.TestCase):
    def test_the_stop_rule_by_work_state(self):
        got = {w: kinds(logs(put(XT(2), w)) if w in ("queued", "active", "stalled") else put(logs(XT(2)), w), 30) for w in ("queued", "active", "stalled", "hold", "waiting_on", "both")}
        self.assertEqual(got, {"queued": ["STAGE_RETURN"], "active": ["STAGE_RETURN"], "stalled": ["STAGE_RETURN"], "hold": [], "waiting_on": [], "both": []})      # active at 30 h: its evidence is 30 h old

    def test_a_waiting_row_keeps_its_builder_and_stage_on_the_database_and_the_row_1523_case(self):
        t = put(logs(XT(2)), "waiting_on")
        t.do("Head", {"kind": "SET_HOLD", "why": "held by the Head", "release_condition": "#1602 pushed"})
        t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 2, "set_by": "Head"})
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "1523", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        now = t.s["stage_since"] + 30 * H
        self.assertEqual(scheduler.run_once(con, now, XE)["emitted"], 0)
        ledger.submit(con, {"ticket": "1523", "event": {"kind": "CLEAR_HOLD", "reason": "r"}, "signed_by": "Head", "order_ref": "c", "ts": now}, XE)
        scheduler.run_once(con, now + 30 * H, XE)                               # still waiting: no stop, the row stays
        self.assertEqual(tuple(con.execute("SELECT stage, work_state FROM tickets").fetchone()), (2, "waiting_on"))
        ledger.submit(con, {"ticket": "1523", "event": {"kind": "CLEAR_WAITING_ON", "reason": "r"}, "signed_by": "Head", "order_ref": "w", "ts": now + 30 * H}, XE)
        scheduler.run_once(con, now + 60 * H, XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 2)      # G13 (25-11): the clear of a wait asks for a fresh pair of logs
        for h in range(60, 72):
            scheduler.run_once(con, now + h * H, XE)
            scheduler.collect_logs(con, now + h * H, lambda _: {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}, XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 1)      # nothing holds it any more and two fresh logs say zero: the stop


if __name__ == "__main__":
    unittest.main()
