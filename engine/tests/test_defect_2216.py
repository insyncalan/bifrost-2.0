"""Row 2216 (Bifrost 2.0): tools/headless_watch.py, slice 1: a READ-ONLY report on the headless jobs (silent, dry-with-work, exit 2).
Log line = what tools/qa_tick_run.py:154 writes, ONE file per job: {ts "YYYY-MM-DD HH:MM" Dubai, job, mode, rc}. No other key is used.
The waiting-row count comes from the predicate file the manifest names (a stand-in for the KV read count), not from the log.
Nothing real: tmp dirs, recording stubs, an injected clock. The replay fixtures are SYNTHETIC copies in the qa_tick_run format, not the real 07-12 .out files (NOT CHECKED)."""
import contextlib
import datetime
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import headless_watch as hw  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=DUBAI)


def stamp(minutes_ago):
    return (NOW - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M")


def run_line(job, minutes_ago, mode="apply", rc=0):
    return json.dumps({"ts": stamp(minutes_ago), "job": job, "mode": mode, "rc": rc})


def job_entry(name, interval=60, **kw):
    d = {"name": name, "interval": interval, "mode": "live", "log": name + "-runs.jsonl",
         "predicate": {"name": "waiting", "file": name + "-waiting.json"}, "switches": [name + ".off"], "dry_hours": 1}
    d.update(kw)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = d.name
        self.logs = os.path.join(self.root, "logs")
        os.mkdir(self.logs)
        self.report = os.path.join(self.root, "report.json")

    def put(self, name, text, age_min=0, raw=False):
        p = os.path.join(self.logs, name)
        with open(p, "wb" if raw else "w") as f:
            f.write(text)
        t = (NOW - datetime.timedelta(minutes=age_min)).timestamp()
        os.utime(p, (t, t))
        return p

    def log(self, job, lines, age_min=0, tail="\n"):
        return self.put(job + "-runs.jsonl", "\n".join(lines) + tail, age_min)

    def waiting(self, job, n):
        self.put(job + "-waiting.json", json.dumps({"waiting": n}))

    def manifest(self, jobs, name="man.json"):
        p = os.path.join(self.root, name)
        with open(p, "w") as f:
            f.write(jobs if isinstance(jobs, str) else json.dumps(jobs))
        return p

    def go(self, man, extra=(), now=NOW, report=True, logs=None):
        argv = ["--manifest", man, "--logs", logs or self.logs]
        if report:
            argv += ["--report", self.report]
        argv += list(extra)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(argv, now=now)
        return rc, out.getvalue()

    def lines_for(self, out, job):
        return [x for x in out.splitlines() if x.startswith("job %s " % job)]

    def report_doc(self):
        with open(self.report) as f:
            return json.load(f)


class Accept(Base):
    def test_a_bad_manifest_is_not_checked_and_no_report_is_written(self):
        ok = job_entry("a")
        no_log = {k: v for k, v in ok.items() if k != "log"}
        bad = {"missing field": [no_log],
               "duplicate name": [ok, dict(ok)],
               "non-integer interval": [job_entry("a", interval="60")],
               "float interval": [job_entry("a", interval=1.5)],
               "mode not live": [job_entry("a", mode="dry")],
               "no predicate": [{k: v for k, v in ok.items() if k != "predicate"}]}
        n = 0
        for why, jobs in bad.items():
            with self.subTest(why):
                rc, out = self.go(self.manifest({"jobs": jobs}))
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", out)
                self.assertFalse(os.path.lexists(self.report))
                n += 1
        self.assertEqual(n, 6)
        # a good manifest on the same logs folder does write the report (the check is not vacuous)
        self.log("a", [run_line("a", 5)])
        self.waiting("a", 0)
        rc, out = self.go(self.manifest({"jobs": [ok]}))
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isfile(self.report))

    def test_silent_log_older_than_two_intervals_is_flagged(self):
        man = self.manifest({"jobs": [job_entry("old"), job_entry("gone"), job_entry("fresh")]})
        self.log("old", [run_line("old", 130)], age_min=121)
        self.log("fresh", [run_line("fresh", 5)], age_min=119)
        for j in ("old", "gone", "fresh"):
            self.waiting(j, 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 1, out)
        self.assertIn("FLAG", self.lines_for(out, "old")[0])
        self.assertIn("silent", self.lines_for(out, "old")[0])
        self.assertIn("silent", self.lines_for(out, "gone")[0])
        self.assertIn("clear", self.lines_for(out, "fresh")[0])
        self.assertIn("flagged=2", out)
        self.assertEqual([j["status"] for j in self.report_doc()["jobs"]], ["flag", "flag", "clear"])

    def test_dry_with_work_for_61_minutes_flags_one_job(self):
        man = self.manifest({"jobs": [job_entry("d61"), job_entry("d59"), job_entry("live")]})
        self.log("d61", [run_line("d61", m, "dry") for m in (61, 31, 1)])
        self.log("d59", [run_line("d59", m, "dry") for m in (59, 30, 1)])
        self.log("live", [run_line("live", m, "apply") for m in (61, 31, 1)])
        for j in ("d61", "d59", "live"):
            self.waiting(j, 1)
        sent = []
        with mock.patch.object(subprocess, "run", side_effect=lambda *a, **k: sent.append(a)), \
                mock.patch.object(subprocess, "Popen", side_effect=lambda *a, **k: sent.append(a)):
            rc, out = self.go(man)
        self.assertEqual(rc, 1, out)
        self.assertEqual(sent, [])
        self.assertIn("FLAG", self.lines_for(out, "d61")[0])
        self.assertIn("dry", self.lines_for(out, "d61")[0])
        self.assertIn("clear", self.lines_for(out, "d59")[0])
        self.assertIn("clear", self.lines_for(out, "live")[0])
        self.assertIn("flagged=1", out)
        # the same dry 61 minutes with NO work waiting flags nothing
        self.waiting("d61", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 0, out)

    def test_an_unreadable_predicate_is_not_checked_never_no_work(self):
        man = self.manifest({"jobs": [job_entry("d61")]})
        self.log("d61", [run_line("d61", m, "dry") for m in (61, 31, 1)])
        for body in (None, "not json", json.dumps({"other": 1}), json.dumps({"waiting": -1}), json.dumps({"waiting": True}), json.dumps({"waiting": "1"})):
            with self.subTest(body=body):
                p = os.path.join(self.logs, "d61-waiting.json")
                if os.path.lexists(p):
                    os.remove(p)
                if body is not None:
                    self.put("d61-waiting.json", body)
                rc, out = self.go(man)
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", self.lines_for(out, "d61")[0])

    def test_three_exit_2_runs_flag_and_an_unparsed_line_is_not_checked(self):
        man = self.manifest({"jobs": [job_entry("three"), job_entry("two"), job_entry("bad")]})
        self.log("three", [run_line("three", 30, rc=0), run_line("three", 20, rc=2), run_line("three", 10, rc=2), run_line("three", 1, rc=2)])
        self.log("two", [run_line("two", 30, rc=2), run_line("two", 20, rc=0), run_line("two", 10, rc=2), run_line("two", 1, rc=2)])
        self.log("bad", [run_line("bad", 30, rc=2), "this is not a run line", run_line("bad", 1, rc=2)])
        for j in ("three", "two", "bad"):
            self.waiting(j, 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)           # 2 wins over 1
        self.assertIn("FLAG", self.lines_for(out, "three")[0])
        self.assertIn("exit 2", self.lines_for(out, "three")[0])
        self.assertIn("clear", self.lines_for(out, "two")[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "bad")[0])
        self.assertNotIn("clear", self.lines_for(out, "bad")[0])
        self.assertIn("flagged=1 not_checked=1 clear=1", out)

    def test_an_empty_log_and_a_log_with_only_a_partial_line_are_not_checked_no_traceback(self):
        man = self.manifest({"jobs": [job_entry("empty"), job_entry("part"), job_entry("blank")]})
        self.put("empty-runs.jsonl", "")
        self.put("part-runs.jsonl", '{"ts": "2026-12-07 08:')
        self.put("blank-runs.jsonl", "\n\n  \n")
        for j in ("empty", "part", "blank"):
            self.waiting(j, 1)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertNotIn("Traceback", out)
        for j in ("empty", "part", "blank"):
            self.assertIn("NOT CHECKED", self.lines_for(out, j)[0])
            self.assertNotIn("clear", self.lines_for(out, j)[0])
        self.assertIn("not_checked=3", out)

    def sweep_line(self, would_write, shadow="True", extra=""):
        # the dry line tools/sweep_tick.py:718 prints (no ts, no writes key)
        return "sweep tick visits=4 waiting=1 pass=0 fail=0 not_checked=0 would_write=%s shadow=%s%s" % (would_write, shadow, extra)

    def test_a_sweep_tick_shadow_line_with_would_write_is_dry_with_work(self):
        man = self.manifest({"jobs": [job_entry("sw"), job_entry("zero"), job_entry("live")]})
        # shadow=True would_write=3 after a ts-carrying dry run that began 61 min ago
        self.log("sw", [run_line("sw", 61, "dry"), self.sweep_line(3), self.sweep_line(2)])
        self.log("zero", [run_line("zero", 61, "dry"), self.sweep_line(0)])
        self.log("live", [run_line("live", 61, "apply"), self.sweep_line(0, "False")])
        for j in ("sw", "zero", "live"):
            self.waiting(j, 1)
        rc, out = self.go(man)
        self.assertEqual(rc, 1, out)
        self.assertIn("FLAG", self.lines_for(out, "sw")[0])
        self.assertIn("dry with 1 waiting", self.lines_for(out, "sw")[0])
        self.assertIn("clear", self.lines_for(out, "zero")[0])
        self.assertIn("clear", self.lines_for(out, "live")[0])

    def test_a_shadow_line_with_writes_above_zero_or_a_broken_shape_is_not_dry(self):
        man = self.manifest({"jobs": [job_entry("w"), job_entry("bad"), job_entry("nots")]})
        self.log("w", [run_line("w", 90, "dry"), self.sweep_line(3, extra=" writes=2")])
        self.log("bad", [run_line("bad", 90, "dry"), "sweep tick visits=4 would_write=x shadow=True"])
        self.log("nots", [self.sweep_line(3), self.sweep_line(3)])
        for j in ("w", "bad", "nots"):
            self.waiting(j, 1)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("clear", self.lines_for(out, "w")[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "bad")[0])
        # shadow lines alone carry no time: the age of the dry run is NOT CHECKED, never guessed
        self.assertIn("NOT CHECKED", self.lines_for(out, "nots")[0])

    def test_a_half_written_last_line_is_skipped_and_counted(self):
        man = self.manifest({"jobs": [job_entry("h")]})
        self.log("h", [run_line("h", 5)], tail='\n{"ts": "2026-12-07 08:')
        self.waiting("h", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 0, out)
        self.assertIn("half_written=1", out)

    def test_the_report_slice_sends_and_writes_nothing_else(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 5)])
        self.waiting("a", 0)
        before = {}
        for dp, _, fs in os.walk(self.root):
            for f in fs:
                p = os.path.join(dp, f)
                with open(p, "rb") as fh:
                    before[p] = fh.read()
        calls = []
        rec = lambda *a, **k: calls.append((a, k))  # noqa: E731
        with mock.patch.object(subprocess, "run", rec), mock.patch.object(subprocess, "Popen", rec), \
                mock.patch.object(subprocess, "call", rec), mock.patch.object(subprocess, "check_output", rec), \
                mock.patch.object(os, "system", rec), mock.patch.object(socket, "socket", rec), \
                mock.patch.object(socket, "create_connection", rec):
            rc, out = self.go(man)
        self.assertEqual(rc, 0, out)
        self.assertEqual(calls, [])
        after = {}
        for dp, _, fs in os.walk(self.root):
            for f in fs:
                p = os.path.join(dp, f)
                with open(p, "rb") as fh:
                    after[p] = fh.read()
        self.assertEqual(sorted(set(after) - set(before)), [self.report])
        self.assertEqual({p: v for p, v in before.items()}, {p: after[p] for p in before})
        # no --report: nothing at all is written
        os.remove(self.report)
        rc, out = self.go(man, report=False)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.lexists(self.report))

    def test_a_failed_report_write_keeps_the_old_report(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 5)])
        self.waiting("a", 0)
        old = b"OLD REPORT\n"
        # 1: a folder at the path
        os.mkdir(self.report)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertTrue(os.path.isdir(self.report))
        os.rmdir(self.report)
        # 2: a symlink at the path (its target must stay as it was)
        target = os.path.join(self.root, "target.txt")
        with open(target, "wb") as f:
            f.write(old)
        os.symlink(target, self.report)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertTrue(os.path.islink(self.report))
        with open(target, "rb") as f:
            self.assertEqual(f.read(), old)
        os.remove(self.report)
        # 3: a read-only folder holding the old report
        ro = os.path.join(self.root, "ro")
        os.mkdir(ro)
        rp = os.path.join(ro, "report.json")
        with open(rp, "wb") as f:
            f.write(old)
        os.chmod(rp, 0o444)
        os.chmod(ro, 0o555)
        self.addCleanup(os.chmod, ro, 0o755)
        self.assertFalse(os.access(ro, os.W_OK), "the test needs a folder this user cannot write")
        self.report = rp
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", out)
        with open(rp, "rb") as f:
            self.assertEqual(f.read(), old)
        self.assertEqual(os.listdir(ro), ["report.json"])

    def test_a_good_second_run_replaces_the_report_whole(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 5)])
        self.waiting("a", 0)
        with open(self.report, "w") as f:
            f.write("x" * 5000)
        rc, out = self.go(man)
        self.assertEqual(rc, 0, out)
        doc = self.report_doc()
        self.assertEqual(doc["summary"], {"jobs": 1, "flagged": 0, "not_checked": 0, "clear": 1})
        self.assertEqual(sorted(os.listdir(self.root)), ["logs", "man.json", "report.json"])

    def test_hostile_logs_and_manifests_give_no_traceback(self):
        good = self.manifest({"jobs": [job_entry("a")]})
        self.waiting("a", 0)
        opened = []
        real_open = os.open

        def spy(path, *a, **k):
            opened.append(os.fspath(path))
            return real_open(path, *a, **k)

        cases = {}
        # 1: a 1 MB line
        self.log("a", [run_line("a", 5), "x" * 1_000_000, run_line("a", 1)])
        cases["1MB line"] = (good, NOW)
        # 2: NUL bytes
        self.put("a-runs.jsonl", b"\x00\x00" + run_line("a", 1).encode() + b"\x00\n", raw=True)
        cases["NUL bytes"] = (good, NOW)
        # 3: a job name with a path, a newline
        cases["path name"] = (self.manifest({"jobs": [job_entry("../../etc/passwd")]}, "m3.json"), NOW)
        cases["newline name"] = (self.manifest({"jobs": [job_entry("a\nb")]}, "m4.json"), NOW)
        # 4: a manifest that is a list, one with a log path, one with a switch path
        cases["list manifest"] = (self.manifest([1, 2]), NOW)
        cases["log path"] = (self.manifest({"jobs": [job_entry("a", log="../x.jsonl")]}, "m5.json"), NOW)
        cases["predicate path"] = (self.manifest({"jobs": [job_entry("a", predicate={"name": "waiting", "file": "/etc/passwd"})]}, "m6.json"), NOW)
        # 5: a clock that is a string
        cases["string clock"] = (good, "2026-12-07 09:00")
        cases["naive clock"] = (good, datetime.datetime(2026, 12, 7, 9, 0))
        n = 0
        for why, (man, clock) in cases.items():
            with self.subTest(why):
                opened.clear()
                with mock.patch.object(os, "open", spy):
                    rc, out = self.go(man, now=clock)
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", out)
                self.assertNotIn("Traceback", out)
                for p in opened:
                    ap = os.path.realpath(p)
                    self.assertTrue(ap.startswith(os.path.realpath(self.root) + os.sep) or ap.startswith("/proc") or ap.startswith("/dev"), p)
                n += 1
        self.assertEqual(n, 9)

    def test_hostile_command_line_gives_no_traceback(self):
        for argv in (["--logs", self.root + "/nope", "--manifest", self.root + "/nope.json"], [], ["--now", "garbage", "--logs", self.logs, "--manifest", self.manifest({"jobs": [job_entry("a")]})]):
            with self.subTest(argv=argv):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    rc = hw.main(argv, now=NOW if "--now" not in argv else None)
                self.assertEqual(rc, 2)
                self.assertNotIn("Traceback", out.getvalue())

    def test_a_log_that_is_a_folder_or_symlink_is_not_checked_for_that_job_only(self):
        man = self.manifest({"jobs": [job_entry("dir"), job_entry("link"), job_entry("ok")]})
        os.mkdir(os.path.join(self.logs, "dir-runs.jsonl"))
        other = self.log("ok", [run_line("ok", 5)])
        os.symlink(other, os.path.join(self.logs, "link-runs.jsonl"))
        for j in ("dir", "link", "ok"):
            self.waiting(j, 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", self.lines_for(out, "dir")[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "link")[0])
        self.assertIn("clear", self.lines_for(out, "ok")[0])

    def test_replayed_morning_logs_flag_one_line_per_job(self):
        # SYNTHETIC stand-ins for the six 07-12 07:1x logs (the real .out files were not read): each one broken one way
        morning = datetime.datetime(2026, 12, 7, 7, 40, tzinfo=DUBAI)

        def at(job, hh_mm, mode, rc):
            return json.dumps({"ts": "2026-12-07 " + hh_mm, "job": job, "mode": mode, "rc": rc})
        names = ["pickup-tick", "ready-fix", "exit-tick", "merge-tick", "read-tick", "sweep-tick"]
        man = self.manifest({"jobs": [job_entry(n) for n in names]})
        for n in names:
            self.waiting(n, 3)
        self.log("pickup-tick", [at("pickup-tick", h, "dry", 0) for h in ("05:10", "06:10", "07:10")])
        self.log("ready-fix", [at("ready-fix", h, "dry", 0) for h in ("05:15", "06:15", "07:15")])
        self.log("exit-tick", [at("exit-tick", h, "apply", 2) for h in ("06:12", "06:42", "07:12")])
        self.log("merge-tick", [at("merge-tick", h, "apply", 2) for h in ("06:13", "06:43", "07:13")])
        self.log("read-tick", [at("read-tick", "03:14", "apply", 0)], age_min=(morning - datetime.datetime(2026, 12, 7, 3, 14, tzinfo=DUBAI)).total_seconds() / 60)
        # sweep-tick has no log file at all
        for n in names[:4]:
            os.utime(os.path.join(self.logs, n + "-runs.jsonl"), ((morning - datetime.timedelta(minutes=20)).timestamp(),) * 2)
        rc, out = self.go(man, now=morning)
        self.assertEqual(rc, 1, out)
        for n in names:
            self.assertEqual(len(self.lines_for(out, n)), 1, out)
            self.assertIn("FLAG", self.lines_for(out, n)[0])
        self.assertIn("flagged=6", out)
        self.assertEqual(len(self.report_doc()["jobs"]), 6)

    def test_ci_command_line_runs_end_to_end(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 5)])
        self.waiting("a", 0)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "headless_watch.py"), "--manifest", man, "--logs", self.logs,
                            "--now", NOW.strftime("%Y-%m-%d %H:%M"), "--report", self.report], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stderr, "")
        self.assertIn("jobs=1 flagged=0 not_checked=0 clear=1", r.stdout)


class Hawkeye1062(Base):
    def test_duplicate_json_keys_are_not_checked_never_last_wins(self):
        # manifest (top level and a job), predicate file, log line: each is NOT CHECKED for what it breaks
        ok = json.dumps({"jobs": [job_entry("a")]})
        dup_top = ok[:-1] + ', "jobs": []}'
        dup_job = ok.replace('"interval": 60', '"interval": 60, "interval": 5')
        self.assertNotEqual(dup_job, ok)
        for why, text in (("top", dup_top), ("job", dup_job)):
            with self.subTest(why):
                self.log("a", [run_line("a", 5)])
                self.waiting("a", 0)
                rc, out = self.go(self.manifest(text))
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", out)
                self.assertFalse(os.path.lexists(self.report))
        man = self.manifest({"jobs": [job_entry("p"), job_entry("l")]})
        self.put("p-waiting.json", '{"waiting": 0, "waiting": 5}')
        self.log("p", [run_line("p", 5)])
        self.waiting("l", 0)
        good = json.loads(run_line("l", 5))
        self.log("l", ['{"ts": "%s", "job": "l", "mode": "apply", "rc": 0, "rc": 2}' % good["ts"]])
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", self.lines_for(out, "p")[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "l")[0])
        self.assertIn("not_checked=2", out)

    def test_a_missing_log_with_an_unreadable_predicate_is_not_checked_not_silent(self):
        man = self.manifest({"jobs": [job_entry("gone")]})
        for body in (None, "not json", json.dumps({"other": 1}), '{"waiting": 0, "waiting": 1}'):
            with self.subTest(body=body):
                p = os.path.join(self.logs, "gone-waiting.json")
                if os.path.lexists(p):
                    os.remove(p)
                if body is not None:
                    self.put("gone-waiting.json", body)
                rc, out = self.go(man)
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", self.lines_for(out, "gone")[0])
                self.assertNotIn("FLAG", self.lines_for(out, "gone")[0])
        # the readable predicate keeps the old answer: missing log = FLAG silent
        self.waiting("gone", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 1, out)
        self.assertIn("silent", self.lines_for(out, "gone")[0])

    def test_other_log_and_predicate_combinations(self):
        man = self.manifest({"jobs": [job_entry("old"), job_entry("bad")]})
        self.log("old", [run_line("old", 130)], age_min=121)      # silent by mtime, predicate unreadable
        self.log("bad", ["{not json"])                            # bad log, predicate readable
        self.waiting("bad", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", self.lines_for(out, "old")[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "bad")[0])


if __name__ == "__main__":
    unittest.main()


class Romanoff0945(Base):
    def ts_line(self, ts, job="a"):
        return '{"ts": %s, "job": "%s", "mode": "apply", "rc": 0}' % (ts, job)

    def test_ap2_a_stale_last_line_ts_with_a_fresh_mtime_is_silent(self):
        man = self.manifest({"jobs": [job_entry("old"), job_entry("fresh")]})
        self.log("old", [run_line("old", 0).replace(stamp(0), "2020-01-01 00:00")], age_min=0)
        self.log("fresh", [run_line("fresh", 5)], age_min=0)
        self.waiting("old", 0)
        self.waiting("fresh", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 1, out)
        self.assertIn("FLAG", self.lines_for(out, "old")[0])
        self.assertIn("silent", self.lines_for(out, "old")[0])
        self.assertIn("clear", self.lines_for(out, "fresh")[0])

    def test_ap2_a_last_line_ts_just_inside_two_intervals_is_not_silent(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 119)])
        self.waiting("a", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 0, out)

    def test_ap2_a_shadow_last_line_has_no_ts_so_only_the_mtime_counts(self):
        man = self.manifest({"jobs": [job_entry("a")]})
        self.log("a", [run_line("a", 500), "sweep tick visits=4 waiting=1 pass=0 fail=0 not_checked=0 would_write=0 shadow=True"])
        self.waiting("a", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 0, out)

    def test_ap2_a_future_string_bool_or_nan_ts_is_not_checked_never_clear(self):
        fut = (NOW + datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")
        for why, ts in (("future", '"%s"' % fut), ("string", '"yesterday"'), ("bool", "true"),
                        ("nan", "NaN"), ("inf", "Infinity"), ("number", "1e999")):
            with self.subTest(why):
                man = self.manifest({"jobs": [job_entry("a")]})
                self.log("a", [self.ts_line(ts)])
                self.waiting("a", 0)
                rc, out = self.go(man)
                self.assertEqual(rc, 2, out)
                self.assertIn("NOT CHECKED", self.lines_for(out, "a")[0])
                self.assertNotIn("clear", self.lines_for(out, "a")[0])

    def test_shadow_dry_with_work_pending_stays_rc_2_and_prints_a_work_pending_line(self):
        man = self.manifest({"jobs": [job_entry("nots"), job_entry("idle")]})
        self.log("nots", [self.shadow(3), self.shadow(3)])
        self.log("idle", [self.shadow(3), self.shadow(3)])
        self.waiting("nots", 7)
        self.waiting("idle", 0)
        rc, out = self.go(man)
        self.assertEqual(rc, 2, out)
        pend = [x for x in out.splitlines() if x.startswith("work pending")]
        self.assertEqual(len(pend), 1, out)
        self.assertIn("nots", pend[0])
        self.assertIn("7 waiting", pend[0])
        self.assertIn("dry age unknown", pend[0])
        self.assertIn("NOT CHECKED", self.lines_for(out, "nots")[0])

    def shadow(self, n):
        return "sweep tick visits=4 waiting=1 pass=0 fail=0 not_checked=0 would_write=%s shadow=True" % n
