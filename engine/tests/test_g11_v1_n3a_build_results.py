"""G11 N3a (row 2013): tools/build_results.py makes STATE/build-results.json (the file build_progress_tick --results reads) from the stage clock events, the DoD lines of the ticket bodies and the
junit.xml of the QA run folder RUNS/<pr>-<head8>/ (row N3c). The KV is an injected fake, every file is in a temp dir, HOME is a temp dir: no live KV, no GitHub, no Dum-E, no crontab, no real clock.
The one contract test runs the real tools/qa_server/qa_junit.py on a fixture tests folder. No test is skipped."""
import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402
import build_results  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "build_results.py")
QA_JUNIT = os.path.join(ROOT, "tools", "qa_server", "qa_junit.py")
DOC = os.path.join(ROOT, "docs", "build-results-install.md")
HEAD = "a" * 40
H8 = HEAD[:8]
PR = "804"
SINCE = 1_800_000_000
HOUR = 3600
T1, T2, T3 = "tests/test_n3a_fix.py::test_one", "tests/test_n3a_fix.py::test_two", "tests/test_n3a_fix.py::test_three"
BODY = "x\nDoD-1 | one | engine/tests/test_n3a_fix.py::A::test_one\nDoD-2 | two | engine/tests/test_n3a_fix.py::A::test_two\nDoD-3 | three | engine/tests/test_n3a_fix.py::A::test_three\n"

def row(pr=PR, head=HEAD):
    return {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": pr, "gh_state": {"head_sha": head}}

def junit_text(cases, head=HEAD, ref=PR):
    root = '<testsuites head="%s" ref="%s">' % (head, ref) if head is not None else '<testsuites ref="%s">' % ref
    body = "".join('<testcase classname="%s" name="%s" time="0.001">%s</testcase>' % (c, n, ("<%s message=\"m\">t</%s>" % (k, k)) if k else "") for c, n, k in cases)
    return '<?xml version=\'1.0\' encoding=\'utf-8\'?>\n%s<testsuite name="test_n3a_fix">%s</testsuite></testsuites>' % (root, body)

GOOD = [("test_n3a_fix.A", "test_one", None), ("test_n3a_fix.A", "test_two", None), ("test_n3a_fix.A", "test_three", None)]

class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        p = mock.patch.dict(os.environ, {"HOME": os.path.join(self.dir, "home")})
        p.start()
        self.addCleanup(p.stop)
        self.runs = os.path.join(self.dir, "runs")
        os.mkdir(self.runs)
        self.events_path = os.path.join(self.dir, "events.json")
        self.bodies_path = os.path.join(self.dir, "bodies.json")
        self.out_path = os.path.join(self.dir, "results.json")
        self.hist_path = os.path.join(self.dir, "history.json")
        self.events([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}])
        self.bodies({"10": BODY})
    def events(self, lst):
        with open(self.events_path, "w") as f:
            json.dump(lst, f)
    def bodies(self, d):
        with open(self.bodies_path, "w") as f:
            json.dump(d, f)
    def junit(self, text, pr=PR, head=HEAD):
        folder = os.path.join(self.runs, "%s-%s" % (pr, head[:8]))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "junit.xml"), "w") as f:
            f.write(text)
        return folder
    def run_tool(self, extra=(), rows=None, now=SINCE + 10, base=True):
        argv = (["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] if base else []) + list(extra)
        lines = []
        rows = {"10": row()} if rows is None else rows
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: now, out=lines.append)
        return rc, lines
    def write_args(self):
        return ["--history", self.hist_path, "--out", self.out_path, "--write"]
    def made(self):
        with open(self.out_path) as f:
            return json.load(f)
    def hist(self):
        with open(self.hist_path) as f:
            return json.load(f)
    def not_checked(self, lines, ticket="10"):
        return [l for l in lines if l.startswith("NOT CHECKED: ticket %s: " % ticket)]

class Hour(Base):
    def test_hour_and_since_from_the_stage_clock_event(self):
        self.junit(junit_text(GOOD))
        self.events([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE - 7300, "entered": SINCE - 7300, "written": SINCE - 7300}, {"ticket": "10", "event": "QA_FAILED", "ts": SINCE - 3700, "entered": SINCE - 3700, "written": SINCE - 3700},
                     {"ticket": "10", "event": "MERGED", "ts": SINCE - 10, "entered": SINCE - 10, "written": SINCE - 10}, {"ticket": "11", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE + 99999, "entered": SINCE + 99999, "written": SINCE + 99999},
                     {"ticket": "12", "event": "MERGED", "ts": SINCE - 5, "entered": SINCE - 5, "written": SINCE - 5}])
        self.bodies({"10": BODY, "11": BODY, "12": BODY, "13": BODY})
        rows = {"10": row(), "11": row(), "12": row(), "13": row(), "14": {"stage": 1, "stage_numbering": 2, "entered": 1}}
        rc, lines = self.run_tool(self.write_args(), rows=rows, now=SINCE)
        e = self.made()
        self.assertEqual(sorted(e), ["10"])
        self.assertEqual(e["10"]["hour"], 1)                       # latest clock event is QA_FAILED at SINCE-3700, MERGED is not a clock event
        self.assertEqual(e["10"]["since"], SINCE - 3700)
        for t in ("11", "12", "13"):                               # future clock, no clock event of stage 2, no event at all
            self.assertEqual(len(self.not_checked(lines, t)), 2 if t == "11" else 1, lines)      # row 2233: a future entry also has its own "after now" line
            self.assertIn("no stage 2 clock event in the events file", self.not_checked(lines, t)[-1])      # the original line is kept, still the last one
            if t == "11":      # row 2233: the extra line is exactly the new fail-closed one, nothing else
                self.assertIn("is after now", self.not_checked(lines, t)[0])
            else:
                self.assertNotIn("is after now", self.not_checked(lines, t)[0])
        self.assertFalse(self.not_checked(lines, "14"))            # not at stage 2: no line
        self.assertEqual(rc, 2)

class Named(Base):
    def test_named_from_the_dod_lines_and_none_means_not_checked(self):
        self.junit(junit_text(GOOD))
        self.bodies({"10": BODY + "DoD-4 | again | tests/test_n3a_fix.py::test_one\n"})      # the same test once
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.made()["10"]["named"], [T1, T2, T3])
        rows = {"10": row(), "20": row(), "30": row(), "40": row()}
        self.events([{"ticket": t, "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE} for t in rows])
        many = "".join("DoD-%d | t | tests/test_n3a_fix.py::test_%d\n" % (i, i) for i in range(201))
        self.bodies({"10": BODY, "20": "no dod line here\n", "30": "DoD-1 | bad | not-a-test-id\n", "40": many})
        rc, lines = self.run_tool(self.write_args(), rows=rows)
        self.assertEqual(rc, 2)
        for t in ("20", "30", "40"):
            self.assertEqual(len(self.not_checked(lines, t)), 1, lines)
            self.assertIn("the ticket body names no test", self.not_checked(lines, t)[0])
        self.assertEqual(sorted(self.made()), ["10"])
        self.bodies({})
        rc, lines = self.run_tool(rows={"10": row()})
        self.assertEqual(rc, 2)
        self.assertIn("the ticket body names no test", self.not_checked(lines)[0])

class Results(Base):
    def entry(self, cases, **kw):
        self.junit(junit_text(cases, **kw))
        rc, lines = self.run_tool(self.write_args())
        return rc, lines, (self.made().get("10") if os.path.exists(self.out_path) else None)
    def test_pass_fail_skipped_and_missing(self):
        tests = os.path.join(self.dir, "fixture", "tests")
        os.makedirs(tests)
        with open(os.path.join(tests, "test_n3a_fix.py"), "w") as f:
            f.write("import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        pass\n\n    def test_two(self):\n        self.assertEqual(1, 2)\n\n"
                    "    @unittest.skip('later')\n    def test_three(self):\n        pass\n")
        named = os.path.join(self.dir, "named.txt")
        with open(named, "w") as f:
            f.write("%s\n%s\n%s\ntests/test_n3a_fix.py::test_gone\n" % (T1, T2, T3))
        folder = os.path.join(self.runs, "%s-%s" % (PR, H8))
        os.makedirs(folder)
        r = subprocess.run([sys.executable, QA_JUNIT, "--named", named, "--head", HEAD, "--ref", PR, "--out", os.path.join(folder, "junit.xml"), "--tests-dir", tests],
                           cwd=os.path.join(self.dir, "fixture"), env=dict(os.environ), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.bodies({"10": BODY + "DoD-4 | gone | engine/tests/test_n3a_fix.py::A::test_gone\n"})
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.made()["10"]["results"], {T1: "pass", T2: "fail", T3: "fail", "tests/test_n3a_fix.py::test_gone": "missing"})
        self.bodies({"10": BODY})
        cases = [("engine.tests.test_n3a_fix.A", "test_one", None), ("tests.test_n3a_fix", "test_two", None), ("test_n3a_fix.A", "test_three", "error"),
                 ("test_n3a_fix.B", "test_one", "failure"), ("test_n3a_fix.A", "test_other", None)]
        rc, lines, e = self.entry(cases)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(e["results"], {T1: "fail", T2: "pass", T3: "fail"})
        self.assertEqual(e["named"], [T1, T2, T3])
        rc, lines, e = self.entry([("test_n3a_fix.A", "test_one", "skipped")])
        self.assertEqual(e["results"], {T1: "fail", T2: "missing", T3: "missing"})
        os.unlink(os.path.join(self.runs, "%s-%s" % (PR, H8), "junit.xml"))
        os.unlink(self.out_path)
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 2)
        self.assertEqual(self.not_checked(lines), ["NOT CHECKED: ticket 10: no junit.xml in the QA run folder %s-%s" % (PR, H8)])
        self.assertFalse(os.path.exists(self.out_path))
        for r in ({"stage": 2, "stage_numbering": 2, "entered": 1, "gh_state": {"head_sha": HEAD}}, {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": PR}, {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": PR, "gh_state": {"head_sha": "abc"}}, {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": "../x", "gh_state": {"head_sha": HEAD}}):
            rc, lines = self.run_tool(rows={"10": r})
            self.assertEqual(self.not_checked(lines), ["NOT CHECKED: ticket 10: no pr or head on the row"])
    def test_hostile_junit_files_are_not_checked(self):
        folder = self.junit(junit_text(GOOD))
        path = os.path.join(folder, "junit.xml")
        good = junit_text(GOOD)
        def clear():
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            elif os.path.lexists(path):
                os.unlink(path)
        def put(data):
            clear()
            if isinstance(data, str):
                data = data.encode("utf-8")
            with open(path, "wb") as f:
                f.write(data)
        def fifo():
            clear()
            os.mkfifo(path)
        def folder_():
            clear()
            os.mkdir(path)
        def symlink():
            real = os.path.join(self.dir, "real.xml")
            with open(real, "w") as f:
                f.write(good)
            clear()
            os.symlink(real, path)
        deep = "<testsuites head=\"%s\" ref=\"%s\">%s%s</testsuites>" % (HEAD, PR, "<a>" * 150, "</a>" * 150)
        cases = {"fifo": fifo, "folder": folder_, "symlink": symlink,
                 "over 8 MB": lambda: put(good + " " * (8 * 1024 * 1024)),
                 "bad utf8": lambda: put(good.encode() + b"\xff\xfe"),
                 "doctype": lambda: put('<!DOCTYPE testsuites [<!ENTITY a "b">]>' + good),
                 "doctype lower in comment": lambda: put(good.replace("<testsuite ", "<!-- <!DOCTYPE x> --><testsuite ", 1)),
                 "entity in cdata": lambda: put(good.replace("<testsuite ", "<testsuite><![CDATA[ <!ENTITY a 'b'> ]]></testsuite><testsuite ", 1)),
                 "malformed": lambda: put(good[:-20]),
                 "nesting over 100": lambda: put(deep),
                 "not xml": lambda: put("hello")}
        for name, make in cases.items():
            make()
            rc, lines = self.run_tool()
            self.assertEqual(rc, 2, (name, lines))
            nc = self.not_checked(lines)
            self.assertEqual(len(nc), 1, (name, lines))
            self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 10: junit file junit.xml: "), (name, nc))
            self.assertIn("entries=0", lines[-1], name)
            self.assertFalse([l for l in lines if "Traceback" in l or "crashed" in l], (name, lines))
            self.assertFalse(os.path.exists(self.out_path), name)
        shutil.rmtree(folder)
        real = os.path.join(self.dir, "realfolder")
        os.mkdir(real)
        with open(os.path.join(real, "junit.xml"), "w") as f:
            f.write(good)
        os.symlink(real, folder)
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertTrue(self.not_checked(lines)[0].startswith("NOT CHECKED: ticket 10: junit file junit.xml: "), lines)
        os.unlink(folder)
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertIn("no junit.xml in the QA run folder", self.not_checked(lines)[0])
    def test_a_junit_file_of_another_head_is_not_checked(self):
        other = "b" * 40
        self.junit(junit_text(GOOD, head=other))
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 2)
        self.assertEqual(self.not_checked(lines), ["NOT CHECKED: ticket 10: junit file is for head %s but the ticket head is %s" % (other[:8], H8)])
        self.assertFalse(os.path.exists(self.out_path))
        self.junit(junit_text(GOOD, ref="805"))
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertIn("junit file junit.xml: ", self.not_checked(lines)[0])
        self.junit(junit_text(GOOD, head=None))
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertIn("junit file junit.xml: ", self.not_checked(lines)[0])
        self.junit(junit_text(GOOD, head="nothex"))
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.not_checked(lines)), 1)
        self.junit(junit_text(GOOD))      # the right head reads
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.made()["10"]["results"], {T1: "pass", T2: "pass", T3: "pass"})

class History(Base):
    def go(self, now, cases, extra_events=()):
        self.junit(junit_text(cases))
        if extra_events:
            self.events([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}] + list(extra_events))
        rc, lines = self.run_tool(self.write_args(), now=now)
        self.assertEqual(rc, 0, lines)
        return self.made()["10"]
    def test_history_excludes_the_current_hour_and_resets_on_a_new_since(self):
        one, two, three = GOOD[:1], GOOD[:2], GOOD
        e = self.go(SINCE + 5, one)
        self.assertEqual((e["hour"], e["history"]), (0, []))
        self.assertEqual(self.hist(), {"10": {"since": SINCE, "by_hour": {"0": 1}}})
        e = self.go(SINCE + HOUR + 5, two)
        self.assertEqual((e["hour"], e["history"]), (1, [1]))
        e = self.go(SINCE + HOUR + 900, three)           # same hour again: replaces that hour's count, history unchanged
        self.assertEqual((e["hour"], e["history"]), (1, [1]))
        self.assertEqual(self.hist(), {"10": {"since": SINCE, "by_hour": {"0": 1, "1": 3}}})
        e = self.go(SINCE + 3 * HOUR, two)                # hour 2 skipped: history is what was logged, oldest first
        self.assertEqual((e["hour"], e["history"]), (3, [1, 3]))
        qa = SINCE + 4 * HOUR
        e = self.go(qa + 10, one, [{"ticket": "10", "event": "QA_FAILED", "ts": qa, "entered": qa, "written": qa}])      # a new since: a new window
        self.assertEqual((e["hour"], e["since"], e["history"]), (0, qa, []))
        self.assertEqual(self.hist(), {"10": {"since": qa, "by_hour": {"0": 1}}})
    def test_the_caller_reads_the_made_file(self):
        def caller():
            lines = []
            rc = build_progress_tick.main(["--results", self.out_path], reader=lambda: ({"10": row()}, []), out=lines.append)
            return rc, [l for l in lines if l.startswith("ticket 10 ")]
        self.go(SINCE + 5, GOOD[:1])
        self.assertEqual(caller(), (0, ["ticket 10 baseline count 1"]))
        self.go(SINCE + HOUR + 5, GOOD[:2])
        self.assertEqual(caller(), (0, ["ticket 10 movement count 2 last 1"]))
        self.go(SINCE + 2 * HOUR + 5, GOOD[:2])
        self.assertEqual(caller(), (0, ["ticket 10 no movement count 2 last 2"]))

class Write(Base):
    def test_dry_writes_nothing_and_write_is_atomic_and_refuses_non_regular(self):
        self.junit(junit_text(GOOD))
        before = sorted(os.listdir(self.dir))
        rc, lines = self.run_tool(["--history", self.hist_path, "--out", self.out_path])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.assertEqual(lines[-1], "build_results tickets=1 entries=1 not_checked=0 written=-")
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertEqual(lines[-1], "build_results tickets=1 entries=1 not_checked=0 written=%s" % self.out_path)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(before + ["results.json", "history.json"]))      # no temp file is left
        for p in (self.out_path, self.hist_path):
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        good = open(self.out_path).read()
        self.junit(junit_text(GOOD[:1]))
        with mock.patch.object(build_results.os, "replace", side_effect=OSError("disk")):
            rc, lines = self.run_tool(self.write_args(), now=SINCE + HOUR)
        self.assertEqual(rc, 2)
        self.assertEqual(open(self.out_path).read(), good)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(before + ["results.json", "history.json"]))
        os.unlink(os.path.join(self.runs, "%s-%s" % (PR, H8), "junit.xml"))
        rc, lines = self.run_tool(self.write_args())
        self.assertEqual(rc, 2)
        self.assertEqual(open(self.out_path).read(), "{}\n")      # behaviour changed by row 2172: the file is rewritten, no stale entry
        self.assertEqual(lines[-1], "build_results tickets=1 entries=0 not_checked=1 written=%s" % self.out_path)      # behaviour changed by row 2172
        for kind in ("folder", "fifo", "symlink"):
            for flag in ("--out", "--history"):
                bad = os.path.join(self.dir, "bad-" + kind + flag[2:])
                if kind == "folder":
                    os.mkdir(bad)
                elif kind == "fifo":
                    os.mkfifo(bad)
                else:
                    os.symlink(self.out_path, bad)
                for write in ([], ["--write"]):
                    args = ["--out", self.out_path, "--history", self.hist_path]
                    args[args.index(flag) + 1] = bad
                    rc, lines = self.run_tool(args + write)
                    self.assertEqual(rc, 2, (kind, flag, write, lines))
                    self.assertIn("REFUSED: %s exists and is not a regular file" % bad, lines, (kind, flag, write))
        self.assertEqual(open(self.out_path).read(), "{}\n")      # behaviour changed by row 2172
        rc, lines = self.run_tool(["--write"])      # --write needs both files named
        self.assertEqual(rc, 2)

class Lines(Base):
    def test_summary_exit_codes_and_a_crash_is_not_a_traceback(self):
        self.junit(junit_text(GOOD))
        rc, lines = self.run_tool()
        self.assertEqual((rc, lines), (0, ["build_results tickets=1 entries=1 not_checked=0 written=-"]))
        rc, lines = self.run_tool(rows={})      # no ticket at stage 2
        self.assertEqual((rc, lines), (0, ["build_results tickets=0 entries=0 not_checked=0 written=-"]))
        rows = {"10": row(), "20": row(pr="900")}
        self.events([{"ticket": "10", "event": "QA_FAILED", "ts": SINCE, "entered": SINCE, "written": SINCE}, {"ticket": "20", "event": "QA_FAILED", "ts": SINCE, "entered": SINCE, "written": SINCE}])
        self.bodies({"10": BODY, "20": BODY})
        rc, lines = self.run_tool(rows=rows)
        self.assertEqual(rc, 2)
        self.assertEqual(len(lines), 2, lines)      # the NOT CHECKED line of 20 comes before the summary
        self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 20: "), lines)
        self.assertEqual(lines[1], "build_results tickets=2 entries=1 not_checked=1 written=-")
        for argv in (["--bodies", self.bodies_path, "--runs", self.runs], ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs, "--nope"],
                     ["--events", os.path.join(self.dir, "none.json"), "--bodies", self.bodies_path, "--runs", self.runs],
                     ["--events", self.events_path, "--bodies", os.path.join(self.dir, "none.json"), "--runs", self.runs]):
            lines = []
            rc = build_results.main(argv, reader=lambda: ({"10": row()}, []), clock=lambda: SINCE, out=lines.append)
            self.assertEqual(rc, 2, argv)
            self.assertFalse([l for l in lines if "Traceback" in l], lines)
        for exc in (kv_ledger.NotChecked("NOT CHECKED: KV down"), OSError("x")):
            lines = []
            def reader():
                raise exc
            rc = build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs], reader=reader, clock=lambda: SINCE, out=lines.append)
            self.assertEqual(rc, 2)
            self.assertTrue(lines[-1].startswith("build_results tickets=- entries=- not_checked=- written=-"), lines)
        self.junit(junit_text(GOOD, head="x&#10;build_results tickets=9 entries=9"))
        rc, lines = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertTrue(all("\n" not in l for l in lines) and any("\\x0a" in l for l in lines), lines)
        lines = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = self.crash(lines)
        self.assertEqual(rc, 2)
        self.assertEqual(lines[0], "NOT CHECKED: build_results crashed (RuntimeError), nothing more done")
        self.assertEqual(err.getvalue(), "")
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs], reader=mock.Mock(side_effect=exc), clock=lambda: SINCE, out=lambda x: None)
    def crash(self, lines):
        with mock.patch.object(build_results, "read_junit", side_effect=RuntimeError("boom")):
            return build_results.main(["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs], reader=lambda: ({"10": row()}, []), clock=lambda: SINCE, out=lines.append)

class Cron(Base):
    def test_print_cron_one_line_without_write(self):
        before = sorted(os.listdir(self.dir))
        lines = []
        rc = build_results.main(["--print-cron", "--state-dir", "/s/STATE", "--python", "/usr/bin/python3", "--checkout", "/c/CHK", "--logs-dir", "/l/LOGS", "--runs", "/r/RUNS"], out=lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], "# once, by hand, before installing the line below: mkdir -p /l/LOGS")
        self.assertEqual(lines[1], "2-57/5 * * * * flock -n /s/STATE/build-results.cron.lock timeout -k 10 120 /usr/bin/python3 /c/CHK/tools/build_results.py --events /s/STATE/sweep-events.json "
                                   "--bodies /s/STATE/bodies.json --runs /r/RUNS --history /s/STATE/build-history.json --out /s/STATE/build-results.json >> /l/LOGS/build-results.out 2>&1")
        self.assertNotIn("--write", "".join(lines))
        lines = []
        self.assertEqual(build_results.main(["--print-cron", "--state-dir", "/s", "--write"], out=lines.append), 0)
        self.assertNotIn("--write", lines[1])
        self.assertEqual(build_results.main(["--print-cron"], out=lambda x: None), 2)      # --state-dir is needed
        self.assertEqual(sorted(os.listdir(self.dir)), before)

class Jobs(Base):
    def test_jobs_key_and_the_heartbeat_wrapper(self):
        from bifrost import heartbeat
        self.assertEqual(heartbeat.JOBS["build_results"], dict(interval=300, at="1-56/5 *", tz="UTC", schedule="every 5 minutes"))
        with open(TOOL) as f:
            tail = f.read().split('if __name__ == "__main__":')[-1]
        self.assertIn('sys.exit(heartbeat.run("build_results", main, os.environ.get("BIFROST_HEARTBEATS")))', tail)
        self.assertNotIn("sys.exit(main())", tail)
        self.assertTrue(re.search(r"from bifrost import heartbeat", tail))

class Doc(Base):
    def test_install_doc_has_one_cron_line_and_the_sections(self):
        with open(DOC) as f:
            text = f.read()
        heads = re.findall(r"^## (.+)$", text, re.M)
        for want in ("What one run does", "The state folder", "The entry", "Install", "Exit codes", "NOT CHECKED"):
            self.assertTrue([h for h in heads if h.startswith(want)], (want, heads))
        cron = [l for l in text.splitlines() if re.match(r"^\s*2-57/5 \* \* \* \* ", l)]
        self.assertEqual(len(cron), 1, cron)
        self.assertIn("build_results.py", cron[0])
        self.assertNotIn("--write", cron[0])
        for word in ("sweep-events.json", "bodies.json", "build-history.json", "build-results.json", "RUNS/<pr>-<head8>/junit.xml", "build_results tickets="):
            self.assertIn(word, text)

if __name__ == "__main__":
    unittest.main()
