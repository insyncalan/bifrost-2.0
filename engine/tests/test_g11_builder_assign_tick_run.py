"""Row 2266 (Bifrost G11, tick 16): tools/builder_assign_tick_run.py is the thin run wrapper of tools/builder_assign_tick.py. The switch file builder-assign.apply in --state-dir adds exactly one --apply;
no file is dry. Tests use a fake run (no real KV, cron, say.sh or outbox); one test runs the real tool, which refuses --apply with no notifier before it opens any KV."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import builder_assign_tick_run as w  # noqa: E402
import builder_assign_tick as tool  # noqa: E402

HEAD = "a" * 40
SWITCH = "builder-assign.apply"
NC_LINE = "NOT CHECKED: builder-assign.apply is not a regular file, run is dry"
DOC = ROOT / "docs" / "builder-assign-tick-install.md"
GOLIVE = ROOT / "docs" / "bifrost-go-live.md"
SWITCHES = ROOT / "docs" / "owner-switch-table.md"


class Fake:
    def __init__(self, rc=0, text="tool line\n"):
        self.calls, self.rc, self.text = [], rc, text

    def __call__(self, cmd, timeout, env):
        self.calls.append((list(cmd), timeout, dict(env)))
        return self.rc, self.text


def go(sd, fake, extra=None):
    lines = []
    args = ["--state-dir", sd, "1901", "1902", "--head", HEAD, "--quote", "pickup words", "--builders", "/x/b.json", "--queue", "/x/q.json"] + (extra or [])
    rc = w.main(args, run=fake, out=lines.append)
    return rc, lines


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.sd = self.d.name
        self.addCleanup(self.d.cleanup)

    def test_apply_only_when_the_switch_is_a_regular_file(self):
        f1 = Fake()
        rc, lines = go(self.sd, f1)
        cmd = f1.calls[0][0]
        self.assertEqual(rc, 0)
        self.assertEqual(cmd.count("--apply"), 0)
        self.assertTrue(lines[-1].endswith("mode=dry exit=0"), lines)
        base = ["python3", str(ROOT / "tools" / "builder_assign_tick.py"), "1901", "1902", "--head", HEAD, "--quote", "pickup words", "--builders", "/x/b.json", "--queue", "/x/q.json"]
        self.assertEqual(cmd, base)
        Path(self.sd, SWITCH).write_text("")
        f2 = Fake()
        rc, lines = go(self.sd, f2)
        cmd2 = f2.calls[0][0]
        self.assertEqual(rc, 0)
        self.assertEqual(cmd2.count("--apply"), 1)
        self.assertEqual([c for c in cmd2 if c != "--apply"], base)
        self.assertTrue(lines[-1].endswith("mode=apply exit=0"), lines)
        for c in (cmd, cmd2):
            self.assertEqual(c.count("--outbox"), 0)
            self.assertNotIn("--state-dir", c)
        self.assertEqual(f1.calls[0][1], 120)

    def test_a_symlink_folder_or_fifo_switch_is_dry_with_one_not_checked_line(self):
        sw = os.path.join(self.sd, SWITCH)
        for kind in ("symlink", "folder", "fifo"):
            if os.path.lexists(sw):
                os.rmdir(sw) if os.path.isdir(sw) and not os.path.islink(sw) else os.remove(sw)
            if kind == "symlink":
                real = os.path.join(self.sd, "real")
                Path(real).write_text("")
                os.symlink(real, sw)
            elif kind == "folder":
                os.mkdir(sw)
            else:
                os.mkfifo(sw)
            f = Fake()
            rc, lines = go(self.sd, f)
            self.assertEqual(f.calls[0][0].count("--apply"), 0, kind)
            self.assertEqual(lines.count(NC_LINE), 1, kind)
            self.assertEqual(len([x for x in lines if x.startswith("NOT CHECKED")]), 1, kind)
            self.assertTrue(lines[-1].endswith("mode=dry exit=0"), (kind, lines))

    def test_deleting_the_switch_makes_the_next_run_dry(self):
        sw = Path(self.sd, SWITCH)
        sw.write_text("")
        f1 = Fake()
        go(self.sd, f1)
        self.assertEqual(f1.calls[0][0].count("--apply"), 1)
        os.remove(sw)
        before = sorted(os.listdir(self.sd))
        f2 = Fake()
        rc, lines = go(self.sd, f2)
        self.assertEqual((rc, f2.calls[0][0].count("--apply")), (0, 0))
        self.assertTrue(lines[-1].endswith("mode=dry exit=0"), lines)
        self.assertEqual(sorted(os.listdir(self.sd)), before)

    def test_switch_present_but_no_notifier_the_real_tool_refuses_and_writes_nothing(self):
        Path(self.sd, SWITCH).write_text("")
        lines = []
        env = {k: v for k, v in os.environ.items() if k != "BIFROST_HEARTBEATS"}
        with mock.patch.dict(os.environ, env, clear=True):
            rc = w.main(["--state-dir", self.sd, "--python", sys.executable, "1901", "--head", HEAD, "--quote", "q"], out=lines.append)
        self.assertEqual(rc, 2)
        body = [x for ln in lines[:-1] for x in ln.splitlines() if x.strip()]
        self.assertEqual(body.count(tool.NOT_WIRED), 1)
        self.assertEqual([x for x in body if x != tool.NOT_WIRED], ["NOT CHECKED: BIFROST_HEARTBEATS is not set, no beat written for builder_assign_tick"])
        self.assertNotIn("{", "".join(lines))
        self.assertTrue(lines[-1].endswith("mode=apply exit=2"), lines)
        self.assertEqual(os.listdir(self.sd), [SWITCH])

    def test_a_raise_or_a_timeout_is_not_checked_exit_2(self):
        def boom(cmd, timeout, env):
            raise subprocess.TimeoutExpired(cmd, timeout)
        lines = []
        rc = w.main(["--state-dir", self.sd, "1901", "--head", HEAD, "--quote", "q"], run=boom, out=lines.append)
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: builder assign did not complete (") for x in lines), lines)

    def test_apply_or_outbox_given_by_hand_is_refused(self):
        for bad in ("--apply", "--outbox"):
            f = Fake()
            rc, lines = go(self.sd, f, [bad] if bad == "--apply" else [bad, "/x/o.sqlite"])
            self.assertEqual((rc, f.calls), (2, []), bad)
            self.assertTrue(lines[0].startswith("REFUSED:"), lines)

    def test_every_abbreviation_of_a_guarded_flag_is_refused(self):
        # the tool is plain argparse: --ap, --appl, --ou ... reach it as --apply / --outbox
        for full in ("--apply", "--outbox"):
            for n in range(4, len(full) + 1):
                ab = full[:n]
                for extra in ([ab], [ab + "=/x/o"], [ab, "/x/o.sqlite"]):
                    f = Fake()
                    rc, lines = go(self.sd, f, extra)
                    self.assertEqual((rc, f.calls), (2, []), extra)
                    self.assertTrue(lines[0].startswith("REFUSED:"), lines)

    def test_the_one_letter_abbreviation_of_outbox_is_refused(self):
        # argparse of the tool takes --o as --outbox (the only flag starting with o)
        for extra in (["--o"], ["--o=/x/o"], ["--o", "/x/o.sqlite"], ["--a"], ["--a=1"]):
            f = Fake()
            rc, lines = go(self.sd, f, extra)
            self.assertEqual((rc, f.calls), (2, []), extra)
            self.assertTrue(lines[0].startswith("REFUSED:"), lines)

    def test_the_named_abbreviations_of_apply_are_refused(self):
        for ab in ("--app", "--appl", "--ap"):
            f = Fake()
            rc, lines = go(self.sd, f, [ab])
            self.assertEqual((rc, f.calls), (2, []), ab)
            self.assertTrue(lines[0].startswith("REFUSED:"), lines)

    def test_tool_line_not_checked_with_rc_0_is_rc_2(self):
        f = Fake(0, "NOT CHECKED: kv down\n")
        rc, lines = go(self.sd, f)
        self.assertEqual(rc, 2)
        self.assertTrue(lines[-1].endswith("exit=2"), lines)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines), lines)

    def test_empty_output_with_rc_0_is_rc_2(self):
        for text in ("", "\n", None):
            f = Fake(0, text)
            rc, lines = go(self.sd, f)
            self.assertEqual(rc, 2, repr(text))
            self.assertTrue(lines[-1].endswith("exit=2"), lines)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines), lines)

    def test_an_rc_outside_0_1_2_is_rc_2(self):
        for code in (3, -1, 127, 7, -9, None, "0"):
            f = Fake(code, "tool line\n")
            rc, lines = go(self.sd, f)
            self.assertEqual(rc, 2, repr(code))
            self.assertTrue(lines[-1].endswith("exit=2"), lines)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines), lines)

    def test_rc_1_and_rc_2_with_output_pass_through(self):
        for code in (1, 2):
            rc, lines = go(self.sd, Fake(code, "tool line\n"))
            self.assertEqual(rc, code)
            self.assertTrue(lines[-1].endswith("exit=%d" % code), lines)

    def test_abbreviations_of_the_wrappers_own_flags_are_refused(self):
        for ab in ("--state", "--stat", "--py", "--pyth", "--check", "--check", "--checkou", "--state=D", "--py=python3", "--check=/x"):
            f = Fake()
            lines = []
            rc = w.main(["--state-dir", self.sd, "1901", "--head", HEAD, "--quote", "q", ab, "x"], run=f, out=lines.append)
            self.assertEqual((rc, f.calls), (2, []), ab)
            self.assertTrue(lines[0].startswith("REFUSED:"), lines)

    def test_the_tools_own_stamps_flag_still_passes(self):
        f = Fake()
        rc, lines = go(self.sd, f, ["--stamps", "/x/s.json"])
        self.assertEqual(rc, 0)
        self.assertIn("--stamps", f.calls[0][0])

    def test_install_doc_names_the_120_s_timeout(self):
        t = DOC.read_text(encoding="utf-8")
        sec = t.split("## Run wrapper and switch file", 1)[1].split("\n## ", 1)[0]
        self.assertIn("120 s", sec)
        self.assertIn("exit 2", sec)

    def test_dry_default_stays_and_other_flags_pass(self):
        f = Fake()
        rc, lines = go(self.sd, f, ["--actor", "relay"])
        self.assertEqual(rc, 0)
        self.assertNotIn("--apply", f.calls[0][0])
        self.assertIn("--actor", f.calls[0][0])


def blocks(text):
    return re.findall(r"```[^\n]*\n(.*?)```", text, re.S)


class Docs(unittest.TestCase):
    def test_install_doc_has_a_proof_and_a_kill_switch_section(self):
        t = DOC.read_text(encoding="utf-8")
        heads = re.findall(r"^## (.+)$", t, re.M)
        self.assertEqual(heads.count("Proof"), 1)
        self.assertEqual(heads.count("Kill switch"), 1)
        proof = t.split("## Proof", 1)[1].split("\n## ", 1)[0]
        kill = t.split("## Kill switch", 1)[1].split("\n## ", 1)[0]
        pb = blocks(proof)
        cmds = [ln for b in pb for ln in b.splitlines() if ln.strip()]
        self.assertEqual(len(cmds), 2, cmds)
        self.assertIn("python3 tools/builder_assign_tick_run.py --state-dir STATE 1901 --head SHA --quote 'TEXT' --builders FILE --queue FILE", cmds[0])
        self.assertEqual(cmds[1].strip(), "kv-read get 1901")
        for w_ in ('"shadow": true', "mode=dry", '"builder": "<lead>"', "~/bin/kv-read", "not in this repo", "N9"):
            self.assertIn(w_, proof, w_)
        self.assertIn("rm STATE/builder-assign.apply", kill)
        self.assertIn("cron line", kill)
        self.assertIn(SWITCH, t)
        for b in blocks(t):
            self.assertNotIn("--apply", b)

    def test_job_is_in_both_tables(self):
        g = GOLIVE.read_text(encoding="utf-8")
        row = [ln for ln in g.splitlines() if ln.startswith("| `builder_assign_tick_run`")]
        self.assertEqual(len(row), 1)
        cells = [c.strip() for c in row[0].strip().strip("|").split("|")]
        self.assertEqual(cells[1:], ["`tools/builder_assign_tick_run.py`", "docs/builder-assign-tick-install.md", "no", "file builder-assign.apply", "owner to confirm", "dry / not installed"])
        line = [ln for ln in g.splitlines() if ln.startswith("Switch owners still")]
        self.assertEqual(len(line), 1)
        self.assertIn("(15 jobs)", line[0])
        self.assertIn("builder_assign_tick_run", line[0])
        s = [ln for ln in SWITCHES.read_text(encoding="utf-8").splitlines() if ln.startswith("| `builder_assign_tick_run`")]
        self.assertEqual(len(s), 1)
        sc = [c.strip() for c in s[0].strip().strip("|").split("|")]
        self.assertEqual(sc[1], "file builder-assign.apply")
        self.assertEqual(sc[2:5], ["owner to confirm"] * 3)
        self.assertIn("`tools/builder_assign_tick_run.py`", sc[5])
        self.assertNotIn("--print" + "-cron", (ROOT / "tools" / "builder_assign_tick_run.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
