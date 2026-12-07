"""Row 2201: the pickup tick and the cron wrapper do not turn a blocked queue, a skipped row or a missing input into a pass.
Nothing real is started: the pickup_path call is handed in, the wrapper runs against stub scripts in a temp folder."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

NOW = datetime.datetime(2026, 12, 7, 8, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))


def doc(*actions, reads=()):
    return json.dumps({"head": "a" * 40, "queue_lines": [], "not_checked_reads": list(reads),
                       "rows": [{"ticket": str(i + 1), "action": a, "skipped": "no" if a == "skip" else ""} for i, a in enumerate(actions)]}, indent=1)


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.queue = os.path.join(self._t.name, "queue.json")
        with open(self.queue, "w") as f:
            json.dump(["1", "2"], f)
        self.lines, self.calls = [], []

    def tick(self, answer, apply=False, extra=()):
        import pickup_tick_run

        def fake(argv, timeout, env):
            self.calls.append(argv)
            return answer
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup 1, relayed 07-12 08:00"] + list(extra)
        if apply:
            a.append("--apply")
        self.lines = []
        return pickup_tick_run.main(a, run=fake, now=NOW, out=self.lines.append)

    def nc(self):
        return [x for x in "\n".join(self.lines).splitlines() if x.startswith("NOT CHECKED")]


class Defect2201(Base):
    def test_a_blocked_queue_exits_2(self):
        for apply in (False, True):
            rc = self.tick((2, doc("skip", "skip")), apply=apply)
            self.assertEqual(rc, 2, apply)
            self.assertEqual(len(self.nc()), 1, self.lines)
        # an unreadable answer (no json document) is blocked too, never a pass
        rc = self.tick((0, "something else\n"))
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.nc()), 1, self.lines)

    def test_every_row_decided_exits_0(self):
        rc = self.tick((0, doc("pick", "resume")))
        self.assertEqual(rc, 0)
        self.assertEqual(self.nc(), [])

    def test_a_row_skipped_for_a_known_reason_is_a_decision_and_not_exit_2(self):
        reasons = ["not picked: no free slot (limit 8)", "stopped: only the claim lead A may re-enter this ticket (caller B)",
                   "claim lead A is not the KV row owner B", "held: controls", "stage 3, not 1"]
        for why in reasons:
            body = json.loads(doc("skip", "pick"))
            body["rows"][0]["skipped"] = why
            self.calls.clear()
            rc = self.tick((1, json.dumps(body, indent=1)))
            self.assertEqual(rc, 1, why)      # pickup_path's own rc is kept, no NOT CHECKED line is added
            self.assertEqual(self.nc(), [], why)
            self.assertTrue(any("picked=1 skipped=1 exit=1" in x for x in self.lines), self.lines)
        # a failed entry check whose gates were read (unmet depends, a clash) is a decision too
        for gate, why in (("depends", "77 is not merged"), ("file_clash", "clashes with row 9 on a.py")):
            body = json.loads(doc("skip", "pick"))
            body["rows"][0]["skipped"] = "entry check failed (blocked): " + why
            body["rows"][0]["check"] = {"result": "fail", "failing": [{"check": gate, "why": why}]}
            self.assertEqual(self.tick((1, json.dumps(body))), 1, gate)
        self.assertEqual(self.nc(), [])

    def test_a_row_the_run_could_not_decide_exits_2_and_the_picks_are_kept(self):
        for why, extra in (("NOT CHECKED: the open-prs input is not wholly readable: the row is not moved", None),
                           ("not picked", [{"ticket": "1", "failing": [{"check": "file_clash", "why": "not checked: open pull requests not read"}]}])):
            body = json.loads(doc("skip", "pick"))
            body["rows"][0]["skipped"] = why
            if extra:
                body["rows"][0]["queue_skipped"] = extra
            rc = self.tick((1, json.dumps(body, indent=1)))
            self.assertEqual(rc, 2, why)
            self.assertEqual(len(self.nc()), 1, self.lines)
            self.assertEqual(len([x for x in "\n".join(self.lines).splitlines() if '"action": "pick"' in x]), 1)
            self.assertTrue(any("picked=1 skipped=1 exit=2" in x for x in self.lines), self.lines)

    def test_a_missing_input_exits_2_with_no_plan(self):
        empty = os.path.join(self._t.name, "empty.json")
        open(empty, "w").close()
        locked = os.path.join(self._t.name, "locked.json")
        with open(locked, "w") as f:
            f.write("{}")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o600)
        for path in (os.path.join(self._t.name, "gone.json"), empty, locked):
            if path == locked and os.access(locked, os.R_OK):
                continue      # (root can read it: that case is not testable here)
            self.calls.clear()
            rc = self.tick((0, doc("pick")), extra=["--claims", path])
            self.assertEqual(rc, 2, path)
            self.assertEqual(self.calls, [], "pickup_path must not run: no plan")
            self.assertEqual(len(self.nc()), 1, self.lines)
            self.assertNotIn('"rows"', "\n".join(self.lines))

    def test_the_wrapper_keeps_and_logs_the_rc(self):
        ck = os.path.join(self._t.name, "ck")
        os.makedirs(os.path.join(ck, "tools"))
        for name, body in (("pickup_inputs.py", "exit 0\n"), ("pickup_tick_run.py", "echo 'NOT CHECKED: stub'\nexit 2\n")):
            with open(os.path.join(ck, "tools", name), "w") as f:
                f.write(body)
        env = dict(os.environ, PICKUP_STATE=self.state, PICKUP_CHECKOUT=ck, PICKUP_PYTHON="/bin/sh", PICKUP_QUOTE="pickup 1, relayed 07-12 08:00")
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "pickup_cron.sh")], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED: stub", r.stdout)
        lines = [x for x in r.stdout.splitlines() if x.startswith("pickup-cron ")]
        self.assertEqual(len(lines), 1, r.stdout)
        self.assertIn("rc=2", lines[0])

class FailOpen2201(Base):
    """a row or a document the run cannot read is NOT CHECKED rc 2, never rc 0 and never a traceback"""

    def setUp(self):
        super().setUp()
        self.queue2 = self.queue

    def _doc(self, rows):
        return json.dumps({"head": "a" * 40, "queue_lines": [], "not_checked_reads": [], "rows": rows}, indent=1)

    def _bad(self, answer, apply=False):
        rc = self.tick(answer, apply=apply)
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(len(self.nc()), 1, self.lines)

    def test_no_rows_or_fewer_rows_than_the_queue_is_not_checked(self):
        self._bad((0, self._doc([])))
        self._bad((0, self._doc([{"ticket": "1", "action": "pick"}])))      # 2 tickets in the queue, 1 row

    def test_a_row_with_no_action_an_error_or_an_upper_case_skip_with_not_checked_is_not_checked(self):
        for row in ({"ticket": "2", "skipped": "NOT CHECKED: x"}, {"ticket": "2", "action": "SKIP", "skipped": "NOT CHECKED: x"},
                    {"ticket": "2", "action": "error", "skipped": "NOT CHECKED: x"}, {"ticket": "2", "action": "error"}, {"ticket": "2"}):
            self._bad((0, self._doc([{"ticket": "1", "action": "pick"}, row])))

    def test_an_empty_held_reason_and_an_unreadable_claim_are_not_checked(self):
        for why in ("held: ", "held:", "stopped: claim is unreadable"):
            self._bad((0, self._doc([{"ticket": "1", "action": "pick"}, {"ticket": "2", "action": "skip", "skipped": why}])))

    def test_a_malformed_queue_skipped_or_check_is_not_checked_never_a_traceback(self):
        for extra in ({"queue_skipped": "oops"}, {"queue_skipped": 7}, {"queue_skipped": {"a": 1}}, {"check": "x"}, {"check": ["x"]},
                      {"queue_skipped": [{"failing": "x"}]}, {"check": {"failing": 5}}):
            row = dict({"ticket": "2", "action": "skip", "skipped": "not picked: no free slot"}, **extra)
            self._bad((0, self._doc([{"ticket": "1", "action": "pick"}, row])))

    def test_a_mixed_run_stays_2_and_a_fully_decided_run_stays_0(self):
        slot = {"ticket": "2", "action": "skip", "skipped": "not picked: no free slot (limit 8)"}
        self._bad((0, self._doc([slot, {"ticket": "3", "action": "skip", "skipped": "NOT CHECKED: x"}])))
        self._bad((1, self._doc([{"ticket": "1", "action": "pick"}, slot, {"ticket": "3", "action": "skip", "skipped": "held: "}])))
        rc = self.tick((0, self._doc([{"ticket": "1", "action": "pick"}, slot])))
        self.assertEqual((rc, self.nc()), (0, []))


if __name__ == "__main__":
    unittest.main()
