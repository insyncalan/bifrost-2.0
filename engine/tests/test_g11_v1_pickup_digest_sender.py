"""Row 2007 (N6b): tools/pickup_tick_run.py reads --sender MODULE:FUNC and --outbox FILE only with --apply and --plan.
Nothing real is sent: the sender is a temp module written by the test, the outbox a temp sqlite file, the pickup_path call and the clock are handed in."""
import datetime
import hashlib
import io
import json
import os
import signal
import sqlite3
import sys
import tempfile
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
DOC = json.dumps({"rows": [{"ticket": "1", "action": "pick"}]})
PLAN = {"entries": [], "shortfall": [["Stark", 7, 3, "the queue is empty"]]}
OLD_LINE = "NOT CHECKED: digest not sent (a live send needs con and sender)"
BOTH_LINE = "NOT CHECKED: digest not sent (a live send needs --sender and --outbox)"
FOUR = {      # sha256 of the four files at the base c92ea03f (engine/bifrost) plus the tool copy of pickup_path
    "engine/bifrost/pickup.py": "5259348cebca9cd67622f9e16d052a7d10310fcd2481b11ac718cf4e2443ff83",
    "engine/bifrost/digest_send.py": "03b772ac1fec5d1a3b22c5e7b740a255a73c74f085816cea162290944bbc4ba9",
    "engine/bifrost/notifier.py": "60ff4b588236f7b8462b0b54f266a0ecfbc94ff7d9cd3ac35d132477172308de",
    "engine/bifrost/pickup_path.py": "dcb956f05e4b340c446036a61dc8c60855fb1dcfed0d0833df00f61c11cc70d7",
    "tools/pickup_path.py": "dce80bf2b6b99bad145d7657f54bdd22b608281771dd774e00b480afafe6462e",
}


def tool():
    import pickup_tick_run
    return pickup_tick_run


def _alarm(signum, frame):
    raise AssertionError("HANG: the run blocked for 5 s")


class Base(unittest.TestCase):
    def setUp(self):
        self._old = signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(5)
        self.addCleanup(lambda: (signal.alarm(0), signal.signal(signal.SIGALRM, self._old)))
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        d = self._t.name
        self.state = os.path.join(d, "state")
        os.makedirs(self.state)
        self.queue = os.path.join(d, "queue.json")
        self.plan = os.path.join(d, "plan.json")
        self.outbox = os.path.join(d, "outbox.sqlite")
        self.mods = os.path.join(d, "mods")
        os.makedirs(self.mods)
        with open(self.queue, "w") as f:
            json.dump(["1"], f)
        with open(self.plan, "w") as f:
            json.dump(PLAN, f)
        self.clean_log()
        sys.path.insert(0, self.mods)
        self.addCleanup(lambda: sys.path.remove(self.mods))
        self.marker = os.path.join(d, "marker")
        self.lines = []

    def clean_log(self):
        with open(os.path.join(self.state, "pickup-tick-runs.jsonl"), "w") as f:
            for _ in range(3):
                f.write(json.dumps({"ts": "x", "mode": "dry", "rc": 0, "clean": True}) + "\n")

    def module(self, body):
        name = "snd_" + uuid.uuid4().hex[:8]
        with open(os.path.join(self.mods, name + ".py"), "w") as f:
            f.write(body)
        self.addCleanup(lambda: sys.modules.pop(name, None))
        return name

    def good_module(self):
        return self.module("import os\nopen(%r, 'a').write('x')\nCALLS = []\ndef send(to, text, key):\n    CALLS.append((to, text, key))\nNOTFN = 3\n" % self.marker)

    def run_tool(self, extra, apply=True, **hooks):
        if apply:
            self.clean_log()      # the 3-clean-dry-runs gate is the pickup run's own; every live run here starts past it
        argv = ["--state-dir", self.state, "--checkout", ROOT, "--queue", self.queue, "--quote", "words", "--plan", self.plan,
                "--digest-deadline", "today 18:00"] + (["--apply"] if apply else []) + list(extra)
        fake = lambda argv_, timeout, env: (0, DOC)
        rc = tool().main(argv, run=fake, now=NOW, out=self.lines.append, **hooks)
        return rc

    def log(self):
        with open(os.path.join(self.state, "pickup-tick-runs.jsonl")) as f:
            return [json.loads(x) for x in f if x.strip()]

    def outbox_rows(self):
        if not os.path.exists(self.outbox):
            return None
        con = sqlite3.connect(self.outbox)
        try:
            return con.execute("SELECT status FROM outbox").fetchall()
        finally:
            con.close()


class Dry(Base):
    def test_options_are_not_used_without_apply(self):
        name = self.good_module()
        rc = self.run_tool(["--sender", name + ":send", "--outbox", self.outbox], apply=False)
        self.assertEqual(rc, 0, self.lines)
        self.assertFalse(os.path.exists(self.marker), "the module was imported")
        self.assertFalse(os.path.exists(self.outbox), "the outbox was created")
        self.assertNotIn(name, sys.modules)
        self.assertTrue(any("Stark" in m for m in self.lines), self.lines)      # the dry messages are printed
        self.assertFalse(any("NOT CHECKED" in m for m in self.lines), self.lines)

    def test_the_repo_ships_no_sender_and_the_four_files_are_unchanged(self):
        for rel, want in FOUR.items():
            with open(os.path.join(ROOT, rel), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), want, rel)
        with open(os.path.join(ROOT, "tools", "pickup_tick_run.py")) as f:
            src = f.read()
        for word in ("smtplib", "requests", "urllib", "wo.py", "webhook", "dume", "Dum-E", "http"):
            self.assertNotIn(word, src.replace("Dum-E has no", ""), word)
        import argparse
        seen = {}
        orig = argparse.ArgumentParser.add_argument

        def spy(self_, *a, **k):
            if a and a[0] in ("--sender", "--outbox"):
                seen[a[0]] = k.get("default")
            return orig(self_, *a, **k)
        argparse.ArgumentParser.add_argument = spy
        try:
            tool().main(["--print-cron", "--state-dir", self.state], out=lambda x: None)
        finally:
            argparse.ArgumentParser.add_argument = orig
        self.assertEqual(seen, {"--sender": None, "--outbox": None})


class Live(Base):
    def test_apply_with_sender_and_outbox_sends_once_and_closes_the_outbox(self):
        name = self.good_module()
        t = tool()
        closed, opened = [], []
        real = t.open_outbox_checked

        def spy(path):
            con = real(path)
            opened.append(con)
            return con
        t.open_outbox_checked = spy
        self.addCleanup(lambda: setattr(t, "open_outbox_checked", real))
        calls = []
        import bifrost.digest_send as ds
        real_send = ds.send_digest

        def send(*a, **k):
            calls.append(k)
            return real_send(*a, **k)
        ds.send_digest = send
        self.addCleanup(lambda: setattr(ds, "send_digest", real_send))
        rc = self.run_tool(["--sender", name + ":send", "--outbox", self.outbox])
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]["dry"])
        self.assertIs(calls[0]["con"], opened[0])
        self.assertIs(calls[0]["sender"], sys.modules[name].send)
        self.assertEqual(len(sys.modules[name].CALLS), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            opened[0].execute("SELECT 1")      # closed
        self.assertEqual(self.outbox_rows(), [("sent",)])

    def test_injected_hooks_win_and_no_options_gives_the_old_not_checked_line(self):
        rc = self.run_tool([])
        self.assertEqual(self.lines[-1], OLD_LINE)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.outbox))
        name = self.good_module()
        sent = []
        import bifrost.notifier as nt
        con = nt.open_outbox(":memory:")
        self.lines.clear()
        rc = self.run_tool(["--sender", name + ":send", "--outbox", self.outbox], sender=lambda to, text, key: sent.append(text), con=con)
        self.assertEqual(len(sent), 1)
        self.assertFalse(os.path.exists(self.marker), "the option module was used")
        self.assertFalse(os.path.exists(self.outbox))
        con.execute("SELECT 1")      # an injected con is not closed by the tool

    def test_one_option_without_the_other_sends_nothing(self):
        name = self.good_module()
        for extra in (["--sender", name + ":send"], ["--outbox", self.outbox], ["--sender", name + ":send", "--outbox", ""]):
            self.lines.clear()
            rc = self.run_tool(extra)
            self.assertEqual(rc, 0)
            self.assertEqual(self.lines[-1], BOTH_LINE, extra)
        self.assertFalse(os.path.exists(self.marker))
        self.assertFalse(os.path.exists(self.outbox))

    def test_a_raising_sender_never_changes_exit_or_log_and_interrupts_propagate(self):
        name = self.module("def send(to, text, key):\n    raise RuntimeError('boom')\ndef intr(to, text, key):\n    raise KeyboardInterrupt()\ndef ex(to, text, key):\n    raise SystemExit(3)\n")
        base = self.run_tool([], apply=False)
        base_log = dict(self.log()[-1])
        rc = self.run_tool(["--sender", name + ":send", "--outbox", self.outbox])
        self.assertEqual(rc, 0, self.lines)
        last = self.log()[-1]
        self.assertEqual((last["rc"], last["tickets"], last["picked"]), (base_log["rc"], base_log["tickets"], base_log["picked"]))
        self.assertTrue([m for m in self.lines if m.startswith("pickup-tick-run ") and "exit=0" in m])
        self.assertIn(("pending",), self.outbox_rows())      # the line stays pending
        for fn, exc in (("intr", KeyboardInterrupt), ("ex", SystemExit)):
            ob = os.path.join(self.state, fn + ".sqlite")
            with self.assertRaises(exc):
                self.run_tool(["--sender", name + ":" + fn, "--outbox", ob])
        # an import that raises SystemExit or KeyboardInterrupt propagates too
        for body, exc in (("raise SystemExit(1)\n", SystemExit), ("raise KeyboardInterrupt()\n", KeyboardInterrupt)):
            bad = self.module(body)
            with self.assertRaises(exc):
                self.run_tool(["--sender", bad + ":send", "--outbox", self.outbox + "2"])
            self.assertFalse(os.path.exists(self.outbox + "2"))


class Hostile(Base):
    def test_bad_spec_missing_module_and_non_callable_send_nothing(self):
        good = self.good_module()
        boom = self.module("raise ValueError('secret traceback text')\n")
        cases = [
            ("nocolon", "bad spec"), ("a:b:c", "bad spec"), ("../x:f", "bad spec"), ("a/b:f", "bad spec"), ("a b:f", "bad spec"),
            (good + ":send\n", "bad spec"), (".x:f", "bad spec"), ("x:1f", "bad spec"), (":f", "bad spec"), (good + ":", "bad spec"), ("éx:f", "bad spec"),
            ("no_such_module_zz:send", "ModuleNotFoundError"), (good + ":missing", "name missing"), (good + ":NOTFN", "not callable"),
            (boom + ":send", "ValueError"), ("a..b:f", "ModuleNotFoundError"),
        ]
        for spec, reason in cases:
            self.lines.clear()
            rc = self.run_tool(["--sender", spec, "--outbox", self.outbox])
            self.assertEqual(rc, 0, spec)
            self.assertEqual(self.lines[-1], "NOT CHECKED: digest not sent (sender not loadable: %s)" % reason, spec)
            self.assertNotIn("secret", "\n".join(self.lines))
            self.assertNotIn("Traceback", "\n".join(self.lines))
            self.assertFalse(os.path.exists(self.outbox), spec)
        self.assertEqual(self.log()[-1]["rc"], 0)

    def test_fifo_link_and_folder_outbox_are_refused_and_never_hang(self):
        name = self.good_module()
        d = self._t.name
        fifo = os.path.join(d, "fifo")
        os.mkfifo(fifo)
        real = os.path.join(d, "real.sqlite")
        open(real, "w").close()
        link = os.path.join(d, "link")
        os.symlink(real, link)
        dangling = os.path.join(d, "dangling")
        os.symlink(os.path.join(d, "nowhere"), dangling)
        folder = os.path.join(d, "folder")
        os.mkdir(folder)
        for path, err in ((fifo, "NotRegular"), (link, "NotRegular"), (dangling, "NotRegular"), (folder, "NotRegular"), ("/dev/null", "NotRegular")):
            self.lines.clear()
            rc = self.run_tool(["--sender", name + ":send", "--outbox", path])
            self.assertEqual(rc, 0, path)
            self.assertEqual(self.lines[-1], "NOT CHECKED: digest not sent (outbox not usable: %s)" % err, path)
        self.assertEqual(os.path.getsize(real), 0)
        self.assertEqual(len(sys.modules[name].CALLS), 0)
        junk = os.path.join(d, "junk.sqlite")      # not a sqlite file (also bad UTF-8 bytes)
        with open(junk, "wb") as f:
            f.write(b"\xff\xfe not sqlite " * 100)
        self.lines.clear()
        self.run_tool(["--sender", name + ":send", "--outbox", junk])
        self.assertEqual(self.lines[-1], "NOT CHECKED: digest not sent (outbox not usable: DatabaseError)")
        self.assertFalse(any("Traceback" in m for m in self.lines))
        self.assertEqual(len(sys.modules[name].CALLS), 0)
        mem = os.path.join(d, ":memory:")      # a path named :memory: is a file in the folder, never a private database
        self.lines.clear()
        cwd = os.getcwd()
        os.chdir(d)
        try:
            self.run_tool(["--sender", name + ":send", "--outbox", ":memory:"])
        finally:
            os.chdir(cwd)
        self.assertTrue(os.path.isfile(mem))


class Cron(Base):
    def cron(self, extra):
        out = []
        tool().main(["--print-cron", "--state-dir", self.state, "--checkout", ROOT, "--quote", "words"] + extra, out=out.append)
        return out

    def test_print_cron_carries_the_options_only_when_given_and_never_apply(self):
        plain = self.cron(["--plan", self.plan, "--digest-deadline", "today 18:00"])
        self.assertEqual(len(plain), 2)
        self.assertNotIn("--sender", plain[1])
        self.assertNotIn("--outbox", plain[1])
        both = self.cron(["--plan", self.plan, "--digest-deadline", "today 18:00", "--sender", "my_mod:send", "--outbox", "/var/o ut.sqlite", "--apply"])
        self.assertEqual(len(both), 2)
        self.assertNotIn("--apply", both[1])
        self.assertIn("--digest-deadline 'today 18:00' --sender my_mod:send --outbox '/var/o ut.sqlite'", both[1])
        self.assertEqual(plain[0], both[0])
        self.assertEqual(self.cron([]), self.cron([]))


class Doc(unittest.TestCase):
    def test_doc_names_the_options_the_three_things_and_the_not_checked_lines(self):
        with open(os.path.join(ROOT, "docs", "pickup-tick-install.md")) as f:
            text = f.read()
        sec = text.split("## The digest (row 1970)")[1].split("\n## ")[0]
        for w in ("--sender MODULE:FUNC", "--outbox FILE", "--apply", "the repo ships no sender", OLD_LINE, BOTH_LINE,
                  "NOT CHECKED: digest not sent (sender not loadable: <reason>)", "NOT CHECKED: digest not sent (outbox not usable: <ErrorName>)", "PYTHONPATH"):
            self.assertIn(w, sec, w)
        self.assertNotIn("NOT CHECKED: a live sender, the tower cron line with `--plan`", sec)


if __name__ == "__main__":
    unittest.main()
