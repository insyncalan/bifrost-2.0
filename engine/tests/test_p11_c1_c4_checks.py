"""P11 rollback steps C1 and C4 of docs/p11-cutover/steps.md as two READ-ONLY checks of engine/tools/cutover_day.py (c1-check, c4-check).
They read a pause-flag file, a ledger file's permission and a crontab TEXT file passed as an argument; they never read the real crontab and write nothing.
Every path here is inside a temp directory. Exit codes: 0 all OK, 1 a FAIL, 2 bad argument or a missing file (NOT CHECKED)."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))

TICK = "*/5 * * * * cd /x && python3 -m bifrost.tick"
HOURLY = "0 * * * * cd /x && python3 -m bifrost.hourly"
KEEPER = "*/10 * * * * /x/keeper-run"


class Base(unittest.TestCase):
    def setUp(self):
        import cutover_day
        self.tool = cutover_day
        self.tmp = tempfile.TemporaryDirectory(prefix="p11c14-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.tool.main([str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def cron(self, *lines, name="cron.txt"):
        p = self.root / name
        p.write_text("\n".join(lines) + "\n")
        return p

    def snapshot(self):
        return sorted((str(p.relative_to(self.root)), p.read_bytes()) for p in self.root.rglob("*") if p.is_file())


class C1(Base):
    def test_cron_with_neither_line_is_stopped(self):
        code, out, err = self.run_tool("c1-check", "--cron-text", self.cron("MAILTO=x", "", "0 3 * * * other"))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out.startswith("OK"), out)

    def test_an_active_tick_line_is_not_stopped(self):
        code, out, _ = self.run_tool("c1-check", "--cron-text", self.cron(TICK))
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)
        self.assertIn("bifrost.tick", out)
        self.assertNotIn("bifrost.hourly", out)

    def test_an_active_hourly_line_is_not_stopped(self):
        code, out, _ = self.run_tool("c1-check", "--cron-text", self.cron(HOURLY))
        self.assertEqual(code, 1, out)
        self.assertIn("bifrost.hourly", out)
        self.assertNotIn("bifrost.tick", out)

    def test_both_active_names_both(self):
        code, out, _ = self.run_tool("c1-check", "--cron-text", self.cron(TICK, HOURLY))
        self.assertEqual(code, 1, out)
        self.assertIn("bifrost.tick", out)
        self.assertIn("bifrost.hourly", out)

    def test_commented_and_indented_commented_lines_are_stopped(self):
        code, out, err = self.run_tool("c1-check", "--cron-text", self.cron("# " + TICK, "   #" + HOURLY))
        self.assertEqual(code, 0, out + err)

    def test_an_indented_active_line_is_active(self):
        code, out, _ = self.run_tool("c1-check", "--cron-text", self.cron("   " + TICK))
        self.assertEqual(code, 1, out)

    def test_flag_present_is_stopped_even_with_active_cron(self):
        flag = self.root / "paused.flag"
        flag.write_text("")
        code, out, err = self.run_tool("c1-check", "--flag", flag, "--cron-text", self.cron(TICK, HOURLY))
        self.assertEqual(code, 0, out + err)

    def test_flag_present_alone_is_stopped(self):
        flag = self.root / "paused.flag"
        flag.write_text("")
        self.assertEqual(self.run_tool("c1-check", "--flag", flag)[0], 0)

    def test_a_folder_named_as_the_flag_is_not_a_flag(self):
        self.assertEqual(self.run_tool("c1-check", "--flag", self.root)[0], 1)

    def test_an_empty_crontab_text_is_stopped(self):
        empty = self.root / "empty.txt"
        empty.write_text("")
        self.assertEqual(self.run_tool("c1-check", "--cron-text", empty)[0], 0)
        self.assertEqual(self.run_tool("c1-check", "--flag", self.root / "nope.flag", "--cron-text", empty)[0], 0)

    def test_flag_absent_alone_is_not_stopped(self):
        code, out, _ = self.run_tool("c1-check", "--flag", self.root / "nope.flag")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)

    def test_flag_absent_and_cron_clean_is_stopped(self):
        code, out, err = self.run_tool("c1-check", "--flag", self.root / "nope.flag", "--cron-text", self.cron("0 3 * * * other"))
        self.assertEqual(code, 0, out + err)

    def test_flag_absent_and_cron_active_is_not_stopped(self):
        self.assertEqual(self.run_tool("c1-check", "--flag", self.root / "nope.flag", "--cron-text", self.cron(HOURLY))[0], 1)

    def test_missing_cron_text_file_is_2_not_checked(self):
        code, out, _ = self.run_tool("c1-check", "--cron-text", self.root / "nope.txt")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED", out)

    def test_cron_text_that_is_a_folder_is_2(self):
        self.assertEqual(self.run_tool("c1-check", "--cron-text", self.root)[0], 2)

    def test_missing_cron_text_file_is_2_even_when_the_flag_is_present(self):
        flag = self.root / "paused.flag"
        flag.write_text("")
        self.assertEqual(self.run_tool("c1-check", "--flag", flag, "--cron-text", self.root / "nope.txt")[0], 2)

    def test_no_argument_is_2(self):
        self.assertEqual(self.run_tool("c1-check")[0], 2)

    def test_nothing_is_written(self):
        flag = self.root / "paused.flag"
        flag.write_text("")
        cron = self.cron(TICK)
        before = self.snapshot()
        self.run_tool("c1-check", "--flag", flag, "--cron-text", cron)
        self.assertEqual(self.snapshot(), before)


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can write a read-only file")
class C4ReadOnly(Base):
    def test_a_read_only_copy_is_refused_exit_1(self):
        led = self.root / "ledger.db"
        led.write_text("x")
        led.chmod(0o444)
        code, out, _ = self.run_tool("c4-check", led, "--cron-text", self.cron(KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)
        self.assertIn("not writable", out)
        self.assertNotIn("Keeper cron line is missing", out)


class C4(Base):
    def ledger(self):
        led = self.root / "ledger.db"
        led.write_text("x")
        led.chmod(0o644)
        return led

    def test_writable_and_cron_present_is_ok(self):
        code, out, err = self.run_tool("c4-check", self.ledger(), "--cron-text", self.cron("# note", KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out.startswith("OK"), out)

    def test_commented_cron_is_exit_1(self):
        code, out, _ = self.run_tool("c4-check", self.ledger(), "--cron-text", self.cron("#" + KEEPER, "  # " + KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 1, out)
        self.assertIn("Keeper cron", out)
        self.assertNotIn("not writable", out)

    def test_cron_without_the_pattern_is_exit_1(self):
        self.assertEqual(self.run_tool("c4-check", self.ledger(), "--cron-text", self.cron(TICK), "--keeper-pattern", "keeper-run")[0], 1)

    def test_missing_ledger_is_exit_2(self):
        code, out, _ = self.run_tool("c4-check", self.root / "nope.db", "--cron-text", self.cron(KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED", out)

    def test_ledger_that_is_a_folder_is_exit_2(self):
        self.assertEqual(self.run_tool("c4-check", self.root, "--cron-text", self.cron(KEEPER), "--keeper-pattern", "keeper-run")[0], 2)

    def test_missing_cron_text_is_exit_2(self):
        self.assertEqual(self.run_tool("c4-check", self.ledger(), "--cron-text", self.root / "nope.txt", "--keeper-pattern", "keeper-run")[0], 2)

    def test_missing_pattern_or_cron_argument_is_exit_2(self):
        led = self.ledger()
        self.assertEqual(self.run_tool("c4-check", led, "--cron-text", self.cron(KEEPER))[0], 2)
        self.assertEqual(self.run_tool("c4-check", led, "--keeper-pattern", "keeper-run")[0], 2)

    def test_empty_pattern_is_exit_2(self):
        self.assertEqual(self.run_tool("c4-check", self.ledger(), "--cron-text", self.cron(KEEPER), "--keeper-pattern", "")[0], 2)

    def test_not_writable_via_a_patched_access_is_exit_1_even_as_root(self):
        from unittest import mock
        led = self.ledger()
        with mock.patch.object(self.tool.os, "access", return_value=False) as acc:
            code, out, _ = self.run_tool("c4-check", led, "--cron-text", self.cron(KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 1, out)
        self.assertEqual(acc.call_args[0][1], os.W_OK)

    def test_both_failures_exit_1_and_both_named(self):
        from unittest import mock
        with mock.patch.object(self.tool.os, "access", return_value=False):
            code, out, _ = self.run_tool("c4-check", self.ledger(), "--cron-text", self.cron("#" + KEEPER), "--keeper-pattern", "keeper-run")
        self.assertEqual(code, 1, out)
        self.assertIn("not writable", out)
        self.assertIn("Keeper cron", out)

    def test_nothing_is_written_or_changed(self):
        led = self.ledger()
        cron = self.cron(KEEPER)
        before = self.snapshot()
        mode = led.stat().st_mode
        self.run_tool("c4-check", led, "--cron-text", cron, "--keeper-pattern", "keeper-run")
        self.assertEqual((self.snapshot(), led.stat().st_mode), (before, mode))


class Wiring(unittest.TestCase):
    def test_the_two_names_are_in_the_docstring_and_the_docs(self):
        docs = ENGINE.parent / "docs"
        doc = (ENGINE / "tools" / "cutover_day.py").read_text()
        steps = (docs / "p11-cutover" / "steps.md").read_text()
        run = (docs / "p11-live-steps" / "runbook.md").read_text()
        for n in ("c1-check", "c4-check"):
            self.assertIn(n, doc.split('"""')[1])
            self.assertIn(n, steps)
            self.assertIn(n, run)


if __name__ == "__main__":
    unittest.main()
