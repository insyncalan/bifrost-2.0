"""Defect 2139 part 1: tools/exit_facts_run.py, the scheduled producer of DIR/exit-facts.json (gh_facts_collect, then exit_facts --write).
Fixtures only: temp folders, an injected runner, stubbed readers. No ~/wo/state, no network, no KV, no Dum-E."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402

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
            if "--write" in argv:
                for t, f in self.facts.items():
                    with open(os.path.join(d, "%s-%s.json" % (t, H[:8])), "w") as fh:
                        json.dump({t: f}, fh)
            return 0, "collected"
        lines = []
        rc = exit_facts.main(argv[2:], out=lines.append, tickets_reader=lambda r, d: ({"2139": {"ready_for_qa": SIG}}, []), changed_reader=lambda head: ["tests/test_defect_2139.py::test_a"])
        return rc, "\n".join(lines)


class Producer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.bodies = os.path.join(self.d, "bodies.json")
        json.dump({"2139": BODY}, open(self.bodies, "w"))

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
        got = json.load(open(path))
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
        self.assertEqual(json.load(open(os.path.join(self.d, "exit-facts.json"))), {})      # no entry: the exit tick cannot move the row

    def test_a_held_lock_or_stop_file_runs_nothing(self):
        open(os.path.join(self.d, "exit-facts.stop"), "w").close()
        fake = Fake(gh())
        rc, lines = self.go(fake, "--apply")
        self.assertEqual((rc, fake.calls), (0, []))

    def test_a_collector_that_raises_is_not_checked(self):
        def boom(argv, timeout, env):
            raise OSError("x")
        rc, lines = self.go(boom, "--apply")
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines))


if __name__ == "__main__":
    unittest.main()
