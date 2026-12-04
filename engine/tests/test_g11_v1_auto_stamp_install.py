"""Row NEW-N14a (issue 2003): tools/auto_stamp_tick.py --print-cron, its safe reads of the facts and state files, and docs/auto-stamp-tick-install.md. No real tool run, KV, GitHub, wo.py, crontab or clock; every file is in a temp dir."""
import io
import json
import os
import re
import shlex
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import heartbeat  # noqa: E402
import auto_stamp_tick as tick  # noqa: E402
from test_g11_auto_stamp import BODY, CODES  # noqa: E402

DOC = os.path.join(HERE, "..", "..", "docs", "auto-stamp-tick-install.md")
DOC_PATHS = ["--facts", "/var/bifrost/auto-stamp-facts.json", "--state", "/var/bifrost/auto-stamp-state.json",
             "--heartbeats", "/var/bifrost/heartbeats.jsonl", "--checkout", "/opt/clark"]
NOT_READ_FACTS = "not checked: the facts file is not readable, nothing written"
NOT_READ_STATE = "not checked: the state file is not readable, nothing written"


def good_fact(ticket="9", failing=None):
    r = {c: c != failing for c in CODES + ["READY"]}
    return {"ticket": ticket, "body": BODY, "lead": "lead-a", "lint": [{"code": c, "ok": ok} for c, ok in r.items()], "expected": CODES}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.lines = []

    def run_tick(self, *args):
        return tick.main(list(args), out=self.lines.append)

    def cron(self, *extra):
        return self.run_tick("--print-cron", "--facts", self.p("f.json"), "--state", self.p("s.json"), "--heartbeats", self.p("hb.jsonl"), *extra)

    def write(self, name, text, mode="w"):
        with open(self.p(name), mode) as f:
            f.write(text)
        return self.p(name)

    def tree(self):
        return sorted(os.listdir(self.d))


class Cron(Base):
    def test_print_cron_prints_one_dry_line_and_writes_nothing(self):
        self.assertEqual(self.cron(), 0)
        q = shlex.quote
        tool = os.path.join(tick.CHECKOUT, "tools", "auto_stamp_tick.py")
        self.assertEqual(self.lines, [
            "# once, by hand, before installing the line below: mkdir -p %s" % q(self.d),
            "*/10 * * * * BIFROST_HEARTBEATS=%s flock -n %s timeout -k 10 120 python3 %s --facts %s --state %s >> %s 2>&1" % (
                q(self.p("hb.jsonl")), q(self.p("s.json.cron.lock")), q(tool), q(self.p("f.json")), q(self.p("s.json")), q(self.p("auto-stamp-tick.out")))])
        self.assertEqual(self.tree(), [])
        self.lines.clear()
        self.assertEqual(self.cron("--python", "/usr/bin/py thon", "--checkout", "/c k", "--logs-dir", "/l d"), 0)
        self.assertEqual(self.lines[0], "# once, by hand, before installing the line below: mkdir -p '/l d'")
        self.assertIn("'/usr/bin/py thon' '/c k/tools/auto_stamp_tick.py'", self.lines[1])
        self.assertTrue(self.lines[1].endswith(">> '/l d/auto-stamp-tick.out' 2>&1"))
        self.assertEqual(self.tree(), [])

    def test_print_cron_refuses_missing_paths_and_never_prints_live(self):
        full = ["--facts", "f", "--state", "s", "--heartbeats", "h"]
        for i in range(0, 6, 2):
            self.lines.clear()
            args = full[:i] + full[i + 2:]
            self.assertEqual(self.run_tick("--print-cron", *args), 2)
            self.assertEqual(self.lines, ["REFUSED: --print-cron needs --facts, --state and --heartbeats"])
        self.lines.clear()
        self.assertEqual(self.run_tick("--print-cron"), 2)
        self.assertEqual(self.lines, ["REFUSED: --print-cron needs --facts, --state and --heartbeats"])
        self.lines.clear()
        self.assertEqual(self.cron("--live", "--requester", "Req-Zq-9X", "--write-cmd", '["w"]', "--send-cmd", '["s"]'), 0)
        text = "\n".join(self.lines)
        self.assertEqual(len(self.lines), 2)
        for w in ("--live", "--requester", "--write-cmd", "--send-cmd", "Req-Zq-9X"):  # a value no path or tmpdir name can contain (the text holds absolute paths: a plain name like bob can be in one)
            self.assertNotIn(w, text)
        self.assertEqual(self.tree(), [])

    def test_cron_interval_equals_the_jobs_interval(self):
        self.cron()
        self.assertEqual(heartbeat.JOBS["auto_stamp_tick"]["interval"], 600)
        m = re.match(r"\*/(\d+) \* \* \* \* ", self.lines[1])
        self.assertEqual(int(m.group(1)) * 60, heartbeat.JOBS["auto_stamp_tick"]["interval"])


class Hostile(Base):
    def bad_inputs(self):
        """name -> maker(path); every unsafe or wrong-shape file"""
        def fifo(p):
            os.mkfifo(p)

        def folder(p):
            os.mkdir(p)

        def link(p):
            real = p + ".real"
            with open(real, "w") as f:
                f.write("[]")
            os.symlink(real, p)

        def big(p):
            with open(p, "wb") as f:
                f.truncate(70 * 1024 * 1024)

        def raw(data):
            def make(p):
                with open(p, "wb") as f:
                    f.write(data)
            return make
        return {"fifo": fifo, "folder": folder, "symlink": link, "70mb": big,
                "bad utf8": raw(b"[\xff\xfe]"), "nan": raw(b"[{\"ticket\": \"1\", \"body\": NaN}]"),
                "deep": raw(b"[" * 3000000), "wrong shape": raw(b'[1, 2]')}

    def test_unsafe_facts_files_are_not_checked(self):
        for name, make in self.bad_inputs().items():
            with self.subTest(name):
                p = self.p("facts-" + name)
                make(p)
                self.lines.clear()
                self.assertEqual(self.run_tick("--facts", p), 2)
                if name == "wrong shape":
                    self.assertEqual(self.lines, ["not checked: the facts file must be a list of {ticket, body, lead, lint, expected}, nothing written"])
                else:
                    self.assertEqual(self.lines, [NOT_READ_FACTS])
        for exc in (KeyboardInterrupt, SystemExit):
            orig = tick._read_json
            def boom(path, exc=exc):
                raise exc()
            tick._read_json = boom
            try:
                with self.assertRaises(exc):
                    self.run_tick("--facts", self.write("ok.json", "[]"))
            finally:
                tick._read_json = orig

    def test_unsafe_state_files_are_not_checked_and_left_alone(self):
        facts = self.write("good.json", json.dumps([good_fact()]))
        for name, make in self.bad_inputs().items():
            with self.subTest(name):
                p = self.p("state-" + name)
                make(p)
                before = os.lstat(p)
                self.lines.clear()
                self.assertEqual(self.run_tick("--facts", facts, "--state", p), 2)
                self.assertEqual(self.lines, [NOT_READ_STATE])
                after = os.lstat(p)
                self.assertEqual((before.st_mode, before.st_ino, before.st_size), (after.st_mode, after.st_ino, after.st_size))
                if name == "fifo":
                    self.assertTrue(stat.S_ISFIFO(after.st_mode))
                self.assertFalse(os.path.exists(p + ".tmp"))

    def test_good_files_read_as_before(self):
        facts = self.write("f.json", json.dumps([good_fact("9", CODES[0])]))
        state = self.write("s.json", json.dumps({"done": ["x"], "clean_dry": 1}))
        self.assertEqual(self.run_tick("--facts", facts, "--state", state), 1)
        self.assertEqual(self.lines[0], "auto stamp tick: the lint verdicts come from the facts file; this tick does not run ticket_lint")
        self.assertTrue(self.lines[-1].startswith("summary shadow: tickets=1 "))
        self.assertTrue(any(l.startswith("job 9: ") and l.endswith("(shadow, not sent)") for l in self.lines))
        with open(state) as f:
            self.assertEqual(json.load(f), {"clean_dry": 2, "done": ["x"]})
        self.assertEqual(tick.load_state(self.p("none.json")), {"done": [], "clean_dry": 0})
        self.assertEqual(tick.load_state(None), {"done": [], "clean_dry": 0})
        self.assertEqual(sorted(tick.load_facts(facts)), ["9"])

    def test_old_messages_are_kept(self):
        facts = self.write("f.json", "not json")
        self.assertEqual(self.run_tick("--facts", facts), 2)
        self.assertEqual(self.lines, [NOT_READ_FACTS])
        self.lines.clear()
        good = self.write("g.json", "[]")
        self.assertEqual(self.run_tick("--facts", good, "--state", self.write("s.json", "{")), 2)
        self.assertEqual(self.lines, [NOT_READ_STATE])
        self.lines.clear()
        self.assertEqual(self.run_tick(), 2)
        self.assertEqual(self.lines, ["not checked: --facts is required, nothing written"])


class Beat(Base):
    def test_exit_1_is_an_ok_beat_and_exit_2_a_fail_beat(self):
        hb = self.p("hb.jsonl")
        facts = self.write("f.json", json.dumps([good_fact("9", CODES[0])]))
        state = self.p("s.json")
        args = ["--facts", facts, "--state", state]
        clock = iter(range(1000, 1100))
        codes = []
        for _ in range(3):
            codes.append(heartbeat.run_exit1_ok("auto_stamp_tick", lambda: self.run_tick(*args), hb, clock=lambda: next(clock)))
        self.assertEqual(codes, [1, 1, 1])
        with open(state) as f:
            self.assertEqual(json.load(f)["clean_dry"], 3)
        bad = heartbeat.run_exit1_ok("auto_stamp_tick", lambda: self.run_tick("--facts", self.p("missing.json"), "--state", state), hb, clock=lambda: next(clock))
        self.assertEqual(bad, 2)
        with open(hb) as f:
            beats = [json.loads(l) for l in f if l.strip()]
        self.assertEqual([b["job"] for b in beats], ["auto_stamp_tick"] * 4)
        self.assertEqual([b["result"] for b in beats], ["ok", "ok", "ok", "fail"])


class Doc(Base):
    def read(self):
        with open(DOC, encoding="utf-8") as f:
            return f.read()

    def test_install_doc_pins(self):
        t = self.read()
        for w in ("ticket_lint", "does not run", "--facts", "--state", "clean_dry", "done", "Exit 0", "exit 1", "ok beat", "fail beat",
                  "--print-cron", "*/10", "600", "3 clean dry runs", "--live", "--requester NAME", "--write-cmd JSON", "--send-cmd JSON",
                  "argv", "rm ", "NOT CHECKED", "facts producer", "crontab", "python path", "BIFROST_HEARTBEATS", "timeout -k 10 120", "flock -n"):
            self.assertIn(w, t, w)

    def test_doc_cron_line_equals_the_printed_line_and_is_dry(self):
        t = self.read()
        lines = []
        self.assertEqual(tick.main(["--print-cron"] + DOC_PATHS, out=lines.append), 0)
        # the doc prints its checkout as /opt/clark, so the tool path in the line is /opt/clark/tools/auto_stamp_tick.py
        self.assertIn(lines[1], t.splitlines())
        self.assertIn(lines[0], t.splitlines())
        block = re.search(r"```(?:\w*)\n(# once.*?)```", t, re.S).group(1)
        self.assertEqual(block.strip().splitlines(), lines)
        for w in ("--live", "--requester", "--write-cmd", "--send-cmd"):
            self.assertNotIn(w, block)


if __name__ == "__main__":
    unittest.main()
