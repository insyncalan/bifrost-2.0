"""Row 1908: tools/live_gates_run.py, one scheduled run of the facts collector and the live gates writer. The subprocess call and the clock are handed in; nothing real is started, no KV, no GitHub, an empty HOME."""
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

START = 1800000000
CLOCK_NOW = START + 0.75      # the run start is cut to whole seconds
BIFROST = "insyncalan/bifrost-2.0"


def tool():
    import live_gates_run
    return live_gates_run


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Fake:
    """The handed-in subprocess call: records (argv, timeout, env); answers from `script` by tool name: (rc, text) or an exception to raise."""
    def __init__(self, script=None):
        self.calls, self.script = [], script or {}

    def __call__(self, argv, timeout, env):
        self.calls.append((list(argv), timeout, dict(env)))
        key = "collect:" + argv[argv.index("--repo") + 1] if argv[1].endswith("gh_facts_collect.py") else "write:" + argv[argv.index("--facts") + 1]
        v = self.script.get(key, (0, ""))
        if isinstance(v, BaseException):
            raise v
        return v

    def collectors(self):
        return [c for c in self.calls if c[0][1].endswith("gh_facts_collect.py")]

    def writers(self):
        return [c for c in self.calls if c[0][1].endswith("live_gates_write.py")]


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

    def facts(self, name, read_at, state="open"):
        p = os.path.join(self.d, name)
        t = name.split("-")[0]
        with open(p, "w") as f:
            json.dump({t: {"ticket": t, "read_at": iso(read_at), "pr_state": state}}, f)
        return p

    def run_tool(self, argv=(), fake=None):
        fake = fake or Fake()
        rc = tool().main(["--state-dir", self.state] + list(argv), run=fake, clock=lambda: CLOCK_NOW, out=self.lines.append, home=self.home)
        return rc, fake


class Run(Base):
    def test_one_run_collects_both_repos(self):
        rc, fake = self.run_tool()
        col = fake.collectors()
        self.assertEqual([c[0] for c in col], [[sys.executable, os.path.join(ROOT, "tools", "gh_facts_collect.py"), "--open", "--repo", r, "--out-dir", self.d] for r in ("code", BIFROST)])      # row 2179: a dry run gives the collector no --write
        self.assertEqual(rc, 0)
        _, fake_apply = self.run_tool(["--apply"])
        self.assertEqual([c[0] for c in fake_apply.collectors()], [[sys.executable, os.path.join(ROOT, "tools", "gh_facts_collect.py"), "--open", "--write", "--repo", r, "--out-dir", self.d] for r in ("code", BIFROST)])
        for first in ((2, ""), RuntimeError("boom"), subprocess.TimeoutExpired("x", 600)):
            fake = Fake({"collect:code": first})
            self.run_tool(fake=fake)
            self.assertEqual([c[0][c[0].index("--repo") + 1] for c in fake.collectors()], ["code", BIFROST])

    def test_only_open_files_of_this_run_reach_the_writer(self):
        a = self.facts("1001-aaaaaaaa.json", START)
        b = self.facts("1002-bbbbbbbb.json", START + 5)
        self.facts("1003-cccccccc.json", START - 1)
        self.facts("1004-dddddddd.json", START + 1, state="merged")
        with open(os.path.join(self.d, "1005-eeeeeeee.json"), "w") as f:
            f.write("not json {")
        rc, fake = self.run_tool()
        self.assertEqual([c[0] for c in fake.writers()], [[sys.executable, os.path.join(ROOT, "tools", "live_gates_write.py"), "--kv", "--facts", p] for p in (a, b)])
        self.assertIn("live gates run: 2 facts files of this run, 2 writer calls, apply no", self.lines)

    def test_dry_by_default_and_apply_reaches_each_writer_call(self):
        self.facts("1001-aaaaaaaa.json", START)
        self.facts("1002-bbbbbbbb.json", START)
        _, fake = self.run_tool()
        self.assertEqual(len(fake.writers()), 2)
        self.assertTrue(all("--apply" not in c[0] and "--by" not in c[0] for c in fake.calls))
        self.lines.clear()
        _, fake = self.run_tool(["--apply"])
        self.assertEqual([c[0].count("--apply") for c in fake.writers()], [1, 1])
        self.assertTrue(all("--by" not in c[0] for c in fake.calls))
        self.assertEqual(len(fake.calls), 4)      # only the 2 collector and the 2 writer calls
        self.assertIn("live gates run: 2 facts files of this run, 2 writer calls, apply yes", self.lines)

    def test_a_held_lock_starts_nothing(self):
        self.facts("1001-aaaaaaaa.json", START)
        with open(os.path.join(self.state, "live-gates-run.lock"), "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, fake = self.run_tool()
        self.assertEqual(rc, 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.lines, ["live gates run: another run holds the lock, nothing done"])

    def test_exit_codes_and_printed_lines(self):
        a = self.facts("1001-aaaaaaaa.json", START)
        b = self.facts("1002-bbbbbbbb.json", START)

        def go(script):
            self.lines.clear()
            return self.run_tool(fake=Fake(script))[0]
        self.assertEqual(go({}), 0)
        self.assertEqual(go({"collect:code": (1, "x: NOT CHECKED")}), 0)
        self.assertEqual(go({"write:" + a: (1, "REFUSED: a")}), 1)
        self.assertEqual(go({"collect:code": (2, ""), "write:" + a: (1, "")}), 2)
        self.assertEqual(go({"collect:" + BIFROST: RuntimeError("boom")}), 2)
        self.assertEqual(go({"collect:code": subprocess.TimeoutExpired("x", 600)}), 2)
        self.assertEqual(go({"write:" + b: (2, "")}), 2)
        self.assertEqual(go({"write:" + b: subprocess.TimeoutExpired("x", 120), "write:" + a: (1, "")}), 2)
        self.assertTrue(any(l.startswith("NOT CHECKED: live gates run: writer for %s did not finish: " % b) for l in self.lines))
        go({"collect:code": subprocess.TimeoutExpired("x", 600)})
        self.assertTrue(any(l.startswith("NOT CHECKED: live gates run: collector for code did not finish: ") for l in self.lines))
        go({"collect:code": (1, "line one\nline two"), "write:" + a: (0, "1001: no change")})
        for l in ("line one\nline two", "1001: no change"):
            self.assertIn(l, self.lines)

    def test_path_wo_dir_and_timeouts(self):
        _, fake = self.run_tool()
        wo = os.path.join(self.home, "wo")
        for argv, timeout, env in fake.calls:
            self.assertEqual(env["BIFROST_WO"], wo)
            self.assertEqual(env["PATH"].split(os.pathsep)[0], wo)
        self.assertEqual([c[1] for c in fake.collectors()], [600, 600])
        self.facts("1001-aaaaaaaa.json", START)
        other = os.path.join(self.home, "other-wo")
        _, fake = self.run_tool(["--wo-dir", other], Fake())
        self.assertEqual([c[1] for c in fake.writers()], [120])
        self.assertTrue(all(c[2]["BIFROST_WO"] == other and c[2]["PATH"].startswith(other + os.pathsep) for c in fake.calls))


class Cron(Base):
    def test_print_cron_gives_the_line_and_writes_nothing(self):
        before = sorted(os.listdir(self.home))
        fake = Fake()
        rc = tool().main(["--print-cron", "--state-dir", self.state, "--python", "/x/py", "--checkout", "/x/co"], run=fake, clock=lambda: CLOCK_NOW, out=self.lines.append, home=self.home)
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.lines), 2)
        self.assertTrue(self.lines[0].startswith("#"))
        line = self.lines[1]
        self.assertTrue(line.startswith("5,20,35,50 * * * * "))
        for part in ("/x/py", "/x/co/tools/live_gates_run.py", self.state, "live-gates-run.out"):
            self.assertIn(part, line)
        self.assertNotIn("--apply", "\n".join(self.lines))
        self.assertEqual(fake.calls, [])
        self.assertEqual(sorted(os.listdir(self.home)), before)
        self.assertEqual(os.listdir(self.state), [])
        # a record written at minute 5 is 600 s old at the feed minute 15, 1500 s after one missed run
        mins = [int(m) for m in line.split()[0].split(",")]
        feed = (0, 15, 30, 45)
        ages = [min((f - m) % 60 * 60 + 0 for m in mins) for f in feed]
        self.assertEqual(ages, [600] * 4)
        self.assertTrue(all(a + 900 < 1800 for a in ages))

    def test_the_install_doc_holds_the_nine_items(self):
        text = Path(ROOT, "docs", "live-gates-run-install.md").read_text()
        items = re.findall(r"^\d+\. (.*)$", text, re.M)
        self.assertEqual(len(items), 9)
        pins = ["origin/main", "wo/venv/bin/python", "dry run", "Jarvis or Wanda", "--apply", "deleting that line", "REST reads", "no open PR", "10 minutes"]
        for item, pin in zip(items, pins):
            self.assertIn(pin, item)
        self.assertIn("before", items[2])
        self.assertIn("Wanda", items[8])


class AbbrevTest(Base):
    """Row 2036 AP1: only full flag names; --a and --app never turn on --apply"""
    def test_abbreviated_apply_is_refused(self):
        self.facts("1001-aaaaaaaa.json", START)
        for flag in ("--a", "--app"):
            rc, fake = self.run_tool([flag])
            self.assertEqual(rc, 2, flag)
            self.assertEqual(fake.calls, [], flag)
            self.assertEqual(self.lines, [], flag)
        rc, fake = self.run_tool(["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(fake.writers()), 1)
        self.assertIn("--apply", fake.writers()[0][0])
        self.assertIn("live gates run: 1 facts files of this run, 1 writer calls, apply yes", self.lines)
        rc, fake = self.run_tool([])
        self.assertNotIn("--apply", " ".join(" ".join(c[0]) for c in fake.calls))


class TimeoutOutputTest(Base):
    """Row 2036 AP2 to AP4: a timed-out call keeps the text it printed (before the timeout line); no text = the old line only"""
    def expired(self, timeout, out=None, err=None):
        return subprocess.TimeoutExpired("x", timeout, output=out, stderr=err)

    def test_timed_out_collector_keeps_partial_output(self):
        fake = Fake({"collect:code": self.expired(600, b"partial one\nline two\n", b"err text\n")})
        rc, fake = self.run_tool(fake=fake)
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines[:2], ["partial one\nline two\nerr text", "NOT CHECKED: live gates run: collector for code did not finish: timeout after 600 s"])
        self.assertEqual([c[0][c[0].index("--repo") + 1] for c in fake.collectors()], ["code", BIFROST])
        self.assertEqual(self.lines.count("partial one\nline two\nerr text"), 1)
        fake = Fake({"collect:code": self.expired(600, "text out\n")})
        self.lines.clear()
        self.run_tool(fake=fake)
        self.assertEqual(self.lines[:2], ["text out", "NOT CHECKED: live gates run: collector for code did not finish: timeout after 600 s"])

    def test_timed_out_writer_keeps_partial_output(self):
        f = self.facts("1001-aaaaaaaa.json", START)
        fake = Fake({"write:" + f: self.expired(120, b"writer partial\n")})
        rc, fake = self.run_tool(["--apply"], fake=fake)
        self.assertEqual(rc, 2)
        i = self.lines.index("writer partial")
        self.assertEqual(self.lines[i + 1], "NOT CHECKED: live gates run: writer for %s did not finish: timeout after 120 s" % f)
        self.assertEqual(self.lines.count("writer partial"), 1)
        self.assertEqual(len(fake.writers()), 1)

    def test_timeout_without_output_prints_the_old_line(self):
        for kw in ({}, {"out": b""}, {"out": None, "err": b""}):
            fake = Fake({"collect:code": self.expired(600, **kw), "collect:" + BIFROST: (0, "")})
            self.lines.clear()
            rc, _ = self.run_tool(fake=fake)
            self.assertEqual(rc, 2)
            self.assertEqual(self.lines[0], "NOT CHECKED: live gates run: collector for code did not finish: timeout after 600 s")
            self.assertEqual(len([l for l in self.lines if "code" in l]), 1)


if __name__ == "__main__":
    unittest.main()
