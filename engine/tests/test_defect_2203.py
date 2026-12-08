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
tg = a[a.index("-t") + 1].lstrip("=") if "-t" in a else ""
tg = tg[:-1] if tg.endswith(":") else tg
sess = tg.split(":")[0]
def has(name):
    return os.path.exists(os.path.join(d, name + "-" + sess))
if a[0] == "capture-pane":
    p = os.path.join(d, "pane-" + tg + ".txt")
    n = os.path.join(d, "caps-" + sess)
    k = int(open(n).read()) + 1 if os.path.exists(n) else 1
    open(n, "w").write(str(k))
    flip = os.path.join(d, "flip-" + sess)       # file "N:text": from capture N on, show text
    if os.path.exists(flip):
        at, _, txt = open(flip).read().partition(":")
        if k >= int(at):
            sys.stdout.write(txt)
            sys.exit(0)
    if not os.path.exists(p) or (has("capfail") and k >= 2):
        sys.exit(1)
    sys.stdout.write(open(p).read())
elif a[0] == "send-keys":
    if has("sendfail") and (a[-1] == "Enter" or has("sendfail-all")):
        sys.exit(1)
    if "-l" in a and not has("drop"):
        p = os.path.join(d, "pane-" + tg + ".txt")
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
            self.assertFalse(any(c[:2] == ["send-keys", "-t"] and c[2] == t.target(lead) for c in self.sends()))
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
        self.assertEqual(self.sends(), [["send-keys", "-t", "=cap:", "-l", t.nudge_text(["2203", "2204"])], ["send-keys", "-t", "=cap:", "Enter"]])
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
        seq = [c[0] for c in self.calls("tmux.log") if "=cap:" in c]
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
        self.assertNotIn("=stark:", [c[2] for c in self.sends()])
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
        self.assertEqual(len(self.sends()), 4)                         # tick 3 is silent: nothing typed after the escalation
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
        self.state.write_text(json.dumps({"cap": {"nudged": 1, "escalated": False, "at": 1796612562}}))
        _, out = self.run_tick()
        self.assertTrue(any("would send jarvis" in l for l in out))
        self.assertEqual(self.calls("wo.log"), [])


class Fix2203(Base):
    """Reader fixes (commit 'Row 2203: reader fixes'): each test was red against the first commit."""

    def flag(self, name, lead="cap", body="1"):
        (self.dir / ("%s-%s" % (name, lead))).write_text(body)

    def state_of(self):
        return json.loads(self.state.read_text())

    def test_enter_not_sent_when_the_typed_text_never_lands(self):
        self.pane("cap", IDLE, 8)
        self.flag("drop")
        rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        self.assertFalse(any(c[-1] == "Enter" for c in self.sends()))
        self.assertTrue(any("lead=cap" in l and "NOT CHECKED" in l and "Enter not sent" in l and "nudged=no" in l for l in out), out)

    def test_enter_not_sent_when_only_an_old_echo_is_in_the_scrollback(self):
        self.pane("cap", "❯ " + t.nudge_text(["2203"]) + "\nanswer\n❯ \n  8/30 agents\n")
        self.flag("drop")
        rc, out = self.run_tick(live=True)
        self.assertFalse(any(c[-1] == "Enter" for c in self.sends()))
        self.assertEqual(rc, 2)

    def test_enter_not_sent_when_a_human_typed_before_the_nudge(self):
        self.pane("cap", IDLE, 8)
        self.flag("flip", body="2:❯ half typed sentence " + t.nudge_text(["2203", "2204"]) + "\n  8/30 agents\n")
        rc, out = self.run_tick(live=True)
        self.assertFalse(any(c[-1] == "Enter" for c in self.sends()))
        self.assertEqual(rc, 2)

    def test_pane_that_goes_busy_between_the_captures_gets_nothing_typed(self):
        self.pane("cap", IDLE, 8)
        self.flag("flip", body="2:" + BUSY % 8)
        rc, out = self.run_tick(live=True)
        self.assertEqual(self.sends(), [])
        self.assertTrue(any("lead=cap" in l and "no longer idle" in l for l in out), out)

    def test_a_failing_send_keys_on_one_lead_keeps_the_others_logged(self):
        for lead in ("cap", "stark", "parker", "banner"):
            self.pane(lead, IDLE, 9)
        self.rows["2400"] = dict(ROW, owner="stark")
        self.flag("sendfail", "cap")
        rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        self.assertFalse(any("crashed" in l for l in out), out)
        self.assertTrue(any("lead=cap" in l and "NOT CHECKED: nudge failed" in l for l in out), out)
        self.assertTrue(any("lead=stark" in l and "nudged=yes" in l for l in out))
        self.assertEqual(len([l for l in self.log.read_text().splitlines() if "lead=" in l]), 4)
        self.assertEqual(self.state_of()["stark"]["nudged"], 1)

    def test_a_second_capture_failing_is_that_lead_only(self):
        self.pane("cap", IDLE, 8)
        self.pane("stark", IDLE, 9)
        self.flag("capfail", "cap")
        rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        self.assertTrue(any("lead=cap" in l and "NOT CHECKED: nudge failed (OSError)" in l for l in out), out)
        self.assertTrue(any("lead=stark" in l and "agents=9" in l for l in out))

    def test_targets_are_exact_session_names(self):
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        for c in self.calls("tmux.log"):
            self.assertTrue(c[c.index("-t") + 1].startswith("="), c)
        self.assertEqual(t.target("other:1.0"), "=other:1.0")

    def test_lead_override_is_used_and_bad_forms_are_refused(self):
        self.pane("other:1.0", IDLE, 8)
        self.run_tick(live=True, extra=["--lead", "cap=other:1.0"])
        self.assertTrue(any(c[:3] == ["capture-pane", "-p", "-t"] and c[3] == "=other:1.0" for c in self.calls("tmux.log")))
        for bad in ("cap=.", "cap=:", "cap=..", "cap=-x", "cap=a b", "nobody=cap", "cap=a;b", "cap="):
            rc, out = self.run_tick(extra=["--lead", bad])
            self.assertEqual(rc, 2, bad)
            self.assertIn("REFUSED", out[0], bad)

    def test_two_leads_on_one_session_are_refused(self):
        self.pane("same", IDLE, 8)
        rc, out = self.run_tick(live=True, extra=["--lead", "cap=same", "--lead", "stark=same"])
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", out[0])
        self.assertEqual(self.calls("tmux.log"), [])

    def test_leading_zero_and_zero_tickets_are_not_named(self):
        rows = {k: dict(ROW) for k in ("1", "0001", "0", "12", "0012")}
        self.assertEqual(t.rows_owed(rows, "cap"), ["1", "12"])
        self.assertTrue(t.nudge_text(t.rows_owed(rows, "cap")).endswith("Rows owed: 1, 12."))

    def test_more_than_twenty_rows_say_how_many_more(self):
        rows = {str(n): dict(ROW) for n in range(1, 100)}
        owed = t.rows_owed(rows, "cap")
        self.assertEqual(owed[:3], ["1", "2", "3"])            # numeric order, not text order
        self.assertEqual(len(owed), 99)
        text = t.nudge_text(owed)
        self.assertIn("(+79 more)", text)
        self.assertLessEqual(len(text), 300)
        self.assertEqual(t.rows_owed({"12345678": dict(ROW)}, "cap"), [])      # 8 digits skipped

    def test_stage_edges_and_floor_boundary(self):
        rows = {str(100 + s): dict(ROW, stage=s, stage_numbering=2) for s in (0, 1, 4, 5)}
        got = t.rows_owed(rows, "cap")
        self.assertEqual(len(got), 2)
        self.pane("cap", BUSY, 14)
        _, out = self.run_tick()
        self.assertTrue(any("lead=cap" in l and "busy: pane busy" in l for l in out), out)
        self.pane("cap", BUSY, 15)
        _, out = self.run_tick()
        self.assertTrue(any("lead=cap" in l and "count 15 at or above 15 and pane busy" in l for l in out), out)
        self.pane("cap", IDLE, 14)
        _, out = self.run_tick()
        self.assertTrue(any("lead=cap" in l and "would type" in l for l in out))

    def test_login_marks_and_the_last_count_line(self):
        for mark in ("Not logged in", "Invalid API key", "Please run /login"):
            self.pane("cap", mark + "\n❯ \n  5/30 agents\n")
            _, out = self.run_tick()
            self.assertTrue(any("lead=cap" in l and "NOT CHECKED" in l for l in out), (mark, out))
        self.pane("cap", "quoted 9/30 agents\n❯ \n  22/30 agents\n")
        _, out = self.run_tick()
        self.assertTrue(any("lead=cap agents=22" in l for l in out), out)

    def test_boxed_and_plain_prompts(self):
        self.pane("cap", "answer\n│ > │\n  8/30 agents\n")
        self.assertEqual(t.judge_pane("answer\n│ > │\n  8/30 agents\n"), (8, "idle"))
        self.assertEqual(t.judge_pane("answer\n│ > words │\n  8/30 agents\n"), (8, "typing"))
        self.assertEqual(t.judge_pane("> \n  8/30 agents\n"), (8, "idle"))

    def test_a_crash_is_not_checked_rc_2(self):
        orig = t.rows_owed
        t.rows_owed = lambda *a: (_ for _ in ()).throw(KeyError("x"))
        self.addCleanup(setattr, t, "rows_owed", orig)
        self.pane("cap", IDLE, 8)
        out = []
        rc = t.main(["--tmux", str(self.tmux)], reader=lambda: (self.rows, []), out=out.append)
        self.assertEqual(rc, 2)
        self.assertTrue(any("crashed" in l for l in out), out)

    def test_two_nudged_ticks_escalate_exactly_on_the_second(self):
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        self.assertEqual(self.calls("wo.log"), [])
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        self.assertEqual(len(self.calls("wo.log")), 1)

    def test_a_busy_tick_between_two_nudges_does_not_escalate(self):
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        for _ in range(2):
            self.pane("cap", BUSY, 8)
            self.run_tick(live=True)
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        self.assertEqual(self.calls("wo.log"), [])
        self.assertEqual(self.state_of()["cap"]["nudged"], 1)

    def test_a_stale_state_older_than_the_tick_gap_is_reset(self):
        self.state.write_text(json.dumps({"cap": {"nudged": 1, "escalated": False, "at": 1796612562 - 3 * 86400}}))
        self.pane("cap", IDLE, 8)
        self.run_tick(live=True)
        self.assertEqual(self.calls("wo.log"), [])
        self.assertEqual(self.state_of()["cap"]["nudged"], 1)

    def test_a_corrupt_state_value_resets_that_lead_only(self):
        for bad in ("abc", 1e999, -5, [], None, True):
            self.state.write_text(json.dumps({"cap": {"nudged": bad, "escalated": "false"}, "stark": {"nudged": 1, "escalated": False, "at": 1796612562}}).replace("Infinity", "1e999"))
            for lead in ("cap", "stark"):
                self.pane(lead, IDLE, 8)
            self.rows["2300"] = dict(ROW, owner="stark")
            rc, out = self.run_tick(live=True)
            self.assertFalse(any("crashed" in l for l in out), (bad, out))
            st = self.state_of()
            self.assertEqual(st["cap"]["nudged"], 1, bad)
            self.assertIs(st["cap"]["escalated"], False, bad)
            self.assertEqual(st["stark"]["nudged"], 2, bad)
            self.assertIs(st["stark"]["escalated"], True, bad)
            (self.dir / "wo.log").unlink()

    def test_an_empty_state_file_does_not_block_every_lead(self):
        self.state.write_text("")
        self.pane("cap", IDLE, 8)
        rc, out = self.run_tick(live=True)
        self.assertTrue(any("lead=cap" in l and "nudged=yes" in l for l in out), out)
        self.assertEqual(self.state_of()["cap"]["nudged"], 1)

    def test_live_without_state_says_escalation_is_off(self):
        self.pane("cap", IDLE, 8)
        out = []
        rc = t.main(["--live", "--tmux", str(self.tmux), "--wo", str(self.wo)], reader=lambda: (self.rows, []), out=out.append, clock=lambda: 1796612562)
        self.assertEqual(rc, 2)
        self.assertTrue(any("escalation to jarvis is off" in l for l in out), out)

    def test_an_unwritable_state_sends_no_escalation(self):
        self.state.write_text(json.dumps({"cap": {"nudged": 1, "escalated": False, "at": 1796612562}}))
        self.state.chmod(0o444)
        self.pane("cap", IDLE, 8)
        self.assertFalse(os.access(self.state, os.W_OK), "test needs a non-root user")
        rc, out = self.run_tick(live=True)
        self.assertEqual(self.calls("wo.log"), [])
        self.assertEqual(rc, 2)

    def test_no_typing_after_the_escalation_until_recovered(self):
        for _ in range(2):
            self.pane("cap", IDLE, 8)
            self.run_tick(live=True)
        before = len(self.sends())
        self.pane("cap", IDLE, 8)
        _, out = self.run_tick(live=True)
        self.assertEqual(len(self.sends()), before)
        self.assertTrue(any("lead=cap" in l and "escalated to jarvis already" in l for l in out), out)

    def test_ap7_a_busy_tick_after_the_escalation_is_a_recovery_so_a_later_idle_tick_wakes_again(self):
        for _ in range(2):
            self.pane("cap", IDLE, 8)
            self.run_tick(live=True)
        self.assertEqual(len(self.calls("wo.log")), 1)
        self.pane("cap", BUSY, 8)
        self.run_tick(live=True)
        self.assertIs(self.state_of()["cap"]["escalated"], False)
        before = len(self.sends())
        self.pane("cap", IDLE, 8)
        _, out = self.run_tick(live=True)
        self.assertEqual(len(self.sends()), before + 2, out)
        self.assertTrue(any("lead=cap" in l and "nudged=yes" in l for l in out), out)

    def test_a_refused_escalation_is_not_marked_sent(self):
        self.wo.write_text('print("NOT SENT: refused")\n')
        for _ in range(2):
            self.pane("cap", IDLE, 8)
            rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        self.assertTrue(any("escalation not sent" in l for l in out), out)
        self.assertIs(self.state_of()["cap"]["escalated"], False)


class ReadFixesFirst2203(Base):
    """Read fixes, first pass: state per lead, pane shapes, footer lines."""

    def test_state_is_written_per_lead_so_a_crash_on_a_later_lead_keeps_the_first(self):
        for lead in ("cap", "stark", "parker", "banner"):
            self.pane(lead, IDLE, 8)
        self.rows["2400"] = dict(ROW, owner="stark")
        real = t.judge_pane
        self.pane("parker", "CRASH\n" + IDLE, 8)

        def boom(text):
            if "CRASH" in text:
                raise RuntimeError("crash on lead 3")
            return real(text)
        t.judge_pane = boom
        self.addCleanup(setattr, t, "judge_pane", real)
        rc, out = self.run_tick(live=True)
        self.assertEqual(rc, 2)
        self.assertTrue(any("crashed" in l for l in out), out)
        st = json.loads(self.state.read_text())
        self.assertEqual(st["cap"]["nudged"], 1)
        self.assertEqual(st["stark"]["nudged"], 1)

    def test_escalation_text_has_the_prefix_and_the_limit_and_does_not_claim_not_woken(self):
        for i in range(2):
            self.pane("cap", IDLE, 8)
            self.run_tick(live=True)
        msg = self.calls("wo.log")[0][6]
        self.assertTrue(msg.startswith("lead_nudge_tick (Wanda tooling): "), msg)
        self.assertIn("LIMIT: this tool types a fixed nudge only at an idle empty prompt; a pane it could not read is NOT CHECKED and gets no nudge.", msg)
        self.assertNotIn("Not woken", msg)
        self.assertIn("still under the floor after 2 nudged ticks", msg)
        self.assertIn("2203", msg)
        self.assertTrue(all(c.isprintable() for c in msg), msg)

    def test_a_stale_prompt_followed_by_output_lines_is_not_checked_not_idle(self):
        for n in (1, 2, 3):
            (self.dir / "tmux.log").unlink(missing_ok=True)
            self.pane("cap", "work\n❯ \n" + "".join("output %d\n" % i for i in range(n)) + "  8/30 agents\n")
            rc, out = self.run_tick(live=True)
            self.assertEqual(self.sends(), [], n)
            self.assertTrue(any("lead=cap" in l and "NOT CHECKED" in l and "nudged=no" in l for l in out), (n, out))
            with self.assertRaises(ValueError):
                t.judge_pane("work\n❯ \n" + "".join("output %d\n" % i for i in range(n)) + "  8/30 agents\n")

    def test_footer_lines_after_the_prompt_still_read_as_idle(self):
        self.assertEqual(t.judge_pane(IDLE % 8), (8, "idle"))
        self.assertEqual(t.judge_pane("x\n│ > \n  8/30 agents\n"), (8, "idle"))


class ReadFixesSecond2203(Base):
    """Read fixes, second pass: pane shapes and the real footer shape (synthetic lines only)."""

    def state_of(self):
        return json.loads(self.state.read_text())

    FOOT = "x\n❯ \n  ⏵⏵ auto mode on · 2 shells · ↓ to manage\n\n  ● main\n  ◯ helper-one   Running checks   5m 40s · ↓ 10.0k tokens\n  ◯ helper-two   ▰▰▱▱  1/2 · 4m\n"

    def test_a_state_entry_without_a_usable_integer_at_is_stale_and_reset(self):
        for bad in ({}, {"at": None}, {"at": "1796612562"}, {"at": 1796612562.0}, {"at": True}, {"at": []}):
            self.state.write_text(json.dumps({"cap": dict({"nudged": 1, "escalated": True}, **bad)}))
            self.pane("cap", IDLE, 8)
            (self.dir / "wo.log").unlink(missing_ok=True)
            self.run_tick(live=True)
            self.assertEqual(self.calls("wo.log"), [], bad)
            self.assertEqual(self.state_of()["cap"], {"nudged": 1, "escalated": False, "at": 1796612562}, bad)
        self.assertEqual(t.clean_state({"nudged": 1, "escalated": True}, 1796612562), (0, False))
        self.assertEqual(t.clean_state({"nudged": 1, "escalated": True, "at": 1796612562}, 1796612562), (1, True))

    def test_rows_without_stage_numbering_2_are_counted_named_and_rc_2(self):
        rows = dict(self.rows, **{"2500": {"stage": 2, "owner": "cap"}, "2501": dict(ROW, stage_numbering=1), "2502": dict(ROW, stage=9)})
        self.pane("cap", IDLE, 8)
        rc, out = self.run_tick(rows=rows)
        self.assertEqual(rc, 2)
        line = [l for l in out if "lead=cap" in l][0]
        self.assertIn("NOT CHECKED: 3 row(s) not judged", line)
        for tk in ("2500", "2501", "2502"):
            self.assertIn(tk, line)
        self.assertIn("would type", line)            # the judged rows are still read
        self.assertEqual(t.rows_unjudged(rows, "cap"), ["2500", "2501", "2502"])
        self.assertEqual(t.rows_unjudged(rows, "stark"), [])
        rc, out = self.run_tick()
        self.assertEqual(out[0].count("not judged"), 0, out)
        self.assertEqual(out[-1], "lead-nudge leads=4 not_checked=3")      # the 3 unreadable panes of the stub, no row-judging NOT CHECKED

    def test_a_row_of_another_builder_without_numbering_does_not_taint_this_lead(self):
        rows = dict(self.rows, **{"2600": {"stage": 2, "owner": "stark"}})
        self.pane("cap", IDLE, 8)
        _, out = self.run_tick(rows=rows)
        self.assertFalse(any("lead=cap" in l and "not judged" in l for l in out), out)

    def test_status_footer_below_the_prompt_is_not_stale(self):
        self.assertEqual(t.judge_pane(self.FOOT + "  8/30 agents\n"), (8, "idle"))
        for foot in ("  ⏵⏵ auto mode on · 2 shells · ↓ to manage\n", "  ⏸ plan mode on\n", "  2 shells, 1 monitor\n", "  3 agents · ↓ to manage\n", "──────────\n  ⏵⏵ auto mode on · 1 task\n  ● main\n"):
            self.assertFalse(t.stale_prompt("x\n❯ \n" + foot), foot)
        self.assertEqual(t.input_line(self.FOOT), "")

    def test_real_output_lines_below_the_prompt_stay_stale(self):
        for out_line in ("  Ran 3 tests and all passed\n", "  ● main\n", "  ◯ helper-one   Running checks\n", "  I have 2 shells open now\n", "  ⎿ tool result line\n"):
            self.assertTrue(t.stale_prompt("x\n❯ \n" + out_line), out_line)
        self.assertTrue(t.stale_prompt("x\n❯ \n  ⏵⏵ auto mode on · 2 shells\n  Ran 3 tests and all passed\n"))
        with self.assertRaises(ValueError):
            t.judge_pane("x\n❯ \n  ● main\n  8/30 agents\n")

    def test_huge_integer_at_is_stale_not_a_crash(self):
        for at in (10 ** 400, -(10 ** 400), 2 ** 63):
            self.assertEqual(t.clean_state({"nudged": 1, "escalated": True, "at": at}, 1000000000), (0, False), at)
            self.assertEqual(t.clean_state({"nudged": 1, "at": at}, 1e9), (0, False), at)
        self.state.write_text('{"cap": {"nudged": 1, "at": 1' + "0" * 400 + '}}')
        self.pane("cap", IDLE, 8)
        rc, out = self.run_tick(live=True)
        self.assertFalse(any("crashed" in l for l in out), out)

    def test_non_ascii_or_inline_text_below_the_prompt_stays_stale(self):
        for tail in ("错误：失败了\n", "Ошибка\n", "１２３\n", "...\n", "● \n", "✓\n", "built 3/30 agents ok\n", "run ? for shortcuts please\n",
                     "  3 agents\n", "  ⏵ rm -rf done\n  ● deleted file\n"):
            self.assertTrue(t.stale_prompt("x\n❯ \n" + tail + "  12/30 agents\n"), tail)
            with self.assertRaises(ValueError, msg=tail):
                t.judge_pane("x\n❯ \n" + tail + "  12/30 agents\n")


if __name__ == "__main__":
    unittest.main()
