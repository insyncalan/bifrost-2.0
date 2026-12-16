"""Row 2044 (Bifrost SA, BIF-09, BIF-10): the ticket, day, PR and head strings are checked before they reach a file path, an rm -rf or a branch order.
AP1 qa_results ticket; AP2 shadow_daily --day; AP3 qa_run.sh PR argument; AP4 and AP5 pickup_path ticket and head. Offline: no GitHub, no KV, no Dum-E."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pickup_path as pp  # noqa: E402
import shadow_daily as sd  # noqa: E402
from bifrost import kv_ledger, qa_results as q  # noqa: E402

H = "a" * 40
AT = "2026-12-03T10:00:00+04:00"
OK_SCOPE = {"ok": True, "ticket": "1", "changed": ["a.py"], "extra": []}


class QaResultsTicket(unittest.TestCase):
    def test_ticket_must_be_digits_in_qa_results(self):
        for bad in ("../../x", "12/3", "1 2", "", "12345678", "a1", "1\n", "-1"):
            with tempfile.TemporaryDirectory() as d:
                ran = []
                with self.assertRaises(ValueError, msg=repr(bad)):
                    q.run_checks([{"ticket": bad, "head": H, "check": "scope"}], lambda o: ran.append(o) or (0, OK_SCOPE), d, 1, AT)
                self.assertEqual((ran, os.listdir(d)), ([], []), bad)
        with tempfile.TemporaryDirectory() as d:
            paths = q.run_checks([{"ticket": "1234567", "head": H, "check": "scope"}], lambda o: (0, OK_SCOPE), d, 1, AT)
            self.assertEqual([os.path.dirname(p) for p in paths], [d])
            self.assertEqual(os.listdir(d), ["1234567-%s-scope.json" % H])


class ShadowDay(unittest.TestCase):
    def test_day_must_be_a_date(self):
        for bad in ("../x", "2026-13-01", "2026-02-30", "20261203", "2026-12-3", "x", "", "2026-12-03/../y"):
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit, msg=repr(bad)) as cm:
                    sd.main(["--db", os.path.join(d, "none.db"), "--day", bad, "--state-dir", d])
                self.assertEqual(cm.exception.code, 2, bad)
                self.assertEqual(os.listdir(d), [], bad)
        self.assertEqual(sd._day("2026-12-03"), "2026-12-03")
        self.assertEqual(sd._day("2024-02-29"), "2024-02-29")


class QaRunPr(unittest.TestCase):
    def test_qa_run_sh_refuses_a_bad_pr_argument(self):
        script = os.environ.get("QA_RUN_SCRIPT_UNDER_TEST") or str(ROOT / "tools" / "qa_server" / "qa_run.sh")
        for bad in ("1/../x", "1/../../x", "12abc", "1 ", "7;touch", "\u0661\u0662", "\uff11\uff12"):      # the last two: Arabic-Indic and fullwidth digits (a UTF-8 locale let [0-9] pass them)
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, "pr-1"))
                keep = os.path.join(d, "x")
                Path(keep).write_text("keep")
                bin_ = os.path.join(d, "bin")
                os.makedirs(bin_)
                gh = os.path.join(bin_, "gh")
                Path(gh).write_text("#!/bin/bash\nexit 1\n")
                os.chmod(gh, 0o755)
                env = dict(os.environ, QA_RUNS=d, PATH=bin_ + ":" + os.environ["PATH"], LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8")
                r = subprocess.run(["bash", script, bad], env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 2, (bad, r.stdout, r.stderr))
                self.assertIn("usage: qa_run.sh", r.stderr, bad)
                self.assertTrue(os.path.exists(keep), "rm -rf reached %r" % bad)
                self.assertTrue(os.path.isdir(os.path.join(d, "pr-1")), bad)
        with tempfile.TemporaryDirectory() as d:      # a plain number still goes on to the clone step (the fake gh fails it: NOT_CHECKED, rc 2, not a usage error)
            bin_ = os.path.join(d, "bin")
            os.makedirs(bin_)
            Path(os.path.join(bin_, "gh")).write_text("#!/bin/bash\nexit 1\n")
            os.chmod(os.path.join(bin_, "gh"), 0o755)
            r = subprocess.run(["bash", script, "12"], env=dict(os.environ, QA_RUNS=d, PATH=bin_ + ":" + os.environ["PATH"]), capture_output=True, text=True, timeout=60)
            self.assertIn("QA 12 NOT_CHECKED clone failed", r.stdout)


class PickupInputs(unittest.TestCase):
    def call(self, tickets, head):
        with tempfile.TemporaryDirectory() as d:
            ran = []
            quote = "start development"
            try:
                pp.run_kv(object(), tickets, head, quote, {}, client=lambda *a, **k: ran.append(a))      # row 2336 slice 5: was pp.run (SQLite); run_kv checks the same inputs first, before it reads anything
            except ValueError as e:
                return str(e), ran, os.listdir(d)
            self.fail("no refusal for %r %r" % (tickets, head))

    def test_pickup_path_refuses_a_bad_ticket(self):
        for bad in ("../../x", "12/3", "1 2", "", "a1", "1\n", "-1"):
            why, ran, files = self.call(["5", bad], H)
            self.assertIn("not digits only", why)
            self.assertEqual((ran, files), ([], []), bad)

    def test_pickup_path_refuses_a_bad_head(self):
        for bad in ("abc", "A" * 40, "a" * 39, "a" * 41, "../x", "", None, "a" * 39 + "\n"):
            why, ran, files = self.call(["5"], bad)
            self.assertIn("not a full 40-hex sha", why)
            self.assertEqual((ran, files), ([], []), repr(bad))

    def test_the_command_line_prints_not_checked_and_returns_2(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stderr(io.StringIO()) as err:
            with mock.patch.object(kv_ledger, "open_live", lambda by: type("K", (), {"close": lambda self: None})()):      # row 2336 slice 5: --kv in place of --db; the inputs are refused before any row is read
                self.assertEqual(pp.main(["../x", "--kv", "--controls", d, "--head", H, "--quote", "q"]), 2)
                self.assertEqual(pp.main(["5", "--kv", "--controls", d, "--head", "zz", "--quote", "q"]), 2)
            self.assertEqual(os.listdir(d), [])
        self.assertEqual(err.getvalue().count("not checked: "), 2, err.getvalue())

    def test_good_inputs_pass_the_check(self):
        pp.check_inputs(["1", "2046"], H)


if __name__ == "__main__":
    unittest.main()
