"""G11 V1 gap: the pickup digest has a caller (AP1 to AP5). tools/pickup_tick_run.py calls digest_send.send_digest once per run with the plan from --plan, dry by default.
Every call is a fake: no live KV, no GitHub, no Dum-E, no sender, no real clock, no crontab."""
import datetime
import json
import os
import re
import shlex
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bifrost import db, digest_send, notifier, pickup  # noqa: E402

NOW = datetime.datetime(2026, 12, 2, 16, 40, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
DOC = json.dumps({"rows": [{"ticket": "1", "action": "pick"}]})
PLAN = {"entries": [], "shortfall": [["LeadA", 7, 3, "the queue is empty"], ["LeadB", None, None, "not checked: the Build count of this lead was not read"]]}
DEADLINE = "DL-1"


def tool():
    import pickup_tick_run
    return pickup_tick_run


class Sender:
    def __init__(self):
        self.sent = []

    def __call__(self, to, text, key):
        self.sent.append((to, text, key))


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.queue = self.write("queue.json", ["1"])
        self.plan = self.write("plan.json", PLAN)
        self.out = []
        self.calls = []
        self.con = db.migrate(db.connect())
        self.addCleanup(self.con.close)

    def write(self, name, value):
        p = os.path.join(self._t.name, name)
        with open(p, "w") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        return p

    def seed_clean(self):
        with open(os.path.join(self.state, "pickup-tick-runs.jsonl"), "w") as f:
            for _ in range(3):
                f.write(json.dumps({"ts": "2026-12-02 10:00", "mode": "dry", "rc": 0, "clean": True}) + "\n")

    def run_tool(self, extra=(), digest=None, sender=None, plan=True):
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup, as relayed"]
        if plan:
            a += ["--plan", self.plan, "--digest-deadline", DEADLINE]
        return tool().main(a + list(extra), run=lambda argv, timeout, env: (0, DOC), now=NOW, out=self.out.append, digest=digest, sender=sender, con=self.con)

    def record(self, **kw):
        self.calls.append(kw)
        return {"dry": kw.get("dry"), "messages": [], "sent": []}


class Caller(Base):
    def test_one_digest_call_per_run_dry_by_default(self):
        s = Sender()
        self.run_tool(digest=lambda deadline, now, **kw: self.record(deadline=deadline, now=now, **kw), sender=s)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["plan"], PLAN)
        self.assertEqual(self.calls[0]["deadline"], DEADLINE)
        self.assertIs(self.calls[0]["dry"], True)
        self.run_tool(sender=s)      # the real send_digest, dry: nothing is sent and no outbox row is written
        self.assertEqual(s.sent, [])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)

    def test_apply_sends_one_message_per_line(self):
        self.seed_clean()
        s = Sender()
        rc = self.run_tool(["--apply"], sender=s)
        lines = pickup.digest_lines(PLAN)
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(s.sent), len(lines))
        self.assertEqual([t for _, t, _ in s.sent], [notifier._text(digest_send.TICKET, ln, DEADLINE) for ln in lines])
        rows = self.con.execute("SELECT ticket FROM outbox").fetchall()
        self.assertEqual({r[0] for r in rows}, {"digest"})
        self.assertEqual(len(rows), len(lines))
        self.assertIn(rc, (0, 1, 2))

    def test_no_plan_is_not_checked_and_sends_nothing(self):
        s = Sender()
        for bad in ("not json", json.dumps({"entries": []}), json.dumps([1])):
            self.out.clear()
            self.plan = self.write("bad.json", bad)
            self.run_tool(digest=lambda deadline, now, **kw: self.record(**kw), sender=s)
            self.assertEqual(len([x for x in self.out if x.startswith("NOT CHECKED: digest not sent")]), 1, bad)
        self.out.clear()
        self.plan = os.path.join(self._t.name, "missing.json")
        self.run_tool(digest=lambda deadline, now, **kw: self.record(**kw), sender=s)
        self.assertEqual(len([x for x in self.out if x.startswith("NOT CHECKED: digest not sent")]), 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(s.sent, [])

    def test_honesty_check_passes_on_the_branch(self):
        """The two things the honesty gate looks at, for the files of this row, by reading the source (no git: the engine job checkout is depth 1)."""
        for path in (os.path.join(ROOT, "engine", "tests", "test_g11_v1_digest_caller.py"), os.path.join(ROOT, "tools", "pickup_tick_run.py")):
            with open(path) as f:
                body = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body), path)
        with open(os.path.join(ROOT, "engine", "tests", "test_g11_v1_digest_caller.py")) as f:
            self.assertEqual(len(re.findall(r"(?m)^    def test_", f.read())), 9)      # the 9 tests of this file are all still there

    def test_without_plan_nothing_is_called(self):
        self.run_tool(digest=lambda deadline, now, **kw: self.record(**kw), plan=False)
        self.assertEqual(self.calls, [])
        self.assertFalse([x for x in self.out if "digest" in x])

    def test_a_bad_sender_result_is_one_not_checked_line(self):
        for bad in (None, 5, "x", [1], {"messages": 5}, {"messages": None}, {}, {"messages": [1, 2]}):
            self.out.clear()
            self.run_tool(digest=lambda deadline, now, _b=bad, **kw: _b)
            got = [x for x in self.out if x.startswith("NOT CHECKED: digest not sent")]
            self.assertEqual(len(got), 1, repr(bad))

    def test_refused_and_stopped_runs_send_no_digest(self):
        s = Sender()
        hook = lambda deadline, now, **kw: self.record(**kw)      # noqa: E731
        self.run_tool(["--apply", "--quote", ""], digest=hook, sender=s)      # blank quote: REFUSED (row 2132: no dry-run count any more)
        self.assertTrue([x for x in self.out if x.startswith("REFUSED")])
        self.out.clear()
        self.seed_clean()
        with open(os.path.join(self.state, "pickup-tick.stop"), "w") as f:
            f.write("")
        self.run_tool(["--apply"], digest=hook, sender=s)      # stopped
        self.assertTrue([x for x in self.out if "stopped" in x])
        self.assertEqual(self.calls, [])
        self.assertEqual(s.sent, [])

    def test_print_cron_emits_plan_and_deadline(self):
        base = ["--print-cron", "--state-dir", self.state, "--checkout", "/x/co", "--python", "/x/py", "--queue", self.queue, "--quote", "q"]
        out = []
        tool().main(base + ["--plan", self.plan, "--digest-deadline", "dead line; $x"], out=out.append)
        line = out[1]
        self.assertIn("--plan " + shlex.quote(os.path.abspath(self.plan)), line)
        self.assertIn("--digest-deadline " + shlex.quote("dead line; $x"), line)
        self.assertNotIn("--apply", line)
        out = []
        tool().main(base, out=out.append)
        self.assertNotIn("--plan", out[1])
        self.assertNotIn("--digest-deadline", out[1])


class Words(Base):
    def test_the_digest_lines_are_the_approved_words(self):
        self.run_tool()
        lines = pickup.digest_lines(PLAN)
        want = digest_send.send_digest(DEADLINE, 0, plan=PLAN)["messages"]
        self.assertEqual(want, [notifier._text("digest", ln, DEADLINE) for ln in lines])
        printed = [x for x in self.out if x in want]
        self.assertEqual(printed, want)      # each digest message is printed once, as the sender module made it
        other = [x for x in self.out if x not in want]
        self.assertTrue(all(x.startswith("pickup-tick-run ") or not x.startswith("digest") for x in other))


if __name__ == "__main__":
    unittest.main()
