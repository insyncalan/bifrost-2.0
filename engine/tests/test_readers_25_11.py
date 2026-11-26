"""25-11: defects the readers of my commits found and I reproduced (agents on b22d0a9, b254bfc, a3b09b1; Lang's lists 1 and 3a): a hold is taken off only for the time spent in this stage and after the
last evidence or chase; the build report says what the sweep will send; a far expiry does not stop a report; a wait is typed; a loop cannot count an event that does not exist.
LIMIT: a pin's reason is still free text."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, scheduler  # noqa: E402
from bifrost.common import pin_text  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}


def at(t, ts, by, ev):
    t.ts = int(ts) - 60                                                          # do() adds 60 s
    t.do(by, ev)
    return t


def kinds(t, now):
    return [e["event"]["kind"] for e in scheduler.due("T", t.s, int(now))]


class HoldClock(unittest.TestCase):
    def test_a_hold_carried_into_a_new_stage_counts_only_from_that_stages_start(self):
        for clear in (CLEAR, {"kind": "RESUME", "reason": "r"}):                     # a signed SET_HOLD ends with a reason (RR:126)
            t = XT(3)                                                               # DR16 (25-11): a held row goes down, not up (was: 1 to 2)
            at(t, t.ts + 60, "Head", HOLD)
            at(t, t.ts + 10 * H, "CI", {"kind": "PR_CLOSED_UNMERGED"})
            since = t.s["stage_since"]
            at(t, since + 600, "Head", clear)                                       # 10 minutes of the hold were in stage 2
            self.assertEqual(t.s["flags"]["paused_in_stage"], 600, clear)
            self.assertNotIn("CHASE", kinds(t, since + 600 + 2 * H - 601))
            self.assertIn("CHASE", kinds(t, since + 600 + 2 * H))

    def test_a_hold_is_taken_off_the_quiet_clock_only_after_the_last_evidence(self):
        t = XT(2)
        since = t.s["stage_since"]
        at(t, since + H, "Head", HOLD)
        at(t, since + 3 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})           # evidence while held
        at(t, since + 4 * H, "Head", CLEAR)
        self.assertEqual(scheduler.quiet_for(t.s, since + 5 * H), H)                   # 2 h since the evidence, 1 h of it held

    def test_a_hold_before_the_first_chase_does_not_delay_the_second(self):
        t = XT(2)
        since = t.s["stage_since"]
        at(t, since + 600, "Head", HOLD)
        at(t, since + 600 + 5 * H, "Head", CLEAR)
        first = since + 5 * H + 2 * H
        for e in scheduler.due("T", t.s, first):
            if e["event"]["kind"] in ("STALLED", "CHASE"):
                at(t, first, e["signed_by"], e["event"])
        self.assertEqual(t.s["flags"]["last_chase_ts"], first)
        self.assertNotIn("CHASE", kinds(t, first + 2 * H - 1))
        self.assertIn("CHASE", kinds(t, first + 2 * H))

    def test_a_hold_after_the_first_chase_does_delay_the_second_by_its_own_length(self):
        t = XT(2)
        since = t.s["stage_since"]
        first = since + 2 * H
        for e in scheduler.due("T", t.s, first):
            if e["event"]["kind"] in ("STALLED", "CHASE"):
                at(t, first, e["signed_by"], e["event"])
        at(t, first + 600, "Head", HOLD)
        at(t, first + 600 + H, "Head", CLEAR)
        self.assertNotIn("CHASE", kinds(t, first + 3 * H - 1))
        self.assertIn("CHASE", kinds(t, first + 3 * H))

    def test_a_second_hold_word_does_not_restart_the_hold(self):
        t = XT(2)
        at(t, t.s["stage_since"] + H, "Head", HOLD)
        start = t.s["held"]["since"]
        self.assertIsNotNone(t.refused("Head", {"kind": "HOLD", "reason": "again"}))
        self.assertEqual((t.s["held"]["since"], t.s["held"]["by"]), (start, "Head"))


class Report(unittest.TestCase):
    def test_the_build_report_says_chased_only_when_the_sweep_sends_a_chase(self):
        z = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0}
        t = XT(2)
        since = t.s["stage_since"]
        for n, h in ((1, 2), (2, 5)):
            at(t, since + h * H, "CI", dict(z, kind="BUILD_LOG", n=n))
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        now = since + 7 * H
        self.assertEqual([e["event"]["kind"] for e in scheduler.due("T", t.s, now)], ["STAGE_RETURN"])
        self.assertEqual([c for _, _, c in scheduler.build_activity(con, now)], [False])
        self.assertEqual([c for _, _, c in scheduler.build_activity(con, since + 2 * H + 60)], [True])


class Crashes(unittest.TestCase):
    def test_a_far_expiry_is_shown_and_stops_no_report(self):
        for far in (253402300800, 99999999999999, 2 ** 53 - 1):
            self.assertIn(f"until {far} s", pin_text({"pinned": {"owner": "Head", "reason": "r", "expires": far}}, 1_700_000_000))

    def test_the_cli_refuses_what_is_not_plain_digits(self):
        for bad in ("²", "٣", "1e9", "+5", " 5", ""):
            con = db.migrate(db.connect())
            for n, (by, ev, ts) in enumerate(XT(3).log):
                ledger.submit(con, {"ticket": "1500", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
            self.assertNotEqual(cli.main(["correct", "1500", "3", "--reason", "keep", "--by", "w", "--pin", "--expires", bad, "--apply"], con=con, engine=XE, out=lambda s: None, now=1_700_100_000), 0, repr(bad))

    def test_a_wait_is_typed(self):
        ok = {"kind": "SET_WAITING_ON", "target": "#1594", "since": 1, "set_by": "Head"}
        for bad in ({"since": []}, {"since": {}}, {"since": "soon"}, {"since": 1.5}, {"since": True}, {"since": -1}, {"target": {}}, {"target": "  "}, {"set_by": {}}, {"set_by": " "}, {"set_by": ""}):      # who set it is words in the documents, not a role
            self.assertIsNotNone(XT(2).refused("Head", dict(ok, **bad)), bad)
        self.assertIsNone(XT(2).refused("Head", ok))

    def test_a_hold_needs_words(self):
        for bad in ({"why": " "}, {"release_condition": ""}, {"release_condition": "  "}):
            self.assertIsNotNone(XT(2).refused("Head", dict(HOLD, **bad)), bad)


class LoopData(unittest.TestCase):
    def test_the_machine_refuses_a_loop_it_cannot_run(self):
        for change, word in (({"counts": ["NO_SUCH_EVENT"]}, "NO_SUCH_EVENT"), ({"cap": "3"}, "cap"), ({"cap": 0}, "cap"), ({"cap": 2.5}, "cap"), ({"escalate_to": "Wanda"}, "escalate_to"), ({"escalate_to": None}, "escalate_to"),
                             ({"resolved_by": []}, "resolved_by"), ({"resolved_by": ["CI"]}, "resolved_by"), ({"resolved_by": ["Head", "Wanda"]}, "resolved_by"), ("drop cap", "cap is missing")):
            self.refused(change, word)

    def refused(self, change, word):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for f in (ROOT / "rulesets").glob("*.json"):
            shutil.copy(f, d)
        p = Path(d) / "PT_MAP_CI.json"
        rs = json.loads(p.read_text())
        if change == "drop cap":
            rs["loop"].pop("cap")
        else:
            rs["loop"].update(change)
        p.write_text(json.dumps(rs))
        with self.assertRaises(RuntimeError) as e:
            XEngine(d)
        self.assertIn(word, str(e.exception), change)


if __name__ == "__main__":
    unittest.main()
