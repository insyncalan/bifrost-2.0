"""Defect 2139 part 1: tools/exit_facts_run.py, the scheduled producer of DIR/exit-facts.json (gh_facts_collect, then exit_facts --write).
Fixtures only: temp folders, an injected runner, stubbed readers. No ~/wo/state, no network, no KV, no Dum-E."""
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402
import gh_facts_collect  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
H = "a" * 40
BODY = "Row 2139\nDoD-1 | the producer | engine/tests/test_defect_2139.py::Producer::test_a"
SIG = {"head": H, "pr": 7, "ticket": "2139", "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00"}


def gh(ticket="2139"):
    return {ticket: {"ticket": ticket, "pr": 7, "head_sha": H, "head8": H[:8], "read_at": "2026-12-06T21:00:00+04:00", "repo": BIFROST,
                     "approvals": {"pr": 7, "sha": H, "tests": "pass", "scan": "pass", "read_approve_head": "not checked"}}}


class Fake:
    """the injected runner: the collector call writes the facts files it is told to, the exit_facts call runs the real exit_facts.main on stubbed readers"""

    def __init__(self, facts=None):
        self.facts, self.calls = facts or {}, []

    def __call__(self, argv, timeout, env):
        self.calls.append(argv)
        tool = os.path.basename(argv[1])
        if tool == "gh_facts_collect.py":
            d = argv[argv.index("--out-dir") + 1]
            stub = type("Stub", (), {"open_prs": lambda self: {"status": "done", "detail": {"prs": [], "count": 0, "complete": True, "result_rows_cut": False}}})()
            crc = gh_facts_collect.main(argv[2:], client=stub, rows=lambda: {}, out=lambda l: None)      # the REAL flag parser: a drifting flag is rc 2 here, so the tests go red
            if crc != 0:
                return crc, "collector flags refused"
            if "--write" in argv:
                for t, f in self.facts.items():
                    with open(os.path.join(d, "%s-%s.json" % (t, H[:8])), "w") as fh:
                        json.dump({t: f}, fh)
            return 0, "collected"
        lines = []
        rc = exit_facts.main(argv[2:], out=lines.append, tickets_reader=lambda r, d: ({"2139": {"ready_for_qa": SIG}}, []), changed_reader=lambda head: ["tests/test_defect_2139.py::test_a"])
        return rc, "\n".join(lines)


class Producer(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(self.d, name)) as fh:
            return json.load(fh)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.bodies = os.path.join(self.d, "bodies.json")
        with open(self.bodies, "w") as fh:
            json.dump({"2139": BODY}, fh)

    def args(self, *extra):
        return ["--state-dir", self.d, "--runlog", os.path.join(self.d, "runlog.jsonl"), "--db", os.path.join(self.d, "ledger.db"), "--bodies", self.bodies, *extra]

    def go(self, fake, *extra):
        lines = []
        rc = exit_facts_run.main(self.args(*extra), run=fake, out=lines.append)
        return rc, lines

    def test_the_producer_writes_exit_facts_json(self):      # AP1: ONE file (exit_facts writes one, not two)
        fake = Fake(gh())
        rc, lines = self.go(fake, "--apply")
        path = os.path.join(self.d, "exit-facts.json")
        self.assertTrue(os.path.isfile(path), lines)
        self.assertEqual(rc, 0, lines)
        with open(path) as fh:
            got = json.load(fh)
        self.assertEqual((sorted(got), got["2139"]["head"], got["2139"]["pre_ci"]), (["2139"], H, {"head": H, "result": "pass"}))
        self.assertIn(BIFROST, fake.calls[0])      # collector first, for bifrost-2.0
        self.assertEqual(os.path.basename(fake.calls[1][1]), "exit_facts.py")

    def test_dry_by_default_writes_no_facts_file(self):
        fake = Fake(gh())
        rc, lines = self.go(fake)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))
        self.assertTrue(all("--write" not in c for c in fake.calls))

    def test_missing_facts_are_not_checked(self):      # AP5
        fake = Fake({})
        rc, lines = self.go(fake, "--apply")
        text = "\n".join(lines)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: 2139: no gh facts file of this ticket", text)
        self.assertEqual(self.load("exit-facts.json"), {})      # no entry: the exit tick cannot move the row

    def test_a_held_lock_or_stop_file_runs_nothing(self):
        open(os.path.join(self.d, "exit-facts.stop"), "w").close()
        fake = Fake(gh())
        rc, lines = self.go(fake, "--apply")
        self.assertEqual((rc, fake.calls), (0, []))

    def test_a_held_lock_is_one_line_exit_0_and_runs_nothing(self):
        with open(os.path.join(self.d, "exit-facts-run.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fake = Fake(gh())
            rc, lines = self.go(fake, "--apply")
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertEqual(len(lines), 1)
        self.assertIn("holds the lock", lines[0])

    def test_collector_exit_1_still_runs_exit_facts_with_one_not_checked_line(self):
        class One(Fake):
            def __call__(self, argv, timeout, env):
                rc, text = Fake.__call__(self, argv, timeout, env)
                return (1, "pr 9 refused") if os.path.basename(argv[1]) == "gh_facts_collect.py" else (rc, text)
        fake = One(gh())
        rc, lines = self.go(fake, "--apply")
        text = "\n".join(lines)
        self.assertEqual([os.path.basename(c[1]) for c in fake.calls], ["gh_facts_collect.py", "exit_facts.py"])
        self.assertEqual(sum(1 for l in lines if l.startswith("NOT CHECKED: exit facts run: collector exit 1")), 1, text)
        self.assertIn("stale", text)

    def test_a_collector_timeout_is_not_checked_exit_2_exit_facts_not_run(self):
        calls = []

        def slow(argv, timeout, env):
            calls.append(argv)
            raise subprocess.TimeoutExpired(argv, timeout)
        rc, lines = self.go(slow, "--apply")
        self.assertEqual((rc, len(calls)), (2, 1))
        self.assertTrue(any("NOT CHECKED" in l and "timeout after 600 s" in l for l in lines), lines)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))

    def test_first_dry_run_exits_2_gh_dir_missing_and_makes_the_lock_file(self):
        rc, lines = self.go(Fake(gh()))
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), lines)
        self.assertTrue(os.path.exists(os.path.join(self.d, "exit-facts-run.lock")))      # made even when dry
        self.assertFalse(os.path.exists(os.path.join(self.d, "gh-facts")))

    def test_real_run_closes_stdin(self):
        rc, text = exit_facts_run.real_run([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"], 20, dict(os.environ))
        self.assertEqual((rc, text.strip()), (0, "''"))

    def test_a_collector_that_raises_is_not_checked(self):
        def boom(argv, timeout, env):
            raise OSError("x")
        rc, lines = self.go(boom, "--apply")
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines))


class Bodies(unittest.TestCase):
    """part 1, bodies step: DIR/exit-bodies.json is made from an injected read_body(ticket) unless --bodies FILE is given"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.read = []

    def load(self, name):
        with open(os.path.join(self.d, name)) as fh:
            return json.load(fh)

    def reader(self, bodies):
        def read_body(t):
            self.read.append(t)
            if t not in bodies:
                raise OSError("no such ticket")
            return bodies[t]
        return read_body

    def go(self, fake, read_body, *extra):
        lines = []
        argv = ["--state-dir", self.d, "--runlog", os.path.join(self.d, "runlog.jsonl"), "--db", os.path.join(self.d, "ledger.db"), *extra]
        rc = exit_facts_run.main(argv, run=fake, out=lines.append, read_body=read_body)
        return rc, lines

    def test_bodies_file_is_written_from_the_injected_reader(self):
        rc, lines = self.go(Fake(gh()), self.reader({"2139": BODY}), "--apply")
        self.assertEqual(self.load("exit-bodies.json"), {"2139": BODY})
        self.assertEqual((rc, self.read), (0, ["2139"]), lines)
        self.assertEqual(self.load("exit-facts.json")["2139"]["head"], H)

    def test_a_body_that_cannot_be_read_is_not_checked_and_left_out(self):
        rc, lines = self.go(Fake(gh()), self.reader({}), "--apply")
        text = "\n".join(lines)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: 2139: ticket body not read (OSError)", text)
        self.assertEqual(self.load("exit-bodies.json"), {})
        self.assertEqual(self.load("exit-facts.json"), {})

    def test_bodies_file_given_means_no_read_and_nothing_written(self):
        given = os.path.join(self.d, "mine.json")
        with open(given, "w") as fh:
            json.dump({"2139": BODY}, fh)
        rc, lines = self.go(Fake(gh()), self.reader({"2139": "other"}), "--apply", "--bodies", given)
        self.assertEqual((rc, self.read), (0, []), lines)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))
        self.assertEqual(self.load("mine.json"), {"2139": BODY})

    def test_dry_writes_no_bodies_file(self):
        self.go(Fake(gh()), self.reader({"2139": BODY}))
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))

    def test_no_reader_default_is_not_checked_exit_2(self):
        lines = []
        os.makedirs(os.path.join(self.d, "wo"))
        argv = ["--state-dir", self.d, "--runlog", "r", "--db", "d", "--apply", "--wo-dir", os.path.join(self.d, "wo")]
        rc = exit_facts_run.main(argv, run=Fake(gh()), out=lines.append)      # no dume_store.py in the fixture wo dir
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: no ticket reader", "\n".join(lines))
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))


class RunlogContract(unittest.TestCase):
    def test_a_line_shaped_like_feed_counters_is_accepted(self):      # engine/bifrost/feed.py:129 trigger_log keys
        import exit_tick
        line = {"events": 1, "trigger": {"READY_FOR_QA": 1}, "trigger_log": [
            {"name": "READY_FOR_QA", "ticket": "2139", "head_sha": H, "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00", "evidence": "https://github.com/%s/pull/7" % BIFROST, "event_id": "github:pr:7:ready:%s:2026-12-06" % H}]}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "runlog.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps(line) + "\n")
            got = exit_tick._runlog_events(p)
            sig, why = exit_tick._signal_of(got["2139"], "2139")
        self.assertEqual(sig, {"head": H, "pr": 7, "ticket": "2139", "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00"}, why)


if __name__ == "__main__":
    unittest.main()
