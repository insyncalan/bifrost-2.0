"""P12 D6b: `python3 release/nightly_handover.py shard-times [--run-id N] [--repo code] [--send]`. Fake request only; NO real Dum-E request is sent.
Run: cd engine && python3 -W ignore -m unittest tests.test_p12_shard_times_cli"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("release", "tower", ""):
    sys.path.insert(0, str(ROOT / sub) if sub else str(ROOT))
import nightly_handover as nh  # noqa: E402
from tests.test_p12_nightly_handover import BRANCH, RUN, TIMES, Fake  # noqa: E402


def cli(argv, request=None, read_file=lambda p: TIMES, write_file=lambda p, t: None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = nh.main(argv, request=request, read_file=read_file, write_file=write_file)
    return code, out.getvalue(), err.getvalue()


class ShardTimesCli(unittest.TestCase):
    def test_1_dry_is_the_default_sends_nothing_and_prints_run_id_and_branch(self):
        f = Fake()
        code, out, _ = cli(["shard-times", "--run-id", str(RUN), "--repo", "code"], request=f)
        self.assertEqual((code, f.calls), (0, []))
        self.assertIn(str(RUN), out)
        self.assertIn(BRANCH, out)

    def test_2_send_runs_shard_times_pr_one_line_exit_0_on_a_pr_or_noop_1_on_a_failed_step(self):
        f = Fake()
        code, out, _ = cli(["shard-times", "--send", "--repo", "code"], request=f)
        self.assertEqual((code, len(out.strip().splitlines())), (0, 1))
        self.assertIn("pr.create", f.ops())
        self.assertIn("#42", out)
        f = Fake(prs=[{"number": 40, "title": BRANCH + ": refresh", "state": "closed"}])
        self.assertEqual(cli(["shard-times", "--send"], request=f)[0], 0)
        f = Fake(fail={"git.commit.files": ("failed", "boom")})
        code, out, err = cli(["shard-times", "--send"], request=f)
        self.assertEqual(code, 1)
        self.assertIn("boom", out + err)
        self.assertNotIn("pr.create", f.ops())

    def test_3_no_run_id_found_or_unreadable_input_is_exit_2_not_checked_and_nothing_sent(self):
        code, _, err = cli(["shard-times"], request=Fake())
        self.assertEqual(code, 2)
        self.assertIn("not checked", err)
        f = Fake(runs=[])
        code, _, err = cli(["shard-times", "--send"], request=f)
        self.assertEqual((code, "not checked" in err, f.ops()), (2, True, ["run.list"]))

        def unreadable(path):
            raise OSError("no such file")
        f = Fake()
        code, _, err = cli(["shard-times", "--send"], request=f, read_file=unreadable)
        self.assertEqual((code, "not checked" in err), (2, True))
        self.assertNotIn("pr.create", f.ops())

    def test_4_a_non_utf8_shard_times_file_is_exit_2_not_checked_and_nothing_is_sent_after_the_read(self):
        def undecodable(path):
            return b"\xff\xfe".decode("utf-8")
        f = Fake()
        code, _, err = cli(["shard-times", "--send"], request=f, read_file=undecodable)
        self.assertEqual((code, "not checked" in err), (2, True))
        for op in ("pr.search", "commit.get", "git.commit.files", "pr.create"):
            self.assertNotIn(op, f.ops())

    def test_5_a_garbled_shard_times_file_is_not_run_exit_2_and_nothing_is_written_or_committed(self):
        for text in ("garbage no numbers", "# only a comment\n", "test_a.py twelve\n", "test_a.py\n", "12.5 test_a.py\n"):
            f, wrote = Fake(), []
            code, out, err = cli(["shard-times", "--send"], request=f, read_file=lambda p, t=text: t, write_file=lambda p, t: wrote.append(p))
            self.assertEqual((code, "not checked" in err, wrote), (2, True, []), text)
            for op in ("pr.search", "commit.get", "git.commit.files", "pr.create"):
                self.assertNotIn(op, f.ops(), text)
        f = Fake()
        code, _, _ = cli(["shard-times", "--send"], request=f, read_file=lambda p: "# c\ngarbage line\ntest_a.py 12.5\n")
        self.assertEqual(code, 0)
        self.assertIn("git.commit.files", f.ops())


if __name__ == "__main__":
    unittest.main()
