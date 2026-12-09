"""Row N14b (Bifrost G11, clark-plan 2004): tools/builder_assign_tick.py writes a heartbeat when run as a script, reads --builders safely and prints ONE dry example line (--print-cron);
docs/builder-assign-tick-install.md says how it is run. No heartbeat JOBS key on purpose (on demand: no interval). Nothing real is started: no KV, GitHub, wo.py, crontab or clock."""
import contextlib
import io
import json
import os
import re
import runpy
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "builder_assign_tick.py"
DOC = ROOT / "docs" / "builder-assign-tick-install.md"
sys.path.insert(0, str(ROOT / "tools"))
import builder_assign_tick as tool  # noqa: E402
from bifrost import builder_assign, heartbeat  # noqa: E402

HEAD = "a" * 40
EXAMPLE_ARGS = ["--print-cron", "--state-dir", "/srv/bifrost/state", "--heartbeats", "/srv/bifrost/state/heartbeats.jsonl", "1901", "1902",
                "--head", HEAD, "--quote", "pickup 1901 1902 at 2026-12-03 10:00", "--builders", "/srv/bifrost/state/builders.json",
                "--python", "/usr/bin/python3", "--checkout", "/srv/bifrost/clark"]
REFUSED = "REFUSED: --print-cron needs --state-dir, --heartbeats, a ticket, --head and --quote"
COMMENT = "# example, run on demand, not a schedule:"


class FakeKV:
    def __init__(self, r):
        self.r, self.closed = r, False

    def rows(self):
        return self.r

    def get(self, t):
        return (self.r[t], 5) if t in self.r else None

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True


def run(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = tool.main(argv, **kw)
    return code, out.getvalue(), err.getvalue()


def as_script(argv, beats):
    """run the file as __main__ (the real exit path); returns (exit code, stdout)"""
    env = dict(os.environ)
    env.pop("BIFROST_HEARTBEATS", None)
    if beats:
        env["BIFROST_HEARTBEATS"] = beats
    out = io.StringIO()
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", [str(TOOL)] + argv), contextlib.redirect_stdout(out):
        try:
            runpy.run_path(str(TOOL), run_name="__main__")
        except SystemExit as e:
            return e.code, out.getvalue()
    raise AssertionError("the script did not exit")


def beats_of(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()] if os.path.exists(path) else []


class Beat(unittest.TestCase):
    def test_a_run_writes_one_beat_and_keeps_the_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "hb.jsonl")
            code, _ = as_script(EXAMPLE_ARGS, f)                                  # exit 0 (prints the example, opens nothing)
            self.assertEqual(code, 0)
            b = beats_of(f)
            self.assertEqual([(x["job"], x["result"]) for x in b], [("builder_assign_tick", "ok")])
            code, out = as_script(["1901", "--apply"], f)                           # exit 2 (NOT_WIRED)
            self.assertEqual(code, 2)
            self.assertIn("--apply needs a notifier", out)
            self.assertEqual([(x["job"], x["result"]) for x in beats_of(f)], [("builder_assign_tick", "ok"), ("builder_assign_tick", "fail")])
            g = os.path.join(d, "none.jsonl")
            code, _ = as_script(EXAMPLE_ARGS, None)                                 # env unset: nothing written
            self.assertEqual(code, 0)
            self.assertEqual(os.listdir(d), ["hb.jsonl"])
            self.assertFalse(os.path.exists(g))

    def test_no_jobs_key_and_no_unscheduled_entry(self):
        self.assertNotIn("builder_assign_tick", heartbeat.JOBS)
        self.assertGreaterEqual(len(heartbeat.JOBS), 23)
        self.assertEqual(heartbeat.UNSCHEDULED, ())


class Cron(unittest.TestCase):
    def test_print_cron_prints_a_dry_example_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            before = set(os.listdir(d))
            args = EXAMPLE_ARGS + ["--apply", "--outbox", os.path.join(d, "o.json")]
            with mock.patch.dict(os.environ, {"HOME": d}):
                code, out, _ = run(args)
            self.assertEqual(code, 0)
            self.assertEqual(set(os.listdir(d)), before)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("# once, by hand") and "mkdir -p /srv/bifrost/state/logs" in lines[0])
        self.assertEqual(lines[1], COMMENT)
        want = ("BIFROST_HEARTBEATS=/srv/bifrost/state/heartbeats.jsonl flock -n /srv/bifrost/state/builder-assign.cron.lock timeout -k 10 120 "
                "/usr/bin/python3 /srv/bifrost/clark/tools/builder_assign_tick.py 1901 1902 --head %s --quote 'pickup 1901 1902 at 2026-12-03 10:00' "
                "--builders /srv/bifrost/state/builders.json >> /srv/bifrost/state/logs/builder-assign.out 2>&1" % HEAD)
        self.assertEqual(lines[2], want)
        self.assertNotIn("--apply", out)
        self.assertNotIn("--outbox", out)

    def test_print_cron_refuses_missing_parts_and_is_not_a_schedule(self):
        full = {"--state-dir": "/s", "--heartbeats": "/s/h", "--head": HEAD, "--quote": "q"}
        for drop in list(full) + ["ticket"]:
            argv = ["--print-cron"]
            for k, v in full.items():
                if k != drop:
                    argv += [k, v]
            if drop != "ticket":
                argv += ["1901"]
            code, out, _ = run(argv)
            self.assertEqual((code, out.strip()), (2, REFUSED), drop)
        code, out, _ = run(EXAMPLE_ARGS)
        line = out.splitlines()[-1]
        self.assertTrue(line.startswith("BIFROST_HEARTBEATS="))
        self.assertIsNone(re.match(r"^\s*([\d*/,-]+\s+){5}", line))
        self.assertIn(COMMENT, out)


class Hostile(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def read(self, path):
        def boom(*_):
            raise AssertionError("hang: the builders file blocked the run")
        old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(10)
        try:
            return run(["1901", "--builders", path, "--head", HEAD, "--quote", "q"], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), picked=["1901"],
                       write=lambda i: self.fail("written"))
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    def test_unsafe_builders_files_are_not_checked(self):
        d = Path(self.d.name)
        good = d / "good.json"
        good.write_text('["cap"]')
        cases = {}
        os.mkfifo(d / "fifo")
        cases["fifo"] = d / "fifo"
        (d / "dir").mkdir()
        cases["dir"] = d / "dir"
        os.symlink(good, d / "link")
        cases["symlink"] = d / "link"
        with open(d / "big", "wb") as fh:
            fh.write(b'["' + b"x" * (70 * 1024 * 1024) + b'"]')
        cases["70mb"] = d / "big"
        (d / "bad").write_bytes(b'["\xff\xfe"]')
        cases["utf8"] = d / "bad"
        (d / "nan").write_text("[NaN]")
        cases["nan"] = d / "nan"
        (d / "deep").write_text("[" * 100000 + "]" * 100000)
        cases["deep"] = d / "deep"
        (d / "obj").write_text('{"cap": 1}')
        cases["nonlist"] = d / "obj"
        for name, p in cases.items():
            code, out, err = self.read(str(p))
            self.assertEqual(code, 2, name)
            self.assertIn("NOT CHECKED", out, name)
            self.assertNotIn("Traceback", out + err, name)
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch("exit_tick._load", side_effect=exc):
                with self.assertRaises(exc):
                    self.read(str(good))

    def test_good_builders_file_reads_as_before(self):
        p = Path(self.d.name) / "b.json"
        p.write_text('["cap", "banner"]')
        self.assertEqual(tool._builders(str(p)), ["cap", "banner"])
        row = {"stage": 1, "stage_numbering": 2}
        code, out, _ = self.read(str(p))
        want = builder_assign.assign({"1901": row}, ["1901"], ["cap", "banner"], live=False, write=None, notify=None, revs={"1901": 5}, team=None)
        want["not_checked"] = []
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), json.loads(json.dumps(want, indent=1, sort_keys=True)))
        self.assertIsNone(tool._builders(None))
        self.assertIsNone(tool._builders(str(Path(self.d.name) / "missing.json")))


class Gate(unittest.TestCase):
    def test_apply_stays_refused_and_is_never_in_the_example(self):
        calls = []
        kv = FakeKV({"1901": {"stage": 1, "stage_numbering": 2}})
        code, out, _ = run(["1901", "--apply", "--head", HEAD, "--quote", "q"], kvl=kv, write=calls.append, picked=["1901"])
        self.assertEqual((code, out.strip()), (2, tool.NOT_WIRED))
        self.assertEqual(calls, [])
        _, ex, _ = run(EXAMPLE_ARGS + ["--apply"])
        self.assertNotIn("--apply", ex)
        self.assertNotIn("--apply", Path(TOOL).read_text().split("def _cron_lines")[1].split("\ndef ")[0])


def blocks(text):
    return re.findall(r"```[^\n]*\n(.*?)```", text, re.S)


class Doc(unittest.TestCase):
    def test_install_doc_pins(self):
        t = DOC.read_text(encoding="utf-8")
        for w in ("dry JSON report", "`builder` field only", "starts no session", "makes no stage move", "never `owner`", "pickup plan", "`--head`", "`--quote`", "`--builders`",
                  "Exit codes", "builder_assign_tick", "ok for exit 0", "fail for exit 2", "NO heartbeat JOBS key", "on demand", "no interval",
                  "`--print-cron`", "`--apply`", "notifier", "a person decides", "not in this repo", "Removal", "NOT CHECKED", "the caller of the tool",
                  "the tower python", "by the pickup caller or by hand"):
            self.assertIn(w, t, w)

    def test_doc_example_equals_the_printed_line_and_is_dry(self):
        _, out, _ = run(EXAMPLE_ARGS)
        t = DOC.read_text(encoding="utf-8")
        bl = blocks(t)
        self.assertTrue(bl)
        self.assertTrue(any(out.splitlines()[-1] in b.splitlines() for b in bl))
        for b in bl:
            self.assertNotIn("--apply", b)


if __name__ == "__main__":
    unittest.main()
