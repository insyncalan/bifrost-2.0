"""Row 2278: the tower Stop hook (hooks/stop_report.py) window, sender routes and never-block behaviour.
The hook is a tower file; the test runs the pinned live copy tower-patch/fixtures/stop_report.live-a9ccdc52.py (env STOP_REPORT_PATH may point at
another file). A missing hook file is an error, never a skip. The hook runs as a subprocess in a tmp dir that is not a git repo,
with HOME, STOP_REPORT_HOME, STOP_REPORT_NOW, STOP_REPORT_WHO set and no gh on PATH; senders are stubs that record argv.
The tower settings entry (AP5: timeout 15 on the tower Stop hook) is a tower file and is NOT CHECKED here."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(os.environ.get("STOP_REPORT_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tower-patch", "fixtures", "stop_report.live-a9ccdc52.py"))
T = 1800000000
FP = "None|None|notchecked"

SAY_STUB = """#!/bin/bash
printf '%s\\n' "$*" >> "$STUB_LOG"
[ "$1" = "$STUB_FAIL" ] && exit 1
exit 0
"""
PY_STUB = """import os, sys
open(os.environ["STUB_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(1 if os.environ.get("STUB_FAIL") and os.environ["STUB_FAIL"] in sys.argv[1:] else 0)
"""


class StopReportTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(HOOK.is_file(), "hook file not found: %s" % HOOK)
        self.tmp = Path(tempfile.mkdtemp(prefix="stoprep_"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.state = self.tmp / "state"
        self.cwd = self.tmp / "cwd"
        self.nobin = self.tmp / "nobin"
        for d in (self.home, self.state, self.cwd, self.nobin):
            d.mkdir()
        os.symlink(sys.executable, str(self.nobin / "python3"))
        self.log = self.tmp / "calls.log"

    def stub(self, rel, body):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        p.chmod(0o755)
        return p

    def seed(self, fp, t):
        (self.state / "tower.json").write_text(json.dumps({"fp": fp, "t": t}))

    def run_hook(self, now, say=None, stdin="{}", fail=""):
        env = {"PATH": str(self.nobin), "HOME": str(self.home), "STOP_REPORT_HOME": str(self.state),
               "STOP_REPORT_NOW": str(now), "STOP_REPORT_WHO": "tower", "STUB_LOG": str(self.log), "STUB_FAIL": fail}
        if say:
            env["STOP_REPORT_SAY"] = str(say)
        p = subprocess.run([sys.executable, str(HOOK)], input=stdin, cwd=str(self.cwd), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=30)
        return p

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def saved(self):
        return json.loads((self.state / "tower.json").read_text())

    def test_window_boundary_119_sends_0_120_sends_2_then_0(self):
        say = self.stub("say.sh", SAY_STUB)
        self.seed("old", T)
        self.assertEqual(self.run_hook(T + 119, say).returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.saved(), {"fp": "old", "t": T})
        self.assertEqual(self.run_hook(T + 120, say).returncode, 0)
        self.assertEqual([c.split()[0] for c in self.calls()], ["jarvis", "wanda"])
        self.assertEqual(self.saved(), {"fp": FP, "t": T + 120})
        self.run_hook(T + 121, say)
        self.assertEqual(len(self.calls()), 2)

    def test_box_msg_route_reaches_jarvis_only(self):
        self.stub("bin/box_msg.py", PY_STUB)
        self.seed("old", 0)
        p = self.run_hook(T)
        self.assertEqual(p.returncode, 0)
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("say "), calls)
        self.assertNotIn("wanda", calls[0].split(" ", 1)[0])
        self.assertEqual(self.saved()["fp"], FP)

    def test_tower_falls_back_to_wo_py_send(self):
        self.stub("wo/pipeline/wo.py", PY_STUB)
        self.seed("old", 0)
        self.assertEqual(self.run_hook(T).returncode, 0)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        for lead, c in zip(("jarvis", "wanda"), calls):
            self.assertTrue(c.startswith("send --from tower --no-gh --lead %s " % lead), c)

    def test_never_blocks_and_fingerprint_saved_only_when_a_send_worked(self):
        say = self.stub("say.sh", SAY_STUB)
        # (a) both sends fail
        self.seed("old", 0)
        before = (self.state / "tower.json").read_bytes()
        self.stub("say.sh", SAY_STUB.replace('[ "$1" = "$STUB_FAIL" ] && exit 1', "exit 1"))
        p = self.run_hook(T, say)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual((self.state / "tower.json").read_bytes(), before)
        # (b) only wanda fails
        self.stub("say.sh", SAY_STUB)
        p = self.run_hook(T, say, fail="wanda")
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertEqual(self.saved(), {"fp": FP, "t": T})
        # (c) no sender found
        self.seed("old", 0)
        before = (self.state / "tower.json").read_bytes()
        p = self.run_hook(T)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertEqual((self.state / "tower.json").read_bytes(), before)
        self.assertIn("no send command found", (self.state / "errors.log").read_text())
        # (d) bad stdin
        p = self.run_hook(T, say, stdin="not json")
        self.assertEqual((p.returncode, p.stdout), (0, ""))


class SettingsStopEntry(unittest.TestCase):
    def test_tower_stop_entry_names_stop_report(self):      # DoD-5 (AP5): the pinned live settings template
        """The pinned copy of the live settings template (tower-patch/fixtures/settings.template.live-ae51deeb.json) has exactly one Stop entry that runs hooks/stop_report.py with STOP_REPORT_WHO set. The live tower file (STOP_REPORT_WHO=tower, timeout 15, ~/.claude/settings.json:192-197) is NOT readable here: it is a tower file, never opened by the suite (AP5 is a read recorded in the PR body)."""
        path = Path(__file__).resolve().parents[2] / "tower-patch" / "fixtures" / "settings.template.live-ae51deeb.json"
        data = json.loads(path.read_text())
        cmds = [h.get("command", "") for e in data["hooks"]["Stop"] for h in e.get("hooks", [])]
        mine = [c for c in cmds if c.endswith("hooks/stop_report.py")]
        self.assertEqual(len(mine), 1, cmds)
        self.assertTrue(mine[0].startswith("STOP_REPORT_WHO="), mine[0])
        self.assertEqual(len([c for c in cmds if "stop_report.py" in c]), 1, cmds)


if __name__ == "__main__":
    unittest.main()
