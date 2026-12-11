"""Row 1890 piece A (goal G11): the cut runner tools/cut_run.py and its install doc. Nothing here runs the real cut, calls GitHub or sends a message: the cut command, the Dum-E reader and the message sender are fakes."""
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cut_run  # noqa: E402
import daily_cut  # noqa: E402

DOC = os.path.join(ROOT, "docs", "cut-run-install.md")
CUT_TXT = "DAILY CUT (cut possible) last release v1.3.4 (abc12345) | 3 merged PRs since v1.3.4; 2 user-visible: #7, #9 | would cut v1.3.5: branch release-v1.3.5 and tag v1.3.5-rc1 on deadbeef | dry run: nothing created."
SKIP_TXT = "DAILY CUT (no cut) last release v1.3.4 (abc12345) | 2 merged PRs since v1.3.4; 0 user-visible:  | 0 user-visible, below this run's minimum 1: no cut now."
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 2, 0, 0, 7, tzinfo=DUBAI)
FORBIDDEN = ("deadline", "by midnight", "finish by", "must end")


def run_of(rc, text):
    calls = []

    def run(argv):
        calls.append(argv)
        return rc, text + "\n"
    run.calls = calls
    return run


class Clock:
    """a fake clock and sleep: sleep(n) moves the clock n seconds, no real waiting"""
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, n):
        self.sleeps.append(n)
        self.t += n


class SeqReader:
    """a Dum-E reader that answers read k with the k-th list of runs (the last one repeats)"""
    def __init__(self, seq):
        self.seq, self.calls = seq, []

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        return {"runs": self.seq[min(len(self.calls) - 1, len(self.seq) - 1)]}


def job(name, status="completed", conclusion="success"):
    return {"id": 1, "name": name, "status": status, "conclusion": conclusion}


class JobsReader:
    """run.list answers one Tests run with an id; run.jobs answers the given reply (the real shape {run, jobs}), or fails"""
    def __init__(self, jobs=None, fail=False, total=None, status="in_progress"):
        self.jobs, self.fail, self.total, self.status, self.calls = jobs, fail, total, status, []

    def read(self, op, target, payload):
        self.calls.append(op)
        if op == "run.list":
            r = wf("Tests", status=self.status, conclusion="success" if self.status == "completed" else None)
            r["id"] = 777
            return {"runs": [r]}
        if self.fail:
            raise daily_cut.ReadFailed(op, {"status": "error"})
        d = {"run": 777, "jobs": self.jobs}
        if self.total is not None:
            d["total_count"] = self.total
        return d


class Reader:
    """a Dum-E reader that answers run.list from a list of runs, or fails"""
    def __init__(self, runs=None, fail=False):
        self.runs, self.fail, self.calls = runs, fail, []

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        if self.fail:
            raise daily_cut.ReadFailed(op, {"status": "error"})
        return {"runs": self.runs or []}


def read_gates_of(reader):
    return cut_run.read_gates(reader, "v1.3.5")


CUT_SHA = "deadbeef" + "0" * 32      # the commit CUT_TXT cuts on ("on deadbeef")


def wf(name, conclusion="success", status="completed", at="2026-12-02T00:10:00Z", sha=CUT_SHA):
    return {"name": name, "conclusion": conclusion, "status": status, "created_at": at, "head_sha": sha}


class Schedule(unittest.TestCase):
    def test_install_doc_lines_name_0800_and_2000_utc_and_no_deadline_words(self):
        with open(DOC) as f:
            doc = f.read()
        lines = [x.strip() for x in doc.splitlines() if "cut_run.py" in x and x.strip().startswith("0 ")]
        self.assertEqual(len(lines), 1, "exactly one cron line")
        self.assertEqual(lines[0].split()[:5], ["0", "8,20", "*", "*", "*"])       # 08:00 and 20:00 UTC = 12:00 and 00:00 Dubai
        self.assertNotIn("flock", lines[0])                                          # the runner takes the lock itself
        self.assertIn("--min 1", lines[0])
        for need in ("00:00 and 12:00 Dubai", "20:00 and 08:00 UTC", "NOT CHECKED", "Step 1: check the tower timezone", "Exactly 1 cut line", "takes as long as it takes"):
            self.assertIn(need, doc)
        self.assertLess(doc.index("Step 1"), doc.index("Step 2"))
        with open(os.path.join(ROOT, "tools", "cut_run.py")) as f:
            code = f.read()
        for text in (doc, code):
            for w in FORBIDDEN:
                self.assertNotIn(w, text.lower())

    def test_the_install_document_names_the_crash_records(self):
        with open(DOC) as f:
            doc = f.read()
        for need in ("pid and the start time of that process", "missed-failed.<slot>", "cutpending.<slot>.held", "600 seconds", "written before the send", "same ticket and key"):
            self.assertIn(need, doc)


class Runner(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.state = self.d.name
        self.addCleanup(self.d.cleanup)
        self.lines = []
        self.clock = Clock()
        self.real_alert = daily_cut.alert_jarvis
        self.slot_sent = []

        def no_real(*a, **k):
            raise AssertionError("real alert in a test")
        p = mock.patch.object(daily_cut, "alert_jarvis", no_real)       # a missing alert= can never message anyone
        p.start()
        self.addCleanup(p.stop)

    def slot_alert(self, why, slot, kind):
        self.slot_sent.append((kind, slot, why))
        return {"status": "sent"}

    def go(self, text=CUT_TXT, rc=0, reader=None, alert=None, extra=()):
        run = run_of(rc, text)
        alerts = []
        rc_out = cut_run.main(["--state", self.state, "--macos-workflow", "macOS smoke", *extra], run=run, reader=reader or Reader([wf("Tests"), wf("macOS smoke")]),
                              alert=alert or (lambda why: alerts.append(why) or {"status": "sent"}), now=NOW, out=self.lines.append,
                              sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        return rc_out, run, alerts

    def touch(self, name, text="x"):
        with open(os.path.join(self.state, name), "w") as f:
            f.write(text)
        if name == "cut.apply":                                              # row 2064: the live cut needs 3 clean dry records within 72 h of NOW
            os.makedirs(os.path.join(self.state, "cut-dry"), exist_ok=True)
            for slot in ("2026-11-30-12", "2026-12-01-00", "2026-12-01-12"):
                with open(os.path.join(self.state, "cut-dry", slot + ".json"), "w") as f:
                    json.dump({"slot": slot, "when": slot + ":00", "exit": 0, "state": "cut", "alert": "no", "clean": True}, f)

    def test_apply_flag_only_with_the_apply_file(self):
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--no-send", "--state", self.state, "--min", "1"])
        self.assertNotIn("--apply", run.calls[0])
        self.touch("cut.apply")
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--state", self.state, "--apply", "--min", "1"])
        self.touch("cut.version", "1.5.0\n")
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--state", self.state, "--apply", "--min", "1", "--version", "1.5.0"])
        os.remove(os.path.join(self.state, "cut.apply"))
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--no-send", "--state", self.state, "--min", "1", "--version", "1.5.0"])
        self.assertTrue(self.lines[0].startswith("CUT RUN dry:"))
        self.assertTrue(os.path.isfile(cut_run.DAILY_CUT))

    def test_cut_text_becomes_the_cut_file_and_not_checked_text_gives_no_cut(self):
        self.touch("cut.apply")                                          # the cut file is written only with cut.apply
        rc, _, alerts = self.go(reader=Reader([wf("Tests"), wf("macOS smoke", "failure"), wf("Scan", "failure")]))
        path = os.path.join(self.state, "cut.json")
        with open(path) as f:
            cut = json.load(f)
        self.assertEqual(cut, {"tag": "v1.3.5", "ubuntu": "pass", "macos": "fail", "published": False, "actor": "cut-run", "when": "2026-12-02T00:00:07+04:00"})
        self.assertEqual((rc, alerts), (0, []))
        import release_tick
        self.assertEqual(release_tick.read_cut(path), (cut, None))      # the cut tick reads the file as written
        self.assertEqual(self.lines[-1], CUT_TXT)                        # the cut text is the last line printed
        # a gate that is not read is never final: no new cut file, rc 2 (the older file stays)
        os.remove(path)
        rc, _, alerts = self.go(reader=Reader(fail=True))
        self.assertEqual((os.path.exists(path), rc), (False, 2))
        got_ub = read_gates_of(Reader(fail=True))
        self.assertEqual((got_ub["ubuntu"], got_ub["macos"]), (None, "not run"))
        # the gate runs are read from the branch the cut creates
        r = Reader([wf("Tests")])
        self.go(reader=r)
        self.assertEqual(r.calls[0][0], "run.list")
        self.assertEqual(r.calls[0][2]["branch"], "release-v1.3.5")
        # texts that are not a cut: no file, the old one stays, rc 1
        with open(path) as f:
            before = f.read()
        for bad in ("DAILY CUT (no cut) last release unknown | NOT CHECKED: release.list is not complete", "DAILY CUT (no cut) NO GREEN COMMIT in the newest 60 commits",
                    CUT_TXT.replace("dry run: nothing created.", "NOT DONE: the Dum-E switch for daily_cut is off"), CUT_TXT + " REPORT ONLY", "garbage"):
            if os.path.exists(path):
                os.remove(path)
            rc, _, alerts = self.go(text=bad)
            self.assertFalse(os.path.exists(path), bad)
            self.assertEqual((rc, len(alerts)), (1, 1), bad)
        with open(path, "w") as f:
            f.write(before)
        self.go(text="DAILY CUT (no cut) NO GREEN COMMIT")
        with open(path) as f:
            self.assertEqual(f.read(), before)
        # a skip is no cut and no alert
        os.remove(path)
        rc, _, alerts = self.go(text=SKIP_TXT)
        self.assertEqual((rc, alerts, os.path.exists(path)), (0, [], True))              # a skip is written as {skipped: true}
        with open(path) as f:
            self.assertEqual(json.load(f)["skipped"], True)

    def test_a_failed_cut_alerts_once(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        rc, _, alerts = self.go(rc=3, text="Traceback")
        self.assertEqual((rc, len(alerts)), (1, 1))
        self.assertIn("exited 3", alerts[0])
        self.assertIn("alert=sent", self.lines[0])
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        rc, _, alerts = self.go(text="no cut line at all")                # rc 0 but no DAILY CUT line: also a failure
        self.assertEqual((rc, len(alerts)), (1, 1))
        # the real notifier of daily_cut: two failed runs the same day send one message
        sent = []

        def sub(argv, **k):
            sent.append(argv)
            return mock.Mock(returncode=0)
        with mock.patch.object(daily_cut, "alert_jarvis", self.real_alert), mock.patch.object(daily_cut, "STATE", self.state), mock.patch.object(daily_cut.os.path, "exists", return_value=True), \
                mock.patch.object(daily_cut.subprocess, "run", side_effect=sub):
            for text in ("DAILY CUT (no cut) NOT CHECKED: one", "DAILY CUT (no cut) NO GREEN COMMIT: two"):
                run = run_of(0, text)
                with mock.patch.object(cut_run.os.path, "exists", side_effect=lambda p: False if p.endswith(".claim") or "cutfail-" in p else True):
                    self.assertEqual(cut_run.main(["--state", self.state], run=run, reader=Reader(), now=NOW, out=self.lines.append), 1)
        self.assertEqual(len(sent), 2)                                                                     # one message per slot AND cause (two causes, one slot)
        self.assertIn("alert=", self.lines[-2])
        # an alert that cannot be sent is said in the run line, never raised
        def boom(why):
            raise RuntimeError("down")
        rc, _, _ = self.go(text="DAILY CUT (no cut) NOT CHECKED", alert=boom)
        self.assertEqual(rc, 1)
        self.assertIn("alert=failed (RuntimeError)", self.lines[-2])

    def alert_files(self):
        return sorted(n for n in os.listdir(self.state) if n.startswith(("cutpending.", "cutfail-")) or n.endswith(".held") or ".held." in n)

    def test_a_dry_run_sends_no_alert(self):
        for text, rc in (("Traceback", 3), ("no cut line at all", 0), ("DAILY CUT (no cut) NOT CHECKED: one", 0)):
            rc_out, _, alerts = self.go(rc=rc, text=text)
            self.assertEqual(rc_out, 1, text)
            self.assertEqual((alerts, self.slot_sent), ([], []), text)
            self.assertIn("alert=none (dry run)", self.lines[0], text)
            self.lines.clear()

    def test_a_dry_run_writes_no_alert_files(self):
        self.go(rc=3, text="Traceback")
        self.go(text="DAILY CUT (no cut) NOT CHECKED: one")
        self.assertEqual(self.alert_files(), [])

    def test_a_hostile_dry_run_sends_nothing_without_a_crash(self):
        os.mkdir(os.path.join(self.state, "cut.apply"))                      # case 1: cut.apply is a directory
        rc, run, alerts = self.go(rc=3, text="Traceback")
        self.assertEqual((rc, run.calls, alerts, self.slot_sent, self.alert_files()), (2, [], [], [], []))
        os.rmdir(os.path.join(self.state, "cut.apply"))
        self.lines.clear()
        long_slot = "s" * 230                                                # case 2: a long slot name (started.<slot> still fits the 255 byte file name limit, cutpending.<slot>.<cause> does not; 100000 characters already fails at started.<slot>, outside this row)
        with mock.patch.object(cut_run, "slot_of", return_value=long_slot):
            rc, _, alerts = self.go(rc=3, text="Traceback")
        self.assertEqual((rc, alerts, self.slot_sent), (1, [], []))
        self.assertIn("alert=none (dry run)", self.lines[-2] if len(self.lines) > 1 else self.lines[-1])
        self.assertEqual(self.alert_files(), [])

    def test_a_dry_run_that_finds_the_lock_held_sends_nothing(self):
        first = cut_run.take_lock(self.state)
        self.assertIsNotNone(first)
        self.addCleanup(first.close)
        run = run_of(0, CUT_TXT)
        alerts = []
        rc = cut_run.main(["--state", self.state], run=run, reader=Reader([wf("Tests")]), alert=lambda why: alerts.append(why) or {"status": "sent"}, now=NOW, out=self.lines.append,
                          sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        self.assertEqual((rc, run.calls, alerts, self.slot_sent), (0, [], [], []))
        self.assertEqual(self.alert_files(), [])
        self.assertTrue(self.lines[0].startswith("CUT RUN held"))
        self.assertIn("alert=none (dry run)", self.lines[0])

    def test_cron_line_runs_python3_explicitly_and_the_file_is_executable_in_git(self):
        line = cut_run.cron_line("/r", "/s", "/l")
        self.assertIn("python3 /r/tools/cut_run.py", line)
        self.assertNotIn("flock", line)
        self.assertTrue(line.split(" * * * ")[1].startswith("python3 /r/tools/cut_run.py"))
        out = []
        cut_run.main(["--print-cron", "--repo", "/r", "--state", "/s", "--logs", "/l"], out=out.append)
        self.assertEqual(out, [line])
        repo = os.path.abspath(ROOT)
        ls = subprocess.run(["git", "ls-files", "-s", "tools/cut_run.py"], cwd=repo, capture_output=True, text=True).stdout
        self.assertTrue(ls.startswith("100755 "), ls)
        with open(os.path.join(ROOT, "tools", "cut_run.py")) as f:
            self.assertEqual(f.readline().strip(), "#!/usr/bin/env python3")
        with open(DOC) as f:
            doc = f.read()
        self.assertIn(cut_run.cron_line("<REPO>", "<STATE>", "<LOGS>"), doc)      # the doc line is what print-cron prints

    def test_gates_are_reread_until_final(self):
        self.touch("cut.apply")
        pend = [wf("Tests", status="in_progress", conclusion=None), wf("macOS smoke")]
        done = [wf("Tests"), wf("macOS smoke")]
        r = SeqReader([pend, pend, done])
        rc, _, alerts = self.go(reader=r)
        self.assertEqual((rc, len(r.calls), self.clock.sleeps), (0, 3, [300, 300]))
        with open(os.path.join(self.state, "cut.json")) as f:
            self.assertEqual(json.load(f)["ubuntu"], "pass")
        # a macOS run still going is waited for too
        os.remove(os.path.join(self.state, "cut.json"))
        r = SeqReader([[wf("Tests"), wf("macOS smoke", status="queued", conclusion=None)], done])
        self.go(reader=r)
        self.assertEqual(len(r.calls), 2)

    def test_gates_pending_forever_give_no_cut_file_and_rc_2(self):
        self.touch("cut.apply")
        pend = [wf("Tests", status="queued", conclusion=None)]
        r = SeqReader([pend])
        rc, _, alerts = self.go(reader=r, extra=("--poll", "100", "--wait", "450"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        self.assertEqual(len(alerts), 1)
        self.assertIn("NOT DONE", alerts[0])
        self.assertEqual(len(r.calls), 5)                                  # reads at 0, 100, 200, 300, 400 seconds
        self.assertLessEqual(self.clock.t, 450)
        self.assertIn("state=not_checked", self.lines[0])

    def test_dry_run_writes_nothing_and_apply_writes_atomically(self):
        rc, _, alerts = self.go()
        self.assertEqual((rc, alerts), (0, []))
        self.assertEqual(sorted(os.listdir(self.state)), ["cut-dry", cut_run.LOCK_NAME, "done.2026-12-02-00", "started.2026-12-02-00"])   # dry record, lock, start and end markers only: no cut.json, no tmp file
        shown = [x for x in self.lines if x.startswith("WOULD WRITE ")]
        self.assertEqual(len(shown), 1)
        self.assertEqual(json.loads(shown[0].split(": ", 1)[1])["tag"], "v1.3.5")
        self.assertEqual(self.lines[-1], CUT_TXT)
        self.touch("cut.apply")
        with mock.patch.object(cut_run.os, "replace", wraps=os.replace) as rep:
            self.go()
        self.assertEqual(rep.call_count, 1)
        self.assertTrue(rep.call_args[0][0].endswith(".tmp"))
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut.json")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json.tmp")))

    def test_install_doc_is_utc_safe_and_says_do_not_install_both(self):
        with open(DOC) as f:
            doc = f.read()
        self.assertIn("named exactly `Tests`", doc)
        self.assertIn("until `--macos-workflow` names one", doc)
        for need in ("Do not install both", "daily_cut", "crontab -l | grep -E 'daily_cut|cut_run'", "Asia/Dubai", "env -u TZ date +%z", "must never both be active"):
            self.assertIn(need, doc)
        self.assertNotIn("date +%Z", doc)
        self.assertNotIn("+04", doc)
        self.assertNotIn("flock -n", doc)

    def test_macos_never_blocks_the_cut(self):
        self.touch("cut.apply")
        ub = wf("Tests")
        mq = wf("macOS smoke", status="queued", conclusion=None)
        r = SeqReader([[ub, mq]])
        rc, _, alerts = self.go(reader=r, extra=("--poll", "100", "--wait", "450"))
        self.assertEqual((rc, alerts), (0, []))
        with open(os.path.join(self.state, "cut.json")) as f:
            got = json.load(f)
        self.assertEqual((got["ubuntu"], got["macos"]), ("pass", "not run"))
        self.assertEqual(len(r.calls), 5)                                  # both gates reread to the end of the wait
        self.assertIn("recorded not run", self.lines[0])
        os.remove(os.path.join(self.state, "cut.json"))
        r = SeqReader([[ub, mq], [ub, mq], [ub, wf("macOS smoke")]])      # macOS final inside the wait: its result is used
        self.go(reader=r)
        with open(os.path.join(self.state, "cut.json")) as f:
            self.assertEqual(json.load(f)["macos"], "pass")
        self.assertEqual(len(r.calls), 3)

    def test_the_gate_is_the_exact_ubuntu_workflow(self):
        t1, t2 = "2026-12-02T00:10:00Z", "2026-12-02T00:20:00Z"
        g = cut_run.read_gates(Reader([wf("Tests", "failure", at=t1), wf("Lint (ubuntu)", "success", at=t2), wf("Scan", "success", at=t2)]), "v1.3.5")
        self.assertEqual(g["ubuntu"], "fail")
        g = cut_run.read_gates(Reader([wf("Ubuntu gate", "success"), wf("Tests (ubuntu)", "success")]), "v1.3.5")       # another name never counts
        self.assertIsNone(g["ubuntu"])
        g = cut_run.read_gates(Reader([wf("Tests"), wf("macOS smoke")]), "v1.3.5")                                     # no macOS workflow named: not run
        self.assertEqual(g["macos"], "not run")
        g = cut_run.read_gates(Reader([wf("Tests"), wf("macOS smoke", "failure")]), "v1.3.5", macos_workflow="macOS smoke")
        self.assertEqual(g["macos"], "fail")
        g = cut_run.read_gates(Reader([wf("Tests", "failure", at=t1), wf("Tests", "success", at=t2)]), "v1.3.5")
        self.assertEqual(g["ubuntu"], "pass")
        g = cut_run.read_gates(Reader([wf("Lint (ubuntu)", "success")]), "v1.3.5")          # no gate run read: never a pass
        self.assertIsNone(g["ubuntu"])

    def test_one_lock_name_and_a_second_start_exits_held_without_reading(self):
        self.assertNotIn("flock", cut_run.cron_line("/r", "/s", "/l"))
        self.assertEqual(cut_run.LOCK_NAME, "daily_cut.lock")
        first = cut_run.take_lock(self.state)
        self.assertIsNotNone(first)
        self.addCleanup(first.close)
        r = Reader([wf("Tests")])
        run = run_of(0, CUT_TXT)
        rc = cut_run.main(["--state", self.state], run=run, reader=r, now=NOW, out=self.lines.append, sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        self.assertEqual((rc, r.calls, run.calls), (0, [], []))
        self.assertTrue(self.lines[0].startswith("CUT RUN held"))

    def test_the_printed_cron_command_cuts(self):
        """The printed cron command runs the cut; a second start while the lock is held exits 0 without a read and sends one alert for the slot, none for the same slot again."""
        import shlex
        out = []
        cut_run.main(["--print-cron", "--repo", "/r", "--state", self.state, "--logs", "/l"], out=out.append)
        line = out[0]
        self.assertNotIn("flock", line)                                       # a second lock on the same file made every start find it held
        cmd = shlex.split(line.split(" * * * ", 1)[1].split(" >> ")[0])
        self.assertEqual(cmd[:2], ["python3", "/r/tools/cut_run.py"])
        args = ["--state", self.state] + cmd[2:]                              # the command form of the line, run with fakes
        self.touch("cut.apply")
        run = run_of(0, CUT_TXT)
        rc = cut_run.main(args, run=run, reader=Reader([wf("Tests")]), now=NOW, out=self.lines.append, sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        self.assertEqual(rc, 0)
        self.assertEqual(len(run.calls), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut.json")))
        self.assertFalse(any(x.startswith("CUT RUN held") for x in self.lines))
        # a start while another holds the lock: exit 0, no read, one alert for the slot, none for the same slot again
        first = cut_run.take_lock(self.state)
        self.addCleanup(first.close)
        sent = []
        for _ in range(2):
            r = Reader([wf("Tests")])
            rc = cut_run.main(args, run=run_of(0, CUT_TXT), reader=r, slot_alert=lambda why, slot, kind: sent.append(slot + " " + why) or {"status": "sent"}, now=NOW, out=self.lines.append)
            self.assertEqual((rc, r.calls), (0, []))
        self.assertEqual(len(sent), 1)
        self.assertIn("2026-12-02-00", sent[0])
        later = NOW.replace(hour=12)                                          # the next slot alerts again
        cut_run.main(args, run=run_of(0, CUT_TXT), reader=Reader([]), slot_alert=lambda why, slot, kind: sent.append(slot + " " + why) or {"status": "sent"}, now=later, out=self.lines.append)
        self.assertEqual(len(sent), 2)

    def test_a_skipped_slot_is_written_atomically_only_with_apply(self):
        rc, _, alerts = self.go(text=SKIP_TXT)
        self.assertEqual((rc, alerts, os.path.exists(os.path.join(self.state, "cut.json"))), (0, [], False))
        self.touch("cut.apply")
        with mock.patch.object(cut_run.os, "replace", wraps=os.replace) as rep:
            rc, _, alerts = self.go(text=SKIP_TXT)
        self.assertEqual((rc, alerts, rep.call_count), (0, [], 1))
        with open(os.path.join(self.state, "cut.json")) as f:
            self.assertEqual(json.load(f), {"skipped": True, "published": False, "actor": "cut-run", "when": "2026-12-02T00:00:07+04:00"})
        import release_tick
        self.assertEqual(release_tick.read_cut(os.path.join(self.state, "cut.json"))[1], None)

    def test_the_ubuntu_gate_reads_the_jobs_and_leaves_the_macos_job_out(self):
        self.touch("cut.apply")
        run = wf("Tests", status="in_progress", conclusion=None)
        run["id"] = 777

        def job(name, status="completed", conclusion="success"):
            return {"id": 1, "name": name, "status": status, "conclusion": conclusion}

        class JobReader(SeqReader):
            def __init__(me, jobs_seq):
                super().__init__([[run]])
                me.jobs_seq, me.jobs_calls = jobs_seq, []

            def read(me, op, target, payload):
                if op == "run.jobs":
                    me.jobs_calls.append((target, payload))
                    return {"run": 777, "jobs": me.jobs_seq[min(len(me.jobs_calls) - 1, len(me.jobs_seq) - 1)]}
                return super().read(op, target, payload)
        # Ubuntu shards green, macOS job queued: ubuntu pass, macos not run, no waiting
        r = JobReader([[job("ubuntu-latest (1)"), job("ubuntu-latest (2)"), job("macos-14", "queued", None)]])
        gates = cut_run.read_gates(r, "v1.3.5")
        self.assertEqual(gates, {"ubuntu": "pass", "macos": "not run"})
        self.assertEqual(r.jobs_calls, [("777", {})])
        # a failed Ubuntu shard with the macOS job queued: fail
        self.assertEqual(cut_run.read_gates(JobReader([[job("ubuntu-latest (1)", conclusion="failure"), job("ubuntu-latest (2)", "in_progress", None), job("macos-14", "queued", None)]]), "v1.3.5")["ubuntu"], "fail")
        # one Ubuntu shard still going: not final
        self.assertEqual(cut_run.read_gates(JobReader([[job("ubuntu-latest (1)"), job("ubuntu-latest (2)", "in_progress", None)]]), "v1.3.5")["ubuntu"], cut_run.PENDING)
        # no Ubuntu job seen: not final (never a guess)
        self.assertEqual(cut_run.read_gates(JobReader([[job("macos-14")]]), "v1.3.5")["ubuntu"], cut_run.PENDING)
        # macOS results: success is pass, failure is fail, skipped is not run
        self.assertEqual(cut_run.read_gates(JobReader([[job("ubuntu-x"), job("macos-14")]]), "v1.3.5")["macos"], "pass")
        self.assertEqual(cut_run.read_gates(JobReader([[job("ubuntu-x"), job("macos-14", conclusion="failure")]]), "v1.3.5")["macos"], "fail")
        self.assertEqual(cut_run.read_gates(JobReader([[job("ubuntu-x"), job("macos-14", conclusion="skipped")]]), "v1.3.5")["macos"], "not run")
        # through the runner: the cut is written at once with macos not run
        r = JobReader([[job("ubuntu-latest"), job("macos-14", "queued", None)]])
        rc = cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=r, alert=lambda why: self.fail(why), now=NOW, out=self.lines.append,
                          sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        with open(os.path.join(self.state, "cut.json")) as f:
            got = json.load(f)
        self.assertEqual((rc, got["ubuntu"], got["macos"], self.clock.sleeps), (0, "pass", "not run", []))
        # a job read that fails: the run is not final (bounded wait, no cut)
        class NoJobs(SeqReader):
            def read(me, op, target, payload):
                if op == "run.jobs":
                    raise daily_cut.ReadFailed(op, {"status": "error"})
                return super().read(op, target, payload)
        self.assertEqual(cut_run.read_gates(NoJobs([[run]]), "v1.3.5")["ubuntu"], cut_run.PENDING)

    def test_a_second_start_never_uses_the_days_alert_and_a_never_started_slot_alerts(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        # (a) the held alert has its own kind and key; a failure the same day is still sent
        first = cut_run.take_lock(self.state)
        alerts = []
        kw = dict(reader=Reader([wf("Tests")]), now=NOW, out=self.lines.append, sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert,
                  alert=lambda why: alerts.append(why) or {"status": "sent"})
        self.assertEqual(cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), **kw), 0)
        first.close()
        self.assertEqual((alerts, [x[:2] for x in self.slot_sent]), ([], [("held", "2026-12-02-00")]))
        rc = cut_run.main(["--state", self.state], run=run_of(3, "Traceback"), **kw)
        self.assertEqual((rc, len(alerts)), (1, 1))                           # the real failure of the same day is sent
        # the real notifier: held, then a failure, both messages go out (two keys)
        sent = []

        def sub(argv, **k):
            sent.append(argv)
            return mock.Mock(returncode=0)
        os.remove(os.path.join(self.state, "held.2026-12-02-00"))
        with mock.patch.object(daily_cut, "alert_jarvis", self.real_alert), mock.patch.object(daily_cut, "STATE", self.state), \
                mock.patch.object(daily_cut.os.path, "exists", return_value=True), mock.patch.object(daily_cut.subprocess, "run", side_effect=sub):
            daily_cut.alert_jarvis("held", ticket="cut-slot-held", key="cut-slot-held:2026-12-02-00")
            daily_cut.alert_jarvis("failed")
        self.assertEqual(len(sent), 2)
        # (b) a slot that never started alerts once; a started or held slot does not
        out = []
        later = NOW.replace(minute=10)
        empty = tempfile.mkdtemp(dir=self.state)
        self.assertEqual(cut_run.main(["--check-slot", "--state", empty], now=later, out=out.append, slot_alert=self.slot_alert), 2)
        self.assertEqual(cut_run.main(["--check-slot", "--state", empty], now=later, out=out.append, slot_alert=self.slot_alert), 2)
        self.assertEqual([x[:2] for x in self.slot_sent[-1:]], [("missed", "2026-12-02-00")])
        self.assertEqual(len([x for x in self.slot_sent if x[0] == "missed"]), 1)
        self.assertIn("NEVER STARTED", out[0])
        n = len(self.slot_sent)
        cut_run.main(["--check-slot", "--state", self.state], now=later, out=out.append, slot_alert=self.slot_alert)      # this state has started.<slot>
        self.assertEqual(len(self.slot_sent), n)
        nxt = NOW.replace(hour=12, minute=10)                                  # the next slot is a new slot
        cut_run.main(["--check-slot", "--state", empty], now=nxt, out=out.append, slot_alert=self.slot_alert)
        self.assertEqual(self.slot_sent[-1][:2], ("missed", "2026-12-02-12"))
        o = []
        cut_run.main(["--print-check-cron", "--repo", "/r", "--state", "/s", "--logs", "/l"], out=o.append)
        self.assertEqual(o, ["10 8,20 * * * python3 /r/tools/cut_run.py --check-slot >> /l/cut.out 2>&1"])
        with open(DOC) as f:
            self.assertIn(o[0].replace("/r", "<REPO>").replace("/l", "<LOGS>"), f.read())

    def test_a_skipped_ubuntu_job_is_not_a_failure(self):
        # a dispatch run skips the PR-only jobs: they are left out, the green shards decide
        g = cut_run.read_gates(JobsReader([job("ubuntu-24.04 shard 1"), job("ubuntu-24.04 · named tests", conclusion="skipped"), job("ubuntu-24.04 · compile", conclusion="skipped"),
                                           job("macos-14", conclusion="skipped")]), "v1.3.5")
        self.assertEqual(g, {"ubuntu": "pass", "macos": "not run"})
        g = cut_run.read_gates(JobsReader([job("ubuntu-24.04 shard 1"), job("ubuntu-24.04 shard 2", conclusion="neutral")], status="completed"), "v1.3.5")
        self.assertEqual(g["ubuntu"], "pass")
        for bad in ("failure", "cancelled", "timed_out", "action_required"):
            g = cut_run.read_gates(JobsReader([job("ubuntu-24.04 shard 1"), job("ubuntu-24.04 shard 2", conclusion=bad)]), "v1.3.5")
            self.assertEqual(g["ubuntu"], "fail", bad)

    def test_all_ubuntu_jobs_skipped_is_not_final_not_fail(self):
        r = JobsReader([job("ubuntu-24.04 named", conclusion="skipped"), job("macos-14")], status="completed")
        self.assertEqual(cut_run.read_gates(r, "v1.3.5")["ubuntu"], cut_run.PENDING)
        self.touch("cut.apply")
        rc, _, alerts = self.go(reader=JobsReader([job("ubuntu-24.04 named", conclusion="skipped")]), extra=("--poll", "100", "--wait", "200"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        self.assertIn("NOT DONE", alerts[0])

    def test_a_failed_jobs_read_is_not_final_never_the_run_level_pass(self):
        for status in ("in_progress", "completed"):                           # a completed green run too: its jobs were not read
            g = cut_run.read_gates(JobsReader(fail=True, status=status), "v1.3.5")
            self.assertEqual(g["ubuntu"], cut_run.PENDING, status)
        self.touch("cut.apply")
        rc, _, alerts = self.go(reader=JobsReader(fail=True, status="completed"), extra=("--poll", "100", "--wait", "200"))
        self.assertEqual((rc, os.path.exists(os.path.join(self.state, "cut.json"))), (2, False))
        self.assertGreater(len(self.clock.sleeps), 0)                         # it kept reading until the wait ended

    def test_an_empty_or_partial_jobs_list_is_not_final(self):
        self.assertEqual(cut_run.read_gates(JobsReader([]), "v1.3.5")["ubuntu"], cut_run.PENDING)
        self.assertEqual(cut_run.read_gates(JobsReader(None), "v1.3.5")["ubuntu"], cut_run.PENDING)
        part = JobsReader([job("ubuntu-24.04 shard 1")], total=4)             # fewer jobs than the run reports
        self.assertEqual(cut_run.read_gates(part, "v1.3.5")["ubuntu"], cut_run.PENDING)
        full = JobsReader([job("ubuntu-24.04 shard 1")], total=1)
        self.assertEqual(cut_run.read_gates(full, "v1.3.5")["ubuntu"], "pass")
        self.assertEqual(cut_run.read_gates(JobsReader([job("ubuntu-1"), job("ubuntu-2", "in_progress", None)]), "v1.3.5")["ubuntu"], cut_run.PENDING)

    def test_a_macos_only_failure_never_fails_the_ubuntu_gate(self):
        for status in ("in_progress", "completed"):
            g = cut_run.read_gates(JobsReader([job("ubuntu-24.04 shard 1"), job("macos-14", conclusion="failure")], status=status), "v1.3.5")
            self.assertEqual(g, {"ubuntu": "pass", "macos": "fail"}, status)

    def test_a_failed_slot_alert_writes_no_marker_and_is_retried(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        marker = os.path.join(self.state, "held.2026-12-02-00")
        for answer in ({"status": "failed"}, {"status": "invalid"}, RuntimeError("down")):
            def bad(why, slot, kind, a=answer):
                if isinstance(a, Exception):
                    raise a
                return a
            res = cut_run.alert_once_per_slot(self.state, "2026-12-02-00", "held", "w", bad)
            self.assertIn("will retry", res)
            self.assertFalse(os.path.exists(marker), str(answer))
        # the next run tries again and the marker follows only the good answer
        self.assertEqual(cut_run.alert_once_per_slot(self.state, "2026-12-02-00", "held", "w", self.slot_alert), "sent")
        self.assertTrue(os.path.exists(marker))
        # the check and the run line say it too
        first = cut_run.take_lock(self.state)
        self.addCleanup(first.close)
        os.remove(marker)
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader(), now=NOW, out=self.lines.append, slot_alert=lambda w, s, k: {"status": "failed"})
        self.assertIn("(will retry)", self.lines[-1])
        self.assertFalse(os.path.exists(marker))
        empty = tempfile.mkdtemp(dir=self.state)
        cut_run.main(["--check-slot", "--state", empty], now=NOW.replace(minute=10), out=self.lines.append, slot_alert=lambda w, s, k: {"status": "failed"})
        self.assertFalse(os.path.exists(os.path.join(empty, "missed.2026-12-02-00")))
        # a failed NOT DONE alert prints the same
        self.go(rc=3, text="Traceback", alert=lambda why: {"status": "failed"})
        self.assertTrue(any("alert=failed (status failed) (will retry)" in x for x in self.lines[-3:]))

    def test_a_sent_slot_alert_writes_the_marker_once(self):
        for status in ("sent", "duplicate"):
            d = tempfile.mkdtemp(dir=self.state)
            seen = []
            fn = lambda w, s, k, st=status: seen.append(k) or {"status": st}
            self.assertEqual(cut_run.alert_once_per_slot(d, "2026-12-02-12", "missed", "w", fn), status)
            self.assertTrue(os.path.exists(os.path.join(d, "missed.2026-12-02-12")))
            self.assertEqual(cut_run.alert_once_per_slot(d, "2026-12-02-12", "missed", "w", fn), "already sent for slot 2026-12-02-12")
            self.assertEqual(seen, ["missed"])

    def test_a_tests_run_going_on_a_release_branch_with_a_queued_macos_job_is_not_done(self):
        self.touch("cut.apply")
        # run.list shows the workflow run only: while its macOS job is queued the run is in_progress and the Ubuntu job cannot be seen
        r = SeqReader([[wf("Tests", status="in_progress", conclusion=None)]])
        rc, _, alerts = self.go(reader=r, extra=("--poll", "100", "--wait", "300"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        self.assertEqual(len(alerts), 1)
        self.assertIn("NOT DONE", alerts[0])
        self.assertIn("run.jobs", alerts[0])

    def test_a_failed_missed_slot_alert_is_sent_again_by_the_next_check(self):
        d = tempfile.mkdtemp(dir=self.state)
        seen = []

        def bad(why, slot, kind):
            seen.append(slot)
            return {"status": "failed"}

        def good(why, slot, kind):
            seen.append(slot)
            return {"status": "sent"}
        cut_run.check_slot(d, NOW.replace(minute=10), bad, self.lines.append)             # 00:10, slot 00: the send fails
        self.assertFalse(os.path.exists(os.path.join(d, "missed.2026-12-02-00")))
        later = NOW.replace(hour=12, minute=10)                                          # 12:10 reads slot 12 and the previous slot 00
        cut_run.check_slot(d, later, good, self.lines.append)
        self.assertIn("2026-12-02-00", seen[1:])
        self.assertTrue(os.path.exists(os.path.join(d, "missed.2026-12-02-00")))
        n = len(seen)
        cut_run.check_slot(d, later, good, self.lines.append)                            # already sent: not sent twice
        self.assertEqual(seen.count("2026-12-02-00"), 2)
        self.assertEqual(len(seen), n)
        e = tempfile.mkdtemp(dir=self.state)                                             # a previous slot that started is never alerted
        open(os.path.join(e, "started.2026-12-02-00"), "w").close()
        open(os.path.join(e, "done.2026-12-02-00"), "w").close()                          # started and finished
        got = []
        cut_run.check_slot(e, later, lambda w, s, k: got.append(s) or {"status": "sent"}, self.lines.append)
        self.assertEqual(got, ["2026-12-02-12"])

    def test_a_run_in_progress_with_one_shard_listed_is_not_final(self):
        one = JobsReader([job("ubuntu-24.04 (1/10)")])
        self.assertEqual(cut_run.read_gates(one, "v1.3.5")["ubuntu"], cut_run.PENDING)
        nine = JobsReader([job("ubuntu-24.04 (%d/10)" % i) for i in range(1, 10)])
        self.assertEqual(cut_run.read_gates(nine, "v1.3.5")["ubuntu"], cut_run.PENDING)
        ten = JobsReader([job("ubuntu-24.04 (%d/10)" % i) for i in range(1, 11)])
        self.assertEqual(cut_run.read_gates(ten, "v1.3.5")["ubuntu"], "pass")
        done = JobsReader([job("ubuntu-24.04 (1/10)")], status="completed")                # a completed run lists what ran
        self.assertEqual(cut_run.read_gates(done, "v1.3.5")["ubuntu"], "pass")
        bad = JobsReader([job("ubuntu-24.04 (1/10)", conclusion="failure")])
        self.assertEqual(cut_run.read_gates(bad, "v1.3.5")["ubuntu"], "fail")

    def test_every_shard_group_of_a_running_run_must_be_complete(self):
        def names(group, ids, n):
            return [job("ubuntu-24.04 %s (%d/%d)" % (group, i, n)) for i in ids]
        full = names("3.x", range(1, 11), 10) + names("3.9", range(1, 4), 3)
        self.assertEqual(cut_run.read_gates(JobsReader(full), "v1.3.5")["ubuntu"], "pass")
        no_3x = names("3.x", range(4, 11), 10) + names("3.9", range(1, 4), 3)           # 3.x shards 1-3 missing
        self.assertEqual(cut_run.read_gates(JobsReader(no_3x), "v1.3.5")["ubuntu"], cut_run.PENDING)
        no_39 = names("3.x", range(1, 11), 10) + names("3.9", [1], 3)                    # 3.9 shards 2-3 missing
        self.assertEqual(cut_run.read_gates(JobsReader(no_39), "v1.3.5")["ubuntu"], cut_run.PENDING)

    def test_a_missed_slot_alert_is_retried_on_every_check_until_it_is_sent(self):
        d = tempfile.mkdtemp(dir=self.state)
        seen = []
        mode = {"ok": False}

        def send(why, slot, kind):
            seen.append(slot)
            return {"status": "sent" if mode["ok"] else "failed"}
        t0 = NOW.replace(minute=10)
        cut_run.check_slot(d, t0, send, self.lines.append)                               # slot 00 fails
        cut_run.check_slot(d, t0.replace(hour=12), send, self.lines.append)              # 00 and 12 fail
        cut_run.check_slot(d, t0.replace(day=3), send, self.lines.append)                # 00, 12 and the new 00 fail
        mode["ok"] = True
        seen.clear()
        cut_run.check_slot(d, t0.replace(day=3, hour=12), send, self.lines.append)
        for slot in ("2026-12-02-00", "2026-12-02-12", "2026-12-03-00", "2026-12-03-12"):
            self.assertTrue(os.path.exists(os.path.join(d, "missed." + slot)), slot)
        self.assertEqual([f for f in os.listdir(d) if f.startswith("missed-failed")], [])
        n = len(seen)
        cut_run.check_slot(d, t0.replace(day=3, hour=12), send, self.lines.append)       # nothing is sent twice
        self.assertEqual(len(seen), n)


    def failing_start(self, now=NOW, sent=None, state=None):
        """a start whose cut fails (rc 3) and whose cut alert send fails"""
        return cut_run.main(["--state", state or self.state], run=run_of(3, "Traceback"), reader=Reader(), now=now, out=self.lines.append,
                            alert=lambda why: {"status": "failed"}, slot_alert=lambda w, s, k: (sent.append((k, s, w)) if sent is not None else None) or {"status": "sent"})

    def test_a_failed_cut_alert_is_sent_again_by_the_next_run_once(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        self.failing_start()
        self.assertEqual(len([n for n in os.listdir(self.state) if n.startswith("cutpending.")]), 1)      # the failed alert stays pending
        sent = []
        nxt = NOW.replace(hour=12)
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader([wf("Tests")]), now=nxt, out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s, w)) or {"status": "sent"})
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0].startswith("cutfail-"))
        self.assertEqual(sent[0][1], "2026-12-02-00")
        self.assertIn("did not make a cut", sent[0][2])
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith("cutpending.")], [])
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader([wf("Tests")]), now=nxt.replace(day=3), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s, w)) or {"status": "sent"})
        self.assertEqual(len(sent), 1)                                                                   # once only

    def test_a_failed_cut_alert_is_sent_again_by_the_next_check_and_a_down_sender_keeps_it_pending(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        self.failing_start()
        out = []
        cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=10), out=out.append, slot_alert=lambda w, s, k: {"status": "failed"})
        self.assertEqual(len([n for n in os.listdir(self.state) if n.startswith("cutpending.")]), 1)    # sender still down: pending stays
        sent = []
        cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(hour=12, minute=10), out=out.append, slot_alert=lambda w, s, k: sent.append(k) or {"status": "sent"})
        self.assertEqual(len([k for k in sent if k.startswith("cutfail-")]), 1)
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith("cutpending.")], [])

    def test_a_killed_run_is_alerted_once_by_the_check(self):
        def killed(argv):
            raise RuntimeError("killed")
        with self.assertRaises(RuntimeError):
            cut_run.main(["--state", self.state], run=killed, reader=Reader(), now=NOW, out=self.lines.append, slot_alert=self.slot_alert)
        self.touch("started.2026-12-02-00", str(self.dead_pid()))                                        # the pid of the killed run is gone
        self.assertTrue(os.path.exists(os.path.join(self.state, "started.2026-12-02-00")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "done.2026-12-02-00")))
        sent = []
        for minute in (10, 20):
            cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=minute), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        self.assertEqual(sent, [("killed", "2026-12-02-00")])                                            # one alert, the second check sends none

    def test_a_run_that_holds_the_lock_is_not_a_killed_run_and_a_finished_run_with_an_out_folder_is_not_alerted(self):
        self.touch("started.2026-12-02-00", str(os.getpid()))                                            # a live run: its pid is alive
        sent = []
        cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=10), out=self.lines.append, slot_alert=lambda w, s, k: sent.append(k) or {"status": "sent"})
        self.assertEqual(sent, [])                                                                       # still running
        other = tempfile.mkdtemp(dir=self.state)
        self.touch("cut.apply")
        out_file = os.path.join(other, "sub", "cut.json")
        cut_run.main(["--state", self.state, "--out", out_file], run=run_of(0, CUT_TXT), reader=Reader([wf("Tests")]), now=NOW.replace(hour=12), out=self.lines.append, slot_alert=self.slot_alert, sleep=self.clock.sleep, clock=self.clock.now)
        self.assertTrue(os.path.isfile(out_file))
        os.remove(os.path.join(self.state, "started.2026-12-02-00"))
        cut_run.main(["--check-slot", "--state", self.state, "--out", out_file], now=NOW.replace(hour=12, minute=10), out=self.lines.append, slot_alert=lambda w, s, k: sent.append(k) or {"status": "sent"})
        self.assertEqual(sent, [])

    def test_a_gate_of_another_commit_is_not_a_pass_and_a_missing_head_sha_is_not_checked(self):
        self.touch("cut.apply")
        other = [wf("Tests", sha="f" * 40)]
        rc, alerts, _ = self.apply_run(other)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        nosha = wf("Tests")
        del nosha["head_sha"]
        rc, alerts, _ = self.apply_run([nosha])
        self.assertEqual(rc, 2)
        self.assertEqual(cut_run.read_gates(Reader([wf("Tests")]), "v1.3.5", sha="deadbeef")["ubuntu"], "pass")
        self.assertEqual(cut_run.read_gates(Reader([wf("Tests", sha="f" * 40)]), "v1.3.5", sha="deadbeef")["ubuntu"], cut_run.PENDING)
        self.assertIsNone(cut_run.read_gates(Reader([wf("Tests")]), "v1.3.5", sha=None)["ubuntu"])       # the cut text names no commit
        self.assertEqual(cut_run.sha_of(CUT_TXT), "deadbeef")
        old, new = wf("Tests", sha="f" * 40, at="2026-12-02T00:20:00Z"), wf("Tests", at="2026-12-02T00:10:00Z")
        self.assertEqual(cut_run.read_gates(Reader([old, new]), "v1.3.5", sha="deadbeef")["ubuntu"], "pass")   # the run of the cut commit counts, a newer run of another commit does not

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def test_a_killed_run_is_alerted_even_while_a_later_run_holds_the_lock(self):
        def killed(argv):
            raise RuntimeError("killed")
        with self.assertRaises(RuntimeError):
            cut_run.main(["--state", self.state], run=killed, reader=Reader(), now=NOW, out=self.lines.append, slot_alert=self.slot_alert)
        self.touch("started.2026-12-02-00", str(self.dead_pid()))                                        # the run of slot 00 is dead
        self.touch("started.2026-12-02-12", str(os.getpid()))                                            # the run of slot 12 is alive and holds the lock
        lock = cut_run.take_lock(self.state)
        self.addCleanup(lock.close)
        sent = []
        for minute in (10, 20):
            cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(hour=12, minute=minute), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        self.assertEqual(sent, [("killed", "2026-12-02-00")])                                            # once, for the dead run only

    def test_a_failed_held_alert_is_sent_again_once_by_the_next_start_or_check(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        lock = cut_run.take_lock(self.state)
        self.addCleanup(lock.close)
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader(), now=NOW, out=self.lines.append, slot_alert=lambda w, s, k: {"status": "failed"})
        self.assertFalse(os.path.exists(os.path.join(self.state, "held.2026-12-02-00")))
        self.assertEqual(len([n for n in os.listdir(self.state) if n.startswith("cutpending.")]), 1)    # the failed held alert stays pending
        sent = []
        for hour in (12, 13):
            cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(hour=hour, minute=10), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        self.assertEqual([x for x in sent if x[0] == "held"], [("held", "2026-12-02-00")])
        self.assertTrue(os.path.exists(os.path.join(self.state, "held.2026-12-02-00")))
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith("cutpending.")], [])

    def test_a_check_during_the_send_of_an_alert_does_not_send_it_twice_and_nothing_dies(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        checked = []
        mine = []

        def alert(why):
            mine.append(why)
            cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=10), out=checked.append,
                         slot_alert=lambda w, s, k: checked.append(("SENT BY CHECK", k)) or {"status": "sent"})
            return {"status": "sent"}
        rc = cut_run.main(["--state", self.state], run=run_of(3, "Traceback"), reader=Reader(), now=NOW, out=self.lines.append, alert=alert, slot_alert=self.slot_alert)
        self.assertEqual(rc, 1)
        self.assertEqual(len(mine), 1)
        self.assertFalse([x for x in checked if isinstance(x, tuple)])                                  # the check sent nothing: the start had claimed the send
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith("cutpending.") or n.endswith(".claim")], [])
        self.assertEqual(len([n for n in os.listdir(self.state) if n.startswith("cutfail-")]), 1)
        self.assertTrue(cut_run.claim_send(os.path.join(self.state, "x.claim")))
        self.assertFalse(cut_run.claim_send(os.path.join(self.state, "x.claim")))                       # one sender wins

    def test_an_old_done_marker_does_not_hide_a_killed_rerun(self):
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader([wf("Tests")]), now=NOW, out=self.lines.append, slot_alert=self.slot_alert)
        self.assertTrue(os.path.exists(os.path.join(self.state, "done.2026-12-02-00")))                  # the first run of the slot finished
        def killed(argv):
            raise RuntimeError("killed")
        with self.assertRaises(RuntimeError):
            cut_run.main(["--state", self.state], run=killed, reader=Reader(), now=NOW.replace(minute=30), out=self.lines.append, slot_alert=self.slot_alert)
        self.touch("started.2026-12-02-00", str(self.dead_pid()))
        sent = []
        cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=40), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        self.assertEqual(sent, [("killed", "2026-12-02-00")])

    def test_a_killed_rerun_of_a_slot_with_a_cut_file_is_alerted_once_and_a_finished_rerun_is_not(self):
        self.touch("cut.apply")
        kw = dict(reader=Reader([wf("Tests")]), out=self.lines.append, slot_alert=self.slot_alert, sleep=self.clock.sleep, clock=self.clock.now)
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), now=NOW, **kw)
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut.json")))                            # run 1 finished: cut file in the slot, done marker
        cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), now=NOW.replace(minute=20), **kw)    # run 2 of the same slot finishes: nothing to alert
        sent = []
        chk = lambda m: cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=m), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        chk(25)
        self.assertEqual(sent, [])

        def killed(argv):
            raise RuntimeError("killed")
        with self.assertRaises(RuntimeError):
            cut_run.main(["--state", self.state], run=killed, now=NOW.replace(minute=30), **kw)          # run 3 of the same slot is killed
        self.touch("started.2026-12-02-00", str(self.dead_pid()))
        chk(40)
        chk(50)
        self.assertEqual(sent, [("killed", "2026-12-02-00")])                                            # once, not twice

    def apply_run(self, runs, reader=None):
        alerts = []
        rc = cut_run.main(["--state", self.state, "--poll", "300", "--wait", "900"], run=run_of(0, CUT_TXT), reader=reader or Reader(runs), now=NOW, out=self.lines.append,
                          alert=lambda why: alerts.append(why) or {"status": "sent"}, sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        return rc, alerts, self.lines

    def test_a_proved_ubuntu_pass_is_kept_when_a_later_read_fails_and_macos_is_still_waiting(self):
        self.touch("cut.apply")

        class Flaky:
            def __init__(self):
                self.n = 0

            def read(self, op, target, payload):
                self.n += 1
                if self.n == 1:
                    return {"runs": [wf("Tests"), wf("macOS Tests", status="in_progress", conclusion=None)]}
                raise daily_cut.ReadFailed(op, {"status": "error"})
        r = Flaky()
        alerts = []
        rc = cut_run.main(["--state", self.state, "--poll", "300", "--wait", "900", "--macos-workflow", "macOS Tests"], run=run_of(0, CUT_TXT), reader=r, now=NOW, out=self.lines.append,
                          alert=lambda why: alerts.append(why) or {"status": "sent"}, sleep=self.clock.sleep, clock=self.clock.now, slot_alert=self.slot_alert)
        self.assertEqual((rc, alerts), (0, []))
        self.assertGreater(r.n, 1)                                                                       # macOS kept waiting after the failed read
        with open(os.path.join(self.state, "cut.json")) as f:
            cut = json.load(f)
        self.assertEqual((cut["ubuntu"], cut["macos"]), ("pass", "not run"))

    def test_the_install_doc_says_what_resends_a_failed_alert_and_what_a_start_without_a_result_does(self):
        with open(DOC) as f:
            doc = f.read()
        for need in ("cutpending.<slot>.held", "cutpending.<slot>.<cause>", "pid", "<kind>.<slot>.claim", "every later start (after it took the lock) and every `--check-slot` sends it again", "done.<slot>", "killed.<slot>", "head_sha"):
            self.assertIn(need, doc)
        with open(os.path.join(ROOT, "tools", "cut_run.py")) as f:
            code = f.read()
        self.assertIn('"cutpending.%s.%s"', code)


    def stat_of(self, pid):
        """(state letter, start time in clock ticks) of a process, read from /proc"""
        with open("/proc/%d/stat" % pid) as f:
            rest = f.read().rsplit(")", 1)[1].split()
        return rest[0], int(rest[19])

    def child(self, body):
        """run `body` in a child python process that is killed by a real SIGKILL inside it; the child shares the state folder; -> its return code"""
        head = ("import sys, os, signal, datetime\nsys.path.insert(0, %r)\nsys.path.insert(0, %r)\nimport cut_run, daily_cut\n"
                "NOW = datetime.datetime(2026, 12, 2, 0, 0, 7, tzinfo=cut_run.DUBAI)\nSTATE = %r\ndaily_cut.STATE = STATE\n"
                "def die(*a, **k):\n    os.kill(os.getpid(), signal.SIGKILL)\n" % (os.path.join(ROOT, "tools"), os.path.join(ROOT, "engine", "tower"), self.state))
        env = dict(os.environ, HOME=self.state)
        return subprocess.run([sys.executable, "-c", head + body], env=env, timeout=120, capture_output=True).returncode

    def age(self, name, seconds=700):
        path = os.path.join(self.state, name)
        old = os.stat(path).st_mtime - seconds
        os.utime(path, (old, old))

    def test_a_reused_or_zombie_pid_is_a_killed_run(self):
        slot = "2026-12-02-00"
        mk = lambda: tempfile.mkdtemp(dir=self.state)
        chk = lambda st, sent, minute=10: cut_run.main(["--check-slot", "--state", st], now=NOW.replace(minute=minute), out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        # the run itself, still alive: its own started file holds its pid and start time and the check sends nothing
        live, seen = [], []

        def run(argv):
            with open(os.path.join(st1, "started." + slot)) as f:
                seen.append(f.read())
            chk(st1, live)
            return 0, CUT_TXT + "\n"
        st1 = mk()
        cut_run.main(["--state", st1], run=run, reader=Reader([wf("Tests")]), now=NOW, out=self.lines.append, slot_alert=self.slot_alert)
        self.assertEqual(seen[0].split()[0], str(os.getpid()))
        self.assertEqual(len(seen[0].split()), 2)
        self.assertEqual(live, [])
        # the id is now another process: a live id with another start time is a killed run, alerted once
        st2, sent = mk(), []
        with open(os.path.join(st2, "started." + slot), "w") as f:
            f.write("%d %d" % (os.getpid(), self.stat_of(os.getpid())[1] + 1))
        chk(st2, sent)
        chk(st2, sent, 20)
        self.assertEqual(sent, [("killed", slot)])
        # the id belongs to an unreaped dead process (a zombie): a killed run too
        z = subprocess.Popen([sys.executable, "-c", "pass"])
        self.addCleanup(z.wait)
        for _ in range(100):
            try:
                if self.stat_of(z.pid)[0] == "Z":
                    break
            except OSError:
                pass
            time.sleep(0.05)
        self.assertEqual(self.stat_of(z.pid)[0], "Z")
        st3, sent = mk(), []
        with open(os.path.join(st3, "started." + slot), "w") as f:
            f.write("%d %d" % (z.pid, self.stat_of(z.pid)[1]))
        chk(st3, sent)
        chk(st3, sent, 20)
        self.assertEqual(sent, [("killed", slot)])
        # a file written before this row holds the id only: read as before (a live id is a live run)
        st4, sent = mk(), []
        with open(os.path.join(st4, "started." + slot), "w") as f:
            f.write(str(os.getpid()))
        chk(st4, sent)
        self.assertEqual(sent, [])

    def stub_sender(self):
        """a stub send command under HOME=<state>/wo/pipeline/wo.py: every message it is given is one line of sent.log; -> the log path"""
        wo = os.path.join(self.state, "wo", "pipeline")
        os.makedirs(wo)
        log = os.path.join(self.state, "sent.log")
        with open(os.path.join(wo, "wo.py"), "w") as f:
            f.write("import sys\nopen(%r, 'a').write(sys.argv[-1][:60].replace(chr(10), ' ') + chr(10))\n" % log)
        return log

    def sent_lines(self, log):
        try:
            with open(log) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def test_a_kill_after_the_first_cut_failure_send_sends_once(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        log = self.stub_sender()
        text = "DAILY CUT (no cut) NOT CHECKED: one"
        # run 1: the default sender sends the message, then the run is killed before the marker is written
        body = ("real = cut_run.alert_result\n"
                "def after(call):\n    r = real(call)\n    os.kill(os.getpid(), signal.SIGKILL)\n"
                "cut_run.alert_result = after\n"
                "cut_run.main(['--state', STATE], run=lambda argv: (0, %r + '\\n'), reader=None, now=NOW)\n" % text)
        self.assertEqual(self.child(body), -9)
        self.assertEqual(len(self.sent_lines(log)), 1)
        self.assertEqual([n for n in os.listdir(self.state) if n.startswith("cutfail-") and not n.endswith(".claim")], [])
        self.age("cutfail-%s.2026-12-02-00.claim" % cut_run.cause_of("the daily cut did not make a cut: " + text))
        # the next start and the next check: no second message for that slot and cause
        with mock.patch.object(daily_cut, "alert_jarvis", self.real_alert), mock.patch.object(daily_cut, "STATE", self.state), mock.patch.dict(os.environ, {"HOME": self.state}):
            cut_run.main(["--state", self.state], run=run_of(0, text), reader=Reader(), now=NOW.replace(minute=30), out=self.lines.append)
            cut_run.main(["--check-slot", "--state", self.state], now=NOW.replace(minute=40), out=self.lines.append)
            self.assertEqual(len(self.sent_lines(log)), 1)
            # another slot with the same cause still gets its own message
            cut_run.main(["--state", self.state], run=run_of(0, text), reader=Reader(), now=NOW.replace(hour=12), out=self.lines.append)
        self.assertEqual(len(self.sent_lines(log)), 2)

    def test_a_never_started_alert_survives_a_kill_during_the_send(self):
        slot = "2026-12-02-00"
        self.assertEqual(self.child("cut_run.main(['--check-slot', '--state', STATE], now=NOW.replace(minute=10), slot_alert=die)\n"), -9)
        sent = []
        chk = lambda now: cut_run.main(["--check-slot", "--state", self.state], now=now, out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        chk(NOW.replace(minute=15))                                       # less than 600 s later: the first send may still be running
        self.assertEqual([x for x in sent if x[1] == slot], [])
        self.age("missed.%s.claim" % slot)
        chk(NOW.replace(hour=12, minute=10))                              # after 600 s, in a later slot: the lost slot is sent
        self.assertEqual([x for x in sent if x[1] == slot], [("missed", slot)])
        chk(NOW.replace(hour=12, minute=20))
        self.assertEqual([x for x in sent if x[1] == slot], [("missed", slot)])

    def test_a_held_alert_survives_a_kill_during_the_send(self):
        self.touch("cut.apply")                                           # row 2299: a dry run sends no alert, so the alert tests run as an apply run
        slot = "2026-12-02-00"
        lock = cut_run.take_lock(self.state)
        self.addCleanup(lock.close)
        self.assertEqual(self.child("cut_run.main(['--state', STATE], run=lambda argv: (0, ''), reader=None, now=NOW, slot_alert=die)\n"), -9)
        sent = []
        go = lambda now: cut_run.main(["--state", self.state], run=run_of(0, CUT_TXT), reader=Reader(), now=now, out=self.lines.append, slot_alert=lambda w, s, k: sent.append((k, s)) or {"status": "sent"})
        go(NOW.replace(minute=5))                                         # less than 600 s later: the first send may still be running
        self.assertEqual([x for x in sent if x[0] == "held"], [])
        self.age("held.%s.claim" % slot)
        go(NOW.replace(hour=12))                                          # after 600 s, from a later start that finds the lock held
        self.assertEqual([x for x in sent if x[0] == "held" and x[1] == slot], [("held", slot)])
        go(NOW.replace(hour=12, minute=20))
        self.assertEqual([x for x in sent if x[0] == "held" and x[1] == slot], [("held", slot)])


class DryCutPrints(unittest.TestCase):
    """Row 2295 DoD-5: what the dry daily cut PRINTS (stub readers, no GitHub read)."""
    LAST = ("%x" % 0xa1).ljust(40, "0")
    SINCE = "2026-12-05T20:00:00Z"

    def dry_output(self, messages):
        shas = [("%x" % (0xb0 + i)).ljust(40, "0") for i in range(len(messages))]
        rows = [{"sha": s, "message": m} for s, m in zip(shas, messages)] + [{"sha": self.LAST}]
        runs = [{"id": i, "name": n, "conclusion": "success", "status": "completed", "head_sha": s, "created_at": "2026-12-06T08:%02d:00Z" % (59 - i), "event": "push", "head_branch": "main"}
                for i, (s, n) in enumerate((s, n) for s in shas for n in ("Tests", "Scan"))]
        table = {("release.list", ""): {"complete": True, "count": 1, "releases": [{"tag_name": "v1.5.4", "draft": False}]},
                 ("commit.get", "v1.5.4"): {"ref": "v1.5.4", "sha": self.LAST, "date": self.SINCE, "committer_date": self.SINCE},
                 ("commit.list", ""): {"commits": rows, "count": len(rows), "rows_shown": len(rows), "complete": True, "truncated": False, "ref": "main"},
                 ("run.list", ""): {"runs": runs, "status": "done", "total": len(runs)},
                 ("pr.list", ""): {"complete": False, "count": 1000, "pages": 10, "rows_shown": 300, "prs": []}}   # the live shape: pr.list does not reach back
        calls = []

        def read(op, target, payload):
            calls.append(op)
            hit = table.get((op, "") if op in ("commit.list", "release.list", "run.list", "pr.list") else (op, target))
            if hit is None and op == "pr.diff":
                return {"pr": int(target), "truncated": False, "file_list": [{"filename": "src/clark/f%s.py" % target}]}
            if hit is None:
                raise daily_cut.ReadFailed(op, {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: %s" % target, "kind": "bad_payload"}})
            return hit
        reader = type("R", (), {"read": staticmethod(read)})()
        with tempfile.TemporaryDirectory() as st:
            with open(os.path.join(st, "train.json"), "w") as fh:
                json.dump({"line": "1.5", "next_patch": 0}, fh)
            old = daily_cut.STATE, daily_cut.DUME
            daily_cut.STATE, daily_cut.DUME = st, False
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    daily_cut.cli(["--no-send", "--cutoff", "2026-12-07T04:00:00Z"], reader)
            finally:
                daily_cut.STATE, daily_cut.DUME = old
        return buf.getvalue(), calls

    def test_dry_run_prints_a_cut_or_a_stated_no_cut(self):
        out, calls = self.dry_output(["Row 31: t (#31)", "Row 30: t (#30)"])      # commits that name PRs: a cut, naming them
        line = [x for x in out.splitlines() if x.startswith("DAILY CUT")]
        self.assertEqual(len(line), 1, out)
        self.assertTrue(line[0].startswith("DAILY CUT (cut possible)"), line[0])
        self.assertIn("2 merged PRs since v1.5.4; 2 user-visible: #30, #31", line[0])
        self.assertIn("would cut v1.5.5", line[0])
        self.assertIn("dry run: nothing created.", line[0])
        for bad in ("pr.list", "NOT CHECKED", "does not reach back"):
            self.assertNotIn(bad, out)
        self.assertNotIn("pr.list", calls)
        out, calls = self.dry_output([])                                           # nothing new on main: a stated no-cut
        line = [x for x in out.splitlines() if x.startswith("DAILY CUT")]
        self.assertEqual(len(line), 1, out)
        self.assertTrue(line[0].startswith("DAILY CUT (no cut)"), line[0])
        self.assertIn("0 merged PRs since v1.5.4; 0 user-visible: no commit on main after", line[0])
        self.assertIn("no cut now.", line[0])
        for bad in ("pr.list", "NOT CHECKED", "does not reach back"):
            self.assertNotIn(bad, out)
        self.assertNotIn("pr.list", calls)


if __name__ == "__main__":
    unittest.main()
