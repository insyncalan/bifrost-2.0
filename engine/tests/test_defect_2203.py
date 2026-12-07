"""Row 2203: tools/lead_nudge_tick.py wakes a lead that owes rows (tmux send-keys, screen first), escalates once to jarvis, dry by default.
Everything uses a stub tmux and a stub wo.py in tmp dirs; a real pane, the live KV and the real wo.py are never touched."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import lead_nudge_tick as t  # noqa: E402

STUB_TMUX = """#!/usr/bin/env python3
import os, sys
d = os.environ["STUB_DIR"]
a = sys.argv[1:]
open(os.path.join(d, "tmux.log"), "a").write(repr(a) + "\\n")
if a[0] == "capture-pane":
    p = os.path.join(d, "pane-" + a[a.index("-t") + 1] + ".txt")
    if not os.path.exists(p):
        sys.exit(1)
    sys.stdout.write(open(p).read())
elif a[0] == "send-keys" and "-l" in a:
    p = os.path.join(d, "pane-" + a[a.index("-t") + 1] + ".txt")
    txt = open(p).read().replace("\\u276f ", "\\u276f " + a[-1], 1)
    open(p, "w").write(txt)
"""
STUB_WO = """import os, sys
open(os.path.join(os.environ["STUB_DIR"], "wo.log"), "a").write(repr(sys.argv[1:]) + "\\n")
"""
IDLE = "work done\n❯ \n  ? for shortcuts   %s/30 agents\n"
BUSY = "working\n✳ Thinking (esc to interrupt)\n❯ \n  %s/30 agents\n"
TYPING = "❯ half typed\n  %s/30 agents\n"
ROW = {"stage_numbering": 2, "stage": 2, "owner": "cap"}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        os.environ["STUB_DIR"] = str(self.dir)
        self.addCleanup(os.environ.pop, "STUB_DIR", None)
        self.tmux = self.dir / "tmux"
        self.tmux.write_text(STUB_TMUX)
        self.tmux.chmod(0o755)
        self.wo = self.dir / "wo.py"
        self.wo.write_text(STUB_WO)
        self.log, self.state = self.dir / "tick.log", self.dir / "state.json"
        self.rows = {"2203": dict(ROW), "2204": dict(ROW, stage=3), "2300": dict(ROW, owner="stark"), "2301": dict(ROW, stage=5)}

    def pane(self, lead, text, n=None):
        (self.dir / ("pane-%s.txt" % lead)).write_text(text % n if n is not None else text)

    def run_tick(self, live=False, rows=None, extra=()):
        out = []
        argv = ["--tmux", str(self.tmux), "--wo", str(self.wo), "--log", str(self.log), "--state", str(self.state)] + (["--live"] if live else []) + list(extra)
        rows = self.rows if rows is None else rows
        rc = t.main(argv, reader=lambda: (rows, []), out=out.append, clock=lambda: 1796612562)
        return rc, out

    def calls(self, name):
        p = self.dir / name
        return [eval(l) for l in p.read_text().splitlines()] if p.exists() else []

    def sends(self):
        return [c for c in self.calls("tmux.log") if c[0] != "capture-pane"]

    def only(self, lead):      # every other lead has an unreadable pane (no file): NOT CHECKED
        self.pane(lead, IDLE, 5)


class T2203(Base):
    def test_an_unreadable_input_is_not_checked_and_never_nudges(self):
        self.pane("cap", "no count here\n❯ \n")                 # unparsable count
        self.pane("stark", "Please run /login\n  3/30 agents\n")      # another login
        self.pane("banner", IDLE, 5)                                  # readable
        # parker: no pane file -> capture-pane fails
        rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        text = "\n".join(out)
        self.assertEqual(text.count("NOT CHECKED:"), 3)
        self.assertEqual([l for l in out if "nudged=yes" in l and ("lead=cap" in l or "lead=stark" in l or "lead=parker" in l)], [])
        self.assertTrue(any("lead=banner" in l and "agents=5" in l for l in out))          # the others are still read
        for lead in ("cap", "stark", "parker"):
            self.assertFalse(any(c[:2] == ["send-keys", "-t"] and c[2] == lead for c in self.sends()))
        # unreadable KV
        out2 = []
        rc = t.main(["--tmux", str(self.tmux)], reader=lambda: (_ for _ in ()).throw(RuntimeError("x")), out=out2.append)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: KV not read", out2[0])

    def test_the_count_is_read_each_tick_and_a_bad_count_is_not_checked(self):
        for n, want in ((3, 3), (14, 14), (20, 20)):
            self.pane("cap", IDLE, n)
            _, out = self.run_tick()
            self.assertTrue(any("lead=cap agents=%d " % want in l for l in out), (n, out))
        for bad in ("31", "-1", "x", "999"):
            self.pane("cap", "❯ \n  %s/30 agents\n" % bad)
            _, out = self.run_tick()
            self.assertTrue(any("lead=cap" in l and "NOT CHECKED" in l for l in out), (bad, out))

    def test_under_the_floor_with_rows_owed_gives_one_nudge(self):
        self.pane("cap", IDLE, 8)
        rc, out = self.run_tick(live=True)
        self.assertEqual(self.sends(), [["send-keys", "-t", "cap", "-l", t.nudge_text(["2203", "2204"])], ["send-keys", "-t", "cap", "Enter"]])
        self.assertEqual([l for l in out if "lead=cap" in l and "nudged=yes" in l].__len__(), 1)
        self.assertEqual(len([l for l in self.log.read_text().splitlines() if "lead=cap" in l]), 1)
        # busy and half-typed panes: logged, never typed
        for text in (BUSY, TYPING):
            (self.dir / "tmux.log").unlink()
            self.pane("cap", text, 8)
            _, out = self.run_tick(live=True)
            self.assertEqual(self.sends(), [])
            self.assertTrue(any("lead=cap" in l and "nudged=no" in l and "busy" in l for l in out), out)

    def test_at_or_above_the_floor_or_no_rows_gives_no_nudge(self):
        self.pane("cap", BUSY, 20)                                   # running workflow at the floor
        _, out = self.run_tick(live=True)
        self.assertTrue(any("lead=cap" in l and "nudged=no" in l for l in out))
        self.pane("cap", IDLE, 4)                                    # under the floor, no rows owed
        _, out = self.run_tick(live=True, rows={"2300": dict(ROW, owner="stark")})
        self.assertTrue(any("lead=cap" in l and "nudged=no" in l and "owed=-" in l for l in out))
        self.pane("cap", BUSY, 15)
        _, out = self.run_tick(live=True)
        self.assertTrue(any("lead=cap" in l and "nudged=no" in l for l in out))
        self.assertEqual(self.sends(), [])
        self.assertEqual(len([l for l in self.log.read_text().splitlines() if "lead=cap" in l]), 3)

    def test_idle_at_or_above_the_floor_with_rows_owed_is_woken(self):
        self.pane("cap", IDLE, 22)
        _, out = self.run_tick(live=True)
        self.assertEqual(len(self.sends()), 2)
        self.assertTrue(any("lead=cap agents=22" in l and "nudged=yes" in l for l in out))

    def test_screen_first_capture_pane_before_every_send_keys(self):
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        seq = [c[0] for c in self.calls("tmux.log") if "cap" in c]
        self.assertEqual(seq[:1], ["capture-pane"])
        for i, c in enumerate(seq):
            if c == "send-keys":
                self.assertEqual(seq[i - 1], "capture-pane", seq)

    def test_a_pane_is_written_only_by_the_fixed_nudge(self):
        self.pane("cap", IDLE, 8)
        self.pane("stark", BUSY, 2)
        self.run_tick(live=True)
        for c in self.calls("tmux.log"):
            self.assertIn(c[0], ("capture-pane", "send-keys"))
            if c[0] == "send-keys":
                self.assertIn(c[3:], (["-l", t.nudge_text(["2203", "2204"])], ["Enter"]))
        self.assertFalse(any(c[0] in ("paste-buffer", "load-buffer") for c in self.calls("tmux.log")))
        self.assertNotIn("stark", [c[2] for c in self.sends()])
        src = Path(t.__file__).read_text()
        self.assertNotIn("shell=True", src)
        body = src.split('"""', 2)[2]
        self.assertNotIn("paste-buffer", body)
        self.assertNotIn("load-buffer", body)

    def test_the_nudge_text_is_fixed_clean_and_once_per_tick(self):
        self.pane("cap", IDLE, 8)
        self.rows["2203"]["title"] = "evil\x1b[31m text"
        self.run_tick(live=True)
        typed = [c[-1] for c in self.sends() if "-l" in c]
        self.assertEqual(typed, [t.TEXT % "2203, 2204"])
        self.assertFalse(any(ord(ch) < 32 or ord(ch) == 127 for ch in typed[0]))
        with self.assertRaises(ValueError):
            t.nudge_text(["22 03; rm"])
        with self.assertRaises(ValueError):
            t.nudge_text([])

    def test_two_nudged_ticks_escalate_once_then_silence(self):
        for i in range(3):
            self.pane("cap", IDLE, 8)
            self.run_tick(live=True)
        msgs = self.calls("wo.log")
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0][:7], ["send", "--from", "wanda", "--lead", "jarvis", "--no-gh", msgs[0][6]])
        self.assertIn("cap", msgs[0][6])
        self.assertIn("2203", msgs[0][6])
        self.assertIn("8", msgs[0][6])
        self.pane("cap", BUSY, 20)                                   # recovery resets
        self.run_tick(live=True)
        for i in range(2):
            self.pane("cap", IDLE, 8)
            self.run_tick(live=True)
        self.assertEqual(len(self.calls("wo.log")), 2)

    def test_every_tick_logs_one_line_per_lead(self):
        for lead in t.LEADS:
            self.pane(lead, IDLE, 9)
        self.run_tick(live=True)
        lines = self.log.read_text().splitlines()
        self.assertEqual(len(lines), 4)
        for l, lead in zip(lines, t.LEADS):
            self.assertIn("lead=%s agents=9 owed=" % lead, l)
            self.assertRegex(l, r"nudged=(yes|no)")
        # a symlink or a folder is NOT CHECKED, nothing written through it
        victim = self.dir / "victim.txt"
        victim.write_text("keep")
        link = self.dir / "link.log"
        link.symlink_to(victim)
        out = []
        rc = t.main(["--live", "--tmux", str(self.tmux), "--wo", str(self.wo), "--log", str(link)], reader=lambda: (self.rows, []), out=out.append)
        self.assertEqual(rc, 2)
        self.assertEqual(victim.read_text(), "keep")
        self.assertTrue(any("not written" in l for l in out))

    def test_a_dry_run_types_and_sends_nothing(self):
        self.pane("cap", IDLE, 8)
        rc, out = self.run_tick()
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.calls("wo.log"), [])
        self.assertFalse(self.log.exists() or self.state.exists())
        self.assertTrue(any("would type:" in l for l in out))
        # a second dry tick after a stored nudge count of 1 says it would send, and sends nothing
        self.state.write_text(json.dumps({"cap": {"nudged": 1, "escalated": False}}))
        _, out = self.run_tick()
        self.assertTrue(any("would send jarvis" in l for l in out))
        self.assertEqual(self.calls("wo.log"), [])


if __name__ == "__main__":
    unittest.main()
