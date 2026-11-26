"""Box 9.5 (docs/bifrost-2.0-build-plan-24-11.md:167): "Facts only: a failed check is recorded "not checked", never "no change"."
Two failed-check sites of scheduler.look_event that no 9.5 file drove (fresh check of the box on ce7c6a2, agents-26-11/o-9-5, 26-11 12:0x Dubai):
scheduler.py:288-289 (a look whose fields the machine would refuse: "the check gave <field> that is missing or no such value") and scheduler.py:282-283
(a look that cannot be stored: "the check gave what cannot be stored: <why>"). With :288 made 'if False:' the look is handed to the machine as it is, the
machine refuses it, and NOTHING is recorded (collect_logs: accepted 0, rejected 1, no BUILD_LOG): that mutant survived test_facts_9_5_26_11, test_9_5b_26_11
and nine scheduler/log modules (mut/run2-S16-17.txt). Each test drives the site, asserts the exact words, one BUILD_LOG taken False, the machine's text
'not checked', no decision, nothing said of a check that ran; at 6 h the Head is told NOT CHECKED (log 1 is missing), never a stop."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
DECISIONS = ("STAGE_RETURN", "BUILD_NOT_CHECKED", "BUILD_STAYS", "BUILD_KEPT", "BUILDER_RELEASED")
SAID_OF_A_CHECK_THAT_RAN = re.compile(r"(?i:no change|unchanged|nothing (?:has )?changed|not changed|no activity|already applied|dry run|imported)|\bOK\b")
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}
NO_TESTS_RUN = {k: v for k, v in ZERO.items() if k != "tests_run"}

WRONG = (      # look -> the exact reason (scheduler.py:289)
    (dict(ZERO, commits_since_last=-1), "the check gave commits_since_last that is missing or no such value"),
    (NO_TESTS_RUN, "the check gave tests_run that is missing or no such value"),
    (dict(ZERO, lines_added=True), "the check gave lines_added that is missing or no such value"),
    (dict(ZERO, branch_exists="yes"), "the check gave branch_exists that is missing or no such value"),
    (dict(ZERO, pr_number=0), "the check gave pr_number that is missing or no such value"),
    (dict(ZERO, branch_ts="10:00"), "the check gave branch_ts that is missing or no such value"),
)
UNSTORABLE = (      # look -> the exact reason (scheduler.py:283)
    (dict(ZERO, tests_run=float("nan")), "the check gave what cannot be stored: ValueError: Out of range float values are not JSON compliant: nan"),
    (dict(ZERO, extra={1, 2}), "the check gave what cannot be stored: TypeError: Object of type set is not JSON serializable"),
)


class BadLook(unittest.TestCase):
    def start(self):
        self.con = db.migrate(db.connect())
        t = XT(2)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        self.since, self.first = t.s["stage_since"], len(t.log)

    def events(self, by):
        return [json.loads(r[0]) for r in self.con.execute("SELECT event FROM events WHERE signed_by=? AND seq>? ORDER BY seq", (by, self.first))]

    def snapshot(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])

    def decisions(self):
        return [(e["kind"], e.get("why") or e.get("reason")) for e in self.events("Scheduler") if e["kind"] in DECISIONS]

    def look_once(self, look):
        self.start()
        scheduler.run_once(self.con, self.since + 2 * H, XE)
        res = scheduler.collect_logs(self.con, self.since + 2 * H, lambda _: dict(look), XE)
        return res

    def recorded_not_checked(self, res, why):
        self.assertEqual(res, {"accepted": 1, "duplicate": 0, "rejected": 0})
        self.assertEqual(self.events("CI"), [{"kind": "BUILD_LOG", "taken": False, "reason": why}])
        self.assertEqual([(l["taken"], l["text"], l["reason"], l["delta"]) for l in self.snapshot()["context"]["build_logs"]], [(False, "not checked", why, None)])
        self.assertNotIn("No activity", json.dumps(self.snapshot()))
        self.assertEqual(self.decisions(), [])
        for _, _, x in scheduler.report_lines(self.con):
            self.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(x), x)

    def test_scheduler_289_a_look_the_machine_would_refuse_is_recorded_not_checked_never_lost(self):
        for look, why in WRONG:
            with self.subTest(why=why):
                self.recorded_not_checked(self.look_once(look), why)

    def test_scheduler_283_a_look_that_cannot_be_stored_is_recorded_not_checked_never_lost(self):
        for look, why in UNSTORABLE:
            with self.subTest(why=why):
                self.recorded_not_checked(self.look_once(look), why)

    def test_scheduler_289_bad_looks_all_build_long_are_told_not_checked_at_6_h_never_a_stop(self):
        self.start()
        for h in range(1, 7):
            scheduler.run_once(self.con, self.since + h * H, XE)
            scheduler.collect_logs(self.con, self.since + h * H, lambda _: dict(ZERO, commits_since_last=-1), XE)
        why = "the check gave commits_since_last that is missing or no such value"
        self.assertEqual(self.events("CI"), [{"kind": "BUILD_LOG", "taken": False, "reason": why}] * 5)
        self.assertEqual(self.decisions(), [("BUILD_NOT_CHECKED", "log 1 is missing")])
        nc = [x for _, _, x in scheduler.report_lines(self.con) if "NOT CHECKED" in x]
        self.assertEqual(nc, ["ticket T: Head: build NOT CHECKED at 6 h (log 1 is missing); the build is not stopped, the decision is the Head's"])
        self.assertEqual((self.snapshot()["context"]["stage"], self.con.execute("SELECT stage FROM tickets").fetchone()[0]), (2, 2))

    def test_control_a_good_zero_look_is_no_activity(self):
        """The control: the words above come from the bad field alone; the same look with its fields right is a taken zero log."""
        res = self.look_once(ZERO)
        self.assertEqual(res["accepted"], 1)
        self.assertEqual([(l["taken"], l["text"]) for l in self.snapshot()["context"]["build_logs"]], [(True, "No activity")])


if __name__ == "__main__":
    unittest.main()
