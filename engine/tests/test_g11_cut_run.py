"""Row 1890 piece A (goal G11): the cut runner tools/cut_run.py and its install doc. Nothing here runs the real cut, calls GitHub or sends a message: the cut command, the Dum-E reader and the message sender are fakes."""
import datetime
import json
import os
import re
import sys
import tempfile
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


class Reader:
    """a Dum-E reader that answers run.list from a list of runs, or fails"""
    def __init__(self, runs=None, fail=False):
        self.runs, self.fail, self.calls = runs, fail, []

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        if self.fail:
            raise daily_cut.ReadFailed(op, {"status": "error"})
        return {"runs": self.runs or []}


def wf(name, conclusion="success", status="completed", at="2026-12-02T00:10:00Z"):
    return {"name": name, "conclusion": conclusion, "status": status, "created_at": at}


class Schedule(unittest.TestCase):
    def test_install_doc_lines_name_0800_and_2000_utc_and_no_deadline_words(self):
        with open(DOC) as f:
            doc = f.read()
        lines = [x.strip() for x in doc.splitlines() if "cut_run.py" in x and x.strip().startswith("0 ")]
        self.assertEqual(len(lines), 1, "exactly one cron line")
        self.assertEqual(lines[0].split()[:5], ["0", "8,20", "*", "*", "*"])       # 08:00 and 20:00 UTC = 12:00 and 00:00 Dubai
        self.assertIn("flock -n", lines[0])
        self.assertIn("--min 1", lines[0])
        for need in ("00:00 and 12:00 Dubai", "20:00 and 08:00 UTC", "NOT CHECKED", "Step 1: check the tower timezone", "Exactly 1 cut line", "takes as long as it takes"):
            self.assertIn(need, doc)
        self.assertLess(doc.index("Step 1"), doc.index("Step 2"))
        with open(os.path.join(ROOT, "tools", "cut_run.py")) as f:
            code = f.read()
        for text in (doc, code):
            for w in FORBIDDEN:
                self.assertNotIn(w, text.lower())


class Runner(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.state = self.d.name
        self.addCleanup(self.d.cleanup)
        self.lines = []

    def go(self, text=CUT_TXT, rc=0, reader=None, alert=None, extra=()):
        run = run_of(rc, text)
        alerts = []
        rc_out = cut_run.main(["--state", self.state, *extra], run=run, reader=reader or Reader([wf("Ubuntu gate"), wf("macOS smoke")]),
                              alert=alert or (lambda why: alerts.append(why) or {"status": "sent"}), now=NOW, out=self.lines.append)
        return rc_out, run, alerts

    def touch(self, name, text="x"):
        with open(os.path.join(self.state, name), "w") as f:
            f.write(text)

    def test_apply_flag_only_with_the_apply_file(self):
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--min", "1"])
        self.assertNotIn("--apply", run.calls[0])
        self.touch("cut.apply")
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--apply", "--min", "1"])
        self.touch("cut.version", "1.5.0\n")
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--apply", "--min", "1", "--version", "1.5.0"])
        os.remove(os.path.join(self.state, "cut.apply"))
        _, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--min", "1", "--version", "1.5.0"])
        self.assertTrue(self.lines[0].startswith("CUT RUN dry:"))
        self.assertTrue(os.path.isfile(cut_run.DAILY_CUT))

    def test_cut_text_becomes_the_cut_file_and_not_checked_text_gives_no_cut(self):
        rc, _, alerts = self.go(reader=Reader([wf("Ubuntu gate"), wf("macOS smoke", "failure"), wf("Tests", "failure")]))
        path = os.path.join(self.state, "cut.json")
        with open(path) as f:
            cut = json.load(f)
        self.assertEqual(cut, {"tag": "v1.3.5", "ubuntu": "pass", "macos": "fail", "published": False, "actor": "cut-run", "when": "2026-12-02T00:00:07+04:00"})
        self.assertEqual((rc, alerts), (0, []))
        import release_tick
        self.assertEqual(release_tick.read_cut(path), (cut, None))      # the cut tick reads the file as written
        self.assertEqual(self.lines[-1], CUT_TXT)                        # the cut text is the last line printed
        # a gate that is not read: ubuntu None, macos "not run"
        self.go(reader=Reader(fail=True))
        with open(path) as f:
            got = json.load(f)
        self.assertEqual((got["ubuntu"], got["macos"]), (None, "not run"))
        # the gate runs are read from the branch the cut creates
        r = Reader([])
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
        self.assertEqual((rc, alerts, os.path.exists(path)), (0, [], False))

    def test_a_failed_cut_alerts_once(self):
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
        with mock.patch.object(daily_cut, "STATE", self.state), mock.patch.object(daily_cut.os.path, "exists", return_value=True), \
                mock.patch.object(daily_cut.subprocess, "run", side_effect=sub):
            for text in ("DAILY CUT (no cut) NOT CHECKED: one", "DAILY CUT (no cut) NO GREEN COMMIT: two"):
                run = run_of(0, text)
                with mock.patch.object(cut_run.os.path, "exists", side_effect=lambda p: False if p.endswith(("cut.apply",)) else True):
                    self.assertEqual(cut_run.main(["--state", self.state], run=run, reader=Reader(), now=NOW, out=self.lines.append), 1)
        self.assertEqual(len(sent), 1)
        self.assertIn("alert=", self.lines[-2])
        # an alert that cannot be sent is said in the run line, never raised
        def boom(why):
            raise RuntimeError("down")
        rc, _, _ = self.go(text="DAILY CUT (no cut) NOT CHECKED", alert=boom)
        self.assertEqual(rc, 1)
        self.assertIn("alert=failed (RuntimeError)", self.lines[-2])


if __name__ == "__main__":
    unittest.main()
