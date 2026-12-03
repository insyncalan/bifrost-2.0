"""Row 2054 (AP1-AP4), FIFO group 1 part T1: check_goal_lines, check_loop_stops, pre_ci and qa_submit refuse a non-regular input file (a FIFO, a symlink, a folder) through exit_tick.open_regular before they open it,
with the line they already print for an unreadable input and exit 2, instead of blocking in open() for ever (a cron-run tool that hangs). A missing file and a valid file behave as before.
Every run is a subprocess under a 5 second timeout, so a regression fails fast (the child is killed) instead of hanging CI."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "engine" / "tests" / "fixtures"
GOALS_GOOD = (FIX / "goals" / "good.md").read_text(encoding="utf-8")
LOOPS_GOOD = (FIX / "loop_stops" / "good.md").read_text(encoding="utf-8")
ORDER = json.dumps({"ticket": "T1", "need": {}, "lines": []})
BAD_JSON = "{bad"
BAD_JSON_WHY = "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"
GOAL_LINE = "/goal my open PR is merged and run_tests exits 0 on main, or stop after 60 turns"
GOALS_OUT = "".join("goal %s (%s): %s\n" % (s, v, g) for s, v, g in (
    ("builder-1", "2.1.325", GOAL_LINE), ("builder-2", "2.1.325", GOAL_LINE), ("builder-3", "2.1.332", GOAL_LINE), ("builder-4", "2.1.310", GOAL_LINE),
    ("builder-nomerge", "any", "/goal my PR has a read APPROVE on its head and CI green, or stop after 60 turns"),
    ("reader", "any", "/goal Done when every PR listed in ~/wo/queue.md has a READ line sent on its exact head sha and queue.md has no open [ ] row, or stop after 60 turns"),
    ("main-fix", "any", "/goal Done when the fix PR is merged and python3 dev/tools/core_select.py --check exits 0 on origin/main, or stop after 60 turns"),
    ("plan-docs", "any", "/goal Done when the docs PR is merged and the plan row is ticked on main with its evidence line (file and test, or a run id), or stop after 60 turns")))
LOOPS_OUT = "ok: 5 jobs, each with an iteration cap, a budget cap, a circuit breaker, a stop signal and a state place\n"
FACTS_ERR = "ValueError: the facts need head and base_sha as full shas\n"


def run(tool, args):
    """(rc, stdout, stderr) of tools/TOOL run as a subprocess from the repo root; a hang fails the test."""
    try:
        p = subprocess.run([sys.executable, str(ROOT / "tools" / tool)] + args, cwd=str(ROOT), capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s hung for 5 seconds on a non-regular input file (open() blocked)" % tool) from None
    return p.returncode, p.stdout, p.stderr


class Fifo(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name)
        os.mkfifo(self.d / "ff")
        os.symlink(self.d / "ff", self.d / "ln")
        os.mkdir(self.d / "dd")
        self.paths = {"fifo": str(self.d / "ff"), "symlink to a fifo": str(self.d / "ln"), "folder": str(self.d / "dd"), "missing file": str(self.d / "nn"),
                      "symlink to a regular file": str(self.d / "lr")}
        (self.d / "rr").write_text("{}")
        os.symlink(self.d / "rr", self.d / "lr")

    def put(self, name, text):
        p = self.d / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def one_line(self, tool, args, path, nc=True):
        """rc 2, no traceback, exactly one printed line that names the file (with nc: a `not checked` line), under 5 seconds."""
        t0 = time.monotonic()
        rc, out, err = run(tool, args)
        self.assertLess(time.monotonic() - t0, 5)
        lines = (out + err).splitlines()
        self.assertEqual(rc, 2, "%s %s: rc %s %r" % (tool, path, rc, lines))
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(lines), 1, "%s %s: %r" % (tool, path, lines))
        self.assertIn(os.path.basename(path), lines[0])
        if nc:
            self.assertIn("not checked", lines[0].lower())
        return lines[0]

    def fifo(self, tool, make_args, nc=True, text="ff is not a regular file"):
        line = self.one_line(tool, make_args(self.paths["fifo"]), self.paths["fifo"], nc)
        self.assertIn(text, line)      # the open_regular text where the tool prints it, else the tool's own unreadable-input form: no new words

    def others(self, tool, make_args):
        """a symlink to a fifo, a symlink to a regular file, a folder, a missing file."""
        for kind in ("symlink to a fifo", "symlink to a regular file", "folder", "missing file"):
            self.one_line(tool, make_args(self.paths[kind]), self.paths[kind], nc=False)

    def same(self, tool, make_args, cases):
        """cases: (name, text, rc, stdout, stderr), the output the tool gave before this change."""
        for name, text, rc, out, err in cases:
            p = self.put(name, text)
            self.assertEqual(run(tool, make_args(p)), (rc, out % {"p": p}, err % {"p": p}), "%s %s" % (tool, name))

    def test_check_goal_lines_refuses_a_fifo(self):
        self.fifo("check_goal_lines.py", lambda p: [p], text="could not be read (OSError)")
        self.others("check_goal_lines.py", lambda p: [p])

    def test_check_goal_lines_a_valid_file_is_unchanged(self):
        self.same("check_goal_lines.py", lambda p: [p], [("a.md", GOALS_GOOD, 0, GOALS_OUT, ""), ("b.md", "", 2, "", "not checked: %(p)s holds no goals table\n"),
                  ("c.md", "no table here\n", 2, "", "not checked: %(p)s holds no goals table\n")])

    def test_check_loop_stops_refuses_a_fifo(self):
        self.fifo("check_loop_stops.py", lambda p: [p], text="could not be read (OSError)")
        self.others("check_loop_stops.py", lambda p: [p])

    def test_check_loop_stops_a_valid_file_is_unchanged(self):
        self.same("check_loop_stops.py", lambda p: [p], [("a.md", LOOPS_GOOD, 0, LOOPS_OUT, ""), ("b.md", "", 2, "", "not checked: %(p)s holds no jobs table\n"),
                  ("c.md", "no table here\n", 2, "", "not checked: %(p)s holds no jobs table\n")])

    def test_pre_ci_refuses_a_fifo(self):
        a = lambda p: [p, "--repo", ".", "--no-gate"]      # noqa: E731
        self.fifo("pre_ci.py", a, nc=False)      # pre_ci's own form is `OSError: <text>`
        self.others("pre_ci.py", a)

    def test_pre_ci_a_valid_facts_file_is_unchanged(self):
        self.same("pre_ci.py", lambda p: [p, "--repo", ".", "--no-gate"], [("a.json", "{}", 2, "", FACTS_ERR), ("b.json", "[]", 2, "", FACTS_ERR),
                  ("c.json", BAD_JSON, 2, "", "JSONDecodeError: %s\n" % BAD_JSON_WHY)])

    def test_qa_submit_refuses_a_fifo(self):
        facts = self.put("tf.json", "{}")
        a = lambda p: [p, "--db", str(self.d / "ok.db"), "--ticket-facts", facts]      # noqa: E731
        self.fifo("qa_submit.py", a)
        self.others("qa_submit.py", a)

    def test_qa_submit_a_valid_order_file_is_unchanged(self):
        facts = self.put("tf.json", "{}")
        self.same("qa_submit.py", lambda p: [p, "--db", str(self.d / "ok.db"), "--ticket-facts", facts], [
            ("a.json", ORDER, 2, "", "not checked: no need of the ticket (needs ticket (the order's), row and facts)\n"),
            ("b.json", "[]", 2, "", "not checked: the order needs ticket, need (an object) and lines (a list of objects)\n"),
            ("c.json", BAD_JSON, 2, "", "not checked: %s\n" % BAD_JSON_WHY)])

    def test_qa_submit_ticket_facts_refuses_a_fifo(self):
        order = self.put("or.json", ORDER)
        a = lambda p: [order, "--db", str(self.d / "ok.db"), "--ticket-facts", p]      # noqa: E731
        self.fifo("qa_submit.py", a)
        self.others("qa_submit.py", a)

    def test_qa_submit_a_valid_ticket_facts_file_is_unchanged(self):
        order = self.put("or.json", ORDER)
        self.same("qa_submit.py", lambda p: [order, "--db", str(self.d / "ok.db"), "--ticket-facts", p], [
            ("a.json", "{}", 2, "", "not checked: no need of the ticket (needs ticket (the order's), row and facts)\n"),
            ("b.json", "[]", 2, "", "not checked: no need of the ticket (needs ticket (the order's), row and facts)\n"),
            ("c.json", BAD_JSON, 2, "", "not checked: no need of the ticket (%s)\n" % BAD_JSON_WHY)])

    def test_qa_submit_kv_refuses_a_fifo(self):
        self.fifo("qa_submit.py", lambda p: [p, "--kv"])
        self.others("qa_submit.py", lambda p: [p, "--kv"])


if __name__ == "__main__":
    unittest.main()
