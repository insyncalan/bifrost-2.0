"""Row 2178 (Bifrost 2.0, headless pipeline): a stale or empty facts or log file must not unlock the live exit tick, and auto stamp keeps its state per write and refuses bad inputs.
Stub runner, stub KV, tmp dirs, fake write/send commands. No live KV, no network, no real state, no real clock beyond the file times of the tmp files."""
import datetime
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import auto_stamp_tick as tick  # noqa: E402
import exit_tick_run  # noqa: E402
from bifrost import auto_stamp, ready  # noqa: E402
from test_g11_auto_stamp import BODY, CODES, H  # noqa: E402
from test_defect_2214 import StubKV, fact, lint, PY, LOGGER  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
REFUSED = "REFUSED: --apply needs 3 clean dry runs in a row"
OK_TEXT = "exit_tick tickets=2 checked=1 jobs=1 written=0 not_checked=0"


class Runner:
    def __init__(self, rc=0, text=OK_TEXT):
        self.rc, self.text, self.calls = rc, text, []

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        return self.rc, self.text


class ExitRun(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []

    def p(self, n):
        return os.path.join(self.sd, n)

    def clock(self):
        return datetime.datetime.now(DUBAI)

    def stamp(self, minutes_ago=0):
        return (self.clock() - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M")

    def seed(self, entries):
        with open(self.p("exit-tick-runs.jsonl"), "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in entries))

    def dry(self, ts=None, **kw):
        return dict({"ts": ts or self.stamp(1), "mode": "dry", "rc": 0, "summary": "exit-tick-run x tickets=2 checked=1 jobs=1 written=0 not_checked=0 exit=0"}, **kw)

    def inputs(self, facts='[{"ticket": "1"}]', tickets='[{"ticket": "1"}]', age_min=0):
        for name, text in (("exit-facts.json", facts), ("exit-tickets.json", tickets)):
            if text is not None:
                with open(self.p(name), "w") as f:
                    f.write(text)
                t = time.time() - age_min * 60
                os.utime(self.p(name), (t, t))

    def go(self, args=(), runner=None):
        runner = runner or Runner()
        self.out.clear()
        rc = exit_tick_run.main(["--state-dir", self.sd] + list(args), runner=runner, now=self.clock, out=self.out.append)
        return rc, runner

    def test_a_stale_or_empty_input_keeps_apply_locked(self):
        # the 2020 stub: three dry rc 0 lines from 2020, fresh inputs
        self.inputs()
        self.seed([self.dry("2020-01-01 00:00")] * 3)
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
        self.assertNotIn("--apply", r.calls[0])
        self.assertTrue(self.out[0].startswith(REFUSED) or self.out[0].startswith("NOT CHECKED"), self.out)
        # a stale line among fresh ones, and a line with no readable ts, also lock
        for bad in (self.dry("2020-01-01 00:00"), self.dry("x"), self.dry(self.stamp(31))):
            self.seed([self.dry(), self.dry(), bad])
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 2, (bad, self.out))
            self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", r.calls[0])
        # facts=[] (empty), a stale facts file, an empty or stale tickets file, a missing facts file
        self.seed([self.dry()] * 3)
        for kw in ({"facts": "[]"}, {"facts": ""}, {"facts": None}, {"tickets": "[]"}, {"tickets": None}, {"facts": '[{"a": 1}]', "age_min": 31}):
            for n in ("exit-facts.json", "exit-tickets.json"):
                if os.path.exists(self.p(n)):
                    os.remove(self.p(n))
            self.inputs(**kw)
            rc, r = self.go(["--apply"])
            self.assertEqual((rc, r.calls), (2, []), (kw, self.out))
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in self.out), (kw, self.out))

    def test_a_dry_run_with_nothing_checkable_is_never_clean(self):
        # row 2365: ALL rows NOT CHECKED (checked=0) = rc 2, never clean
        self.inputs()
        for text in ("exit_tick tickets=2 checked=0 jobs=0 written=0 not_checked=2", "NOT CHECKED: ticket 1: x\nexit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1"):
            for _ in range(3):
                rc, r = self.go([], Runner(0, text))
                self.assertEqual(rc, 2, (text, self.out))
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 2, (text, self.out))
            self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", r.calls[0])
            os.remove(self.p("exit-tick-runs.jsonl"))
        # the reader alone: a log line with not_checked>0 and checked=0, or a NOT CHECKED summary, rc 0, is not clean
        for summary in ("exit-tick-run t tickets=2 checked=0 jobs=0 written=0 not_checked=3 exit=0", "NOT CHECKED: x"):
            self.seed([self.dry(), self.dry(), self.dry(summary=summary)])
            self.assertFalse(exit_tick_run.clean_dry_runs(self.p("exit-tick-runs.jsonl"), now=self.clock()), summary)

    def test_one_not_checked_row_among_checked_ones_is_clean(self):
        # row 2365 (Alan 17-12 ~01:05 "yes on row 2178"): a NOT CHECKED row is logged and skipped
        self.inputs()
        for text in ("exit_tick tickets=2 checked=1 jobs=1 written=0 not_checked=3", "NOT CHECKED: ticket 1: x\n" + OK_TEXT):
            for _ in range(3):
                rc, r = self.go([], Runner(0, text))
                self.assertEqual(rc, 0, (text, self.out))
                self.assertTrue(any("NOT CHECKED" in x or "not_checked=3" in x for x in self.out), self.out)
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 0, (text, self.out))
            self.assertEqual(r.calls[-1][-1], "--apply")
            os.remove(self.p("exit-tick-runs.jsonl"))
        summary = "exit-tick-run t tickets=2 checked=1 jobs=0 written=0 not_checked=3 exit=0"
        self.seed([self.dry(), self.dry(), self.dry(summary=summary)])
        self.assertTrue(exit_tick_run.clean_dry_runs(self.p("exit-tick-runs.jsonl"), now=self.clock()))

    def test_fresh_clean_dry_lines_still_unlock_apply(self):
        self.inputs()
        self.seed([self.dry(self.stamp(20)), self.dry(self.stamp(10)), self.dry(self.stamp(0))])
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(r.calls), 1)
        self.assertEqual(r.calls[0][-1], "--apply")
        # the count rule is unchanged: 2 fresh lines are not enough
        self.seed([self.dry(), self.dry()])
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
        self.assertNotIn("--apply", r.calls[0])
        # a stated other age (30 minutes by default): a 40 minute old line is fine with --max-age-minutes 60
        self.seed([self.dry(self.stamp(40))] * 3)
        rc, r = self.go(["--apply", "--max-age-minutes", "60"])
        self.assertEqual(rc, 0, self.out)


class Stamp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.lines = []

    def facts(self, items):
        with open(self.p("facts.json"), "w") as f:
            json.dump(items, f)
        return self.p("facts.json")

    def cmds(self, fail_for=None):
        code = "import sys;d=sys.stdin.read();(%s);open(sys.argv[1],'a').write(d+'\\n');print('{\"ok\": true}')" % ("sys.exit(3) if %r in d else None" % fail_for if fail_for else "None")
        return ["--write-cmd", json.dumps([PY, "-c", code, self.p("w.log")]), "--send-cmd", json.dumps([PY, "-c", LOGGER, self.p("s.log")])]

    def tick(self, *args):
        return tick.main(list(args), out=self.lines.append, opener=lambda: StubKV())

    def live(self, f, *extra, requester="me", fail_for=None):
        return self.tick("--facts", f, "--state", self.p("st.json"), "--kv", "--live", "--requester", requester, *self.cmds(fail_for), *extra)

    def three_dry(self, f):
        for _ in range(3):
            self.tick("--facts", f, "--state", self.p("st.json"), "--kv")

    def state(self):
        with open(self.p("st.json")) as f:
            return json.load(f)

    def test_state_is_saved_after_each_write(self):
        f = self.facts([fact("9"), fact("8")])
        self.three_dry(f)
        # the second write fails: the first key is in the state file, the second is not, and the failure is printed as failed
        self.lines.clear()
        self.assertEqual(self.live(f, fail_for='"ticket": "8"'), 2)
        self.assertEqual(len(self.state()["done"]), 1)
        self.assertTrue(all("|9|" in k for k in self.state()["done"]), self.state())
        self.assertFalse([x for x in self.lines if x.startswith("stamp 8") and "failed" not in x], self.lines)
        self.assertTrue([x for x in self.lines if x.startswith("stamp 8") and "failed" in x and "not written" in x], self.lines)
        self.assertTrue([x for x in self.lines if x.startswith("stamp 9: hash")], self.lines)
        self.assertTrue(any("written=1" in x for x in self.lines), self.lines)
        # a failing save: the save before the first write works, the next one fails; the second stamp is not written, no traceback
        os.remove(self.p("st.json"))
        for p in ("w.log", "s.log"):
            if os.path.exists(self.p(p)):
                os.remove(self.p(p))
        self.three_dry(f)
        real, calls = tick.save_state, []

        def flaky(path, st):
            calls.append(1)
            if len(calls) == 2:
                raise IsADirectoryError("boom")
            return real(path, st)
        self.lines.clear()
        with mock.patch.object(tick, "save_state", flaky):
            rc = self.live(f)
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(len(self.state()["done"]), 1)
        with open(self.p("w.log")) as f:
            self.assertEqual(len(f.read().splitlines()), 1)      # the second stamp was not written: its key could not be saved first
        self.assertTrue(any(x.startswith("NOT CHECKED: the state file was not written") for x in self.lines), self.lines)
        self.assertTrue([x for x in self.lines if x.startswith("stamp 8") and "failed" in x], self.lines)

    def test_auto_stamp_refuses_the_four_bad_inputs(self):
        # 1: no lint codes (expected is only READY, the only result READY ok)
        self.assertEqual(auto_stamp.drive({"9": {"body": BODY, "lint": [{"code": "READY", "ok": True}], "expected": ["READY"], "lead": "x"}})["items"], [])
        with self.assertRaisesRegex(ValueError, "not checked"):
            auto_stamp.stamp_decision(BODY, H, [{"code": "READY", "ok": True}], ["READY"], ticket="9", lead="x")
        # 2: a ticket that is not exactly ASCII digits without a leading zero
        for bad in ("012", "", " 12", "12 ", "1a", "T-1", "١٢", True, 0, -3, "0"):
            rep = auto_stamp.drive({bad: {"body": BODY, "lint": lint(), "expected": CODES, "lead": "x"}})
            self.assertEqual((rep["items"], len(rep["not_checked"])), ([], 1), bad)
        for good in ("12", 12):
            rep = auto_stamp.drive({good: {"body": BODY, "lint": lint(), "expected": CODES, "lead": "x"}})
            self.assertEqual(len(rep["items"]), 1, good)
        # 3: an empty Five items section
        empty = "Intro\n\n## Five items\n\n## Words\nx\n"
        self.assertEqual(ready.five_items_hash(empty), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        rep = auto_stamp.drive({"9": {"body": empty, "lint": lint(), "expected": CODES, "lead": "x"}})
        self.assertEqual((rep["items"], len(rep["not_checked"])), ([], 1))
        with self.assertRaisesRegex(ValueError, "not checked"):
            auto_stamp.stamp_decision(empty, ready.five_items_hash(empty), lint(), CODES, ticket="9", lead="x")
        # 4: a blank --requester, with everything else right, refuses live and writes nothing
        f = self.facts([fact("9")])
        self.three_dry(f)
        for blank in (" ", "", "\t\n"):
            self.lines.clear()
            self.assertEqual(self.live(f, requester=blank), 2, blank)
            self.assertTrue(any(x.startswith("not checked: --live needs --requester") for x in self.lines), self.lines)
        self.assertFalse(os.path.exists(self.p("w.log")))


if __name__ == "__main__":
    unittest.main()
