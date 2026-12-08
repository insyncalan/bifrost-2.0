"""Row 2179: live_gates_run and live_gates_write defects. Stub inputs and tmp dirs only: no KV, no GitHub, no dume."""
import datetime
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import live_gates_run  # noqa: E402
import live_gates_write  # noqa: E402
from bifrost import live_gates as lg  # noqa: E402

START = 1800000000
CLOCK_NOW = START + 0.75
BIFROST, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
HEAD = "a" * 40


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout, env):
        self.calls.append(list(argv))
        return 0, ""

    def writers(self):
        return [c for c in self.calls if c[1].endswith("live_gates_write.py")]

    def collectors(self):
        return [c for c in self.calls if c[1].endswith("gh_facts_collect.py")]


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.home = self._t.name
        self.state = os.path.join(self.home, "state")
        os.makedirs(self.state)
        self.d = os.path.join(self.home, "wo", "state", "gh-facts")
        os.makedirs(self.d)
        self.lines = []

    def put(self, name, text):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def entry(self, t, at=START, state="open"):
        return {"ticket": t, "read_at": iso(at), "pr_state": state}

    def go(self, argv=(), state=None):
        fake = Fake()
        rc = live_gates_run.main(["--state-dir", state or self.state] + list(argv), run=fake, clock=lambda: CLOCK_NOW, out=self.lines.append, home=self.home)
        return rc, fake


class StateFiles(Base):
    def test_state_file_failures_are_not_checked_rc_2(self):
        good = self.put("1001-aaaaaaaa.json", json.dumps({"1001": self.entry("1001")}))
        cases = {
            "2001-deep.json": "[" * 100000,
            "2002-bom.json": "﻿" + json.dumps({"2002": self.entry("2002")}),
            "2003-list.json": json.dumps([self.entry("2003")]),
            "2004-corrupt.json": "not json {",
            "2005-future.json": json.dumps({"2005": self.entry("2005", at=START + 10 ** 9)}),
            "2006-second.json": json.dumps({"6": self.entry("6"), "7": {"ticket": "7", "read_at": "garbage", "pr_state": "open"}}),
        }
        for n, t in cases.items():
            self.put(n, t)
        rc, fake = self.go()
        self.assertEqual(rc, 2)
        for n in cases:
            self.assertTrue(any(l.startswith("NOT CHECKED:") and n in l for l in self.lines), (n, self.lines))
        self.assertEqual([c[c.index("--facts") + 1] for c in fake.writers()], [good])      # the good file is still judged
        # a missing --state-dir is rc 2
        self.lines.clear()
        rc, fake = self.go(state=os.path.join(self.home, "nope"))
        self.assertEqual((rc, fake.calls), (2, []))

    def test_every_value_of_a_file_is_judged(self):
        self.put("3001-mixed.json", json.dumps({"6": self.entry("6"), "7": self.entry("7", state="closed")}))
        rc, fake = self.go()
        self.assertEqual(fake.writers(), [])
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED:") and "3001-mixed.json" in l for l in self.lines), self.lines)

    def test_two_files_for_one_row_are_not_checked_and_not_written(self):
        self.put("4001-aaaaaaaa.json", json.dumps({"4001": self.entry("4001")}))
        self.put("4001-bbbbbbbb.json", json.dumps({"4001": self.entry("4001")}))
        rc, fake = self.go()
        self.assertEqual(fake.writers(), [])
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED:") and "4001" in l for l in self.lines), self.lines)

    def test_a_dry_run_writes_no_facts_file(self):
        rc, fake = self.go()
        self.assertEqual(len(fake.collectors()), 2)
        self.assertTrue(all("--write" not in c for c in fake.collectors()), fake.collectors())
        rc, fake = self.go(["--apply"])
        self.assertTrue(all("--write" in c for c in fake.collectors()), fake.collectors())

    def test_a_valid_state_file_is_still_written_2179(self):
        p = self.put("5001-aaaaaaaa.json", json.dumps({"5001": self.entry("5001")}))
        rc, fake = self.go(["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual([c[2:] for c in fake.writers()], [["--kv", "--facts", p, "--apply"]])
        self.assertFalse(any(l.startswith("NOT CHECKED") for l in self.lines), self.lines)


def row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x", title="t"), **kw)


def facts(**kw):
    f = dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_author="Builder",
             checks=dict(runs=[["Tests passed", "success", 5], ["Scan", "success", 5], ["bifrost-point-map", "success", 5]], statuses=[["argos", "success", 5]]),
             reads=[dict(id=1, user=dict(login="Reader"), body="READ 12 aaaaaaaa APPROVE (Reader, x)", created_at="2020-01-01T00:00:00Z")])
    f.update(kw)
    return f


class Kvl:
    """get() and a guard.write that works once (the live_gates write) and then raises (the gate_results write)."""
    def __init__(self, rw):
        self.r, self.rev, self.b, self.log_path, self.n = rw, 7, "B", "L", 0
        outer = self

        class G:
            async def write(self, b, key, new, **kw):
                outer.n += 1
                if outer.n > 1:
                    raise RuntimeError("write failed")
                outer.r = new
                return 8
        self.guard = G()

    def get(self, t):
        return (self.r, self.rev)

    def _run(self, c):
        import asyncio
        return asyncio.run(c)


class Writer(unittest.TestCase):
    def test_a_failed_gate_write_is_rc_2(self):
        out, rc = live_gates_write.lines(Kvl(row()), {"1": facts()}, apply=True)
        self.assertEqual(rc, 2, out)
        self.assertEqual(sum("gate_results NOT CHECKED" in l for l in out), 1, out)

    def test_the_pass_needs_the_row_repo(self):
        for bad in ("evil/other", "", 5, None, " insyncalan/clark", "INSYNCALAN/CLARK"):
            new, notes = lg.live_gates_patch(row(), facts(repo=bad), 1700000000)
            self.assertIsNone(new, bad)
            self.assertTrue(notes and notes[0].startswith(("REFUSED", "NOT CHECKED")), (bad, notes))
        for ok in (CLARK, BIFROST):
            self.assertIsNotNone(lg.live_gates_patch(row(), facts(repo=ok), 1700000000)[0], ok)
        new, notes = lg.live_gates_patch(row(repo=CLARK), facts(repo=BIFROST), 1700000000)      # the row's repo differs
        self.assertIsNone(new)
        self.assertTrue(notes and notes[0].startswith("REFUSED"), notes)
        self.assertIsNotNone(lg.live_gates_patch(row(repo=BIFROST), facts(repo=BIFROST), 1700000000)[0])


if __name__ == "__main__":
    unittest.main()
