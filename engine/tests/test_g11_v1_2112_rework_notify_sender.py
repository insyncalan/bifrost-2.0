"""Issue 2112: the shell entry of tools/rework_notify_run.py gets a real sender that runs say.sh to wanda. Fakes only: subprocess is stubbed, no real say.sh, no message, no dialog."""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import rework_notify_run as rnr  # noqa: E402


class Done:
    def __init__(self, rc, err=""):
        self.returncode, self.stderr = rc, err


class FakeRun:
    def __init__(self, rc=0, exc=None):
        self.calls, self.rc, self.exc = [], rc, exc

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.exc:
            raise self.exc
        return Done(self.rc, "boom " + "e" * 400)


class SayFile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.say = os.path.join(d.name, "say.sh")
        open(self.say, "w").close()
        os.chmod(self.say, 0o755)
        self.plain = os.path.join(d.name, "plain.sh")
        open(self.plain, "w").close()
        os.chmod(self.plain, 0o644)


class SenderTests(SayFile):
    def test_runs_say_sh_to_wanda_with_the_text_as_one_argument(self):
        fr = FakeRun()
        rnr.say_sender(self.say, run=fr)("Cap", "ticket 7 failing; x y", "k")
        argv, kw = fr.calls[0]
        self.assertEqual(argv, [self.say, "wanda", "ticket 7 failing; x y"])
        self.assertFalse(kw.get("shell"))
        self.assertEqual(kw["env"]["WO_FROM"], "rework-notify")
        self.assertTrue(kw["timeout"] > 0)

    def test_text_is_under_300_chars(self):
        fr = FakeRun()
        rnr.say_sender(self.say, run=fr)("Cap", "x" * 900, "k")
        self.assertLess(len(fr.calls[0][0][2]), 300)

    def test_nonzero_exit_raises(self):
        with self.assertRaises(RuntimeError):
            rnr.say_sender(self.say, run=FakeRun(rc=1))("Cap", "t", "k")

    def test_failure_reason_has_first_200_chars_of_stderr(self):
        with self.assertRaises(RuntimeError) as c:
            rnr.say_sender(self.say, run=FakeRun(rc=3))("Cap", "t", "k")
        self.assertIn("boom", str(c.exception))
        self.assertLess(len(str(c.exception)), 240)

    def test_timeout_and_oserror_raise(self):
        for exc in (subprocess.TimeoutExpired("x", 1), OSError("gone")):
            with self.assertRaises(Exception):
                rnr.say_sender(self.say, run=FakeRun(exc=exc))("Cap", "t", "k")


class EntryTests(SayFile):
    def entry(self, env):
        seen, err = {}, io.StringIO()

        def fake_main(argv=None, sender=None, **kw):
            seen["sender"] = sender
            return 0
        with redirect_stderr(err):
            rc = rnr.entry(["--state-dir", tempfile.gettempdir()], env=env, main_fn=fake_main)
        return rc, seen["sender"], err.getvalue()

    def test_env_set_and_executable_injects_a_sender(self):
        rc, s, err = self.entry({"REWORK_NOTIFY_SAY_SH": self.say})
        self.assertEqual(rc, 0)
        self.assertTrue(callable(s))
        self.assertNotIn("NOT CHECKED", err)

    def test_unset_stays_dry_and_says_not_checked(self):
        rc, s, err = self.entry({})
        self.assertIsNone(s)
        self.assertIn("NOT CHECKED", err)

    def test_not_executable_or_missing_stays_dry(self):
        for p in (self.plain, self.say + ".nope", ""):
            rc, s, err = self.entry({"REWORK_NOTIFY_SAY_SH": p})
            self.assertIsNone(s)
            self.assertIn("NOT CHECKED", err)

    def test_entry_without_main_fn_runs_the_real_main(self):
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(rnr.entry(["--state-dir", d], env={"REWORK_NOTIFY_SAY_SH": self.say}), 0)
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))

    def test_script_run_as_main_does_not_crash(self):
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        env = {k: v for k, v in os.environ.items() if k != "BIFROST_HEARTBEATS"}
        env["REWORK_NOTIFY_SAY_SH"] = self.say
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "tools", "rework_notify_run.py"), "--state-dir", d], env=env, capture_output=True, text=True, timeout=60)
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("TypeError", r.stderr)
        self.assertIn("mode=dry outbox=absent", r.stdout)

    def test_no_baked_in_personal_path(self):
        src = open(os.path.join(HERE, "..", "..", "tools", "rework_notify_run.py")).read()
        self.assertNotIn("/Users/", src)


if __name__ == "__main__":
    unittest.main()
