"""P12 D6b: `python3 release/nightly_handover.py shard-times [--run-id N] [--repo code] [--send]`. Fake request only; NO real Dum-E request is sent.
Run: cd engine && python3 -W ignore -m unittest tests.test_p12_shard_times_cli"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.assertNotIn("git.commit.files", f.ops())
        self.assertNotIn("pr.create", f.ops())

    def test_5_a_garbled_shard_times_file_is_not_run_exit_2_and_nothing_is_written_or_committed(self):
        for text in ("garbage no numbers", "# only a comment\n", "test_a.py twelve\n", "test_a.py\n", "12.5 test_a.py\n"):
            f, wrote = Fake(), []
            code, out, err = cli(["shard-times", "--send"], request=f, read_file=lambda p, t=text: t, write_file=lambda p, t: wrote.append(p))
            self.assertEqual((code, "not checked" in err, wrote), (2, True, []), text)
            for op in ("pr.search", "commit.get", "git.commit.files", "pr.create"):
                self.assertNotIn(op, f.ops(), text)
            self.assertEqual(f.ops(), ["run.list", "run.artifact.download"], text)   # every other op of the fake (and so every commit and pull request) is absent
        f = Fake()
        code, _, _ = cli(["shard-times", "--send"], request=f, read_file=lambda p: "# c\ngarbage line\ntest_a.py 12.5\n")
        self.assertEqual(code, 0)
        self.assertIn("git.commit.files", f.ops())


def real_file_cli(raw, send=True):
    """nh.main with the DEFAULT read_file and write_file (the strict utf-8 `_read` runs for real): the bytes `raw` are put at <root>/<run id>/shard_times.txt, the place
    shard_times_pr reads after run.artifact.download. `root` is a default argument of shard_times_pr, so it is pointed at a temp folder for the call only.
    Returns (code, stderr, Fake, the folder of the run, the temp root)."""
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / str(RUN)).mkdir()
    (root / str(RUN) / "shard_times.txt").write_bytes(raw)
    defaults = list(nh.shard_times_pr.__defaults__)
    defaults[4] = str(root)                      # (read_file, write_file, repo, by, root, workflow, artifact)
    f, out, err = Fake(), io.StringIO(), io.StringIO()
    with mock.patch.object(nh.shard_times_pr, "__defaults__", tuple(defaults)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = nh.main(["shard-times", "--send"], request=f)
    return code, err.getvalue(), f, root / str(RUN), tmp


class ShardTimesRealRead(unittest.TestCase):
    """The strict decode of `_read` runs for real on a real file; the injected request is only the Fake."""

    def _refused(self, raw):
        code, err, f, run_dir, tmp = real_file_cli(raw)
        self.addCleanup(tmp.cleanup)
        self.assertEqual((code, "not checked" in err), (2, True), raw)
        self.assertEqual(f.ops(), ["run.list", "run.artifact.download"], raw)
        self.assertNotIn("git.commit.files", f.ops())
        self.assertNotIn("pr.create", f.ops())
        self.assertFalse((run_dir / "commit-message.txt").exists(), raw)

    def test_1_real_non_utf8_bytes_are_exit_2_not_checked_nothing_committed_no_message_file(self):
        for raw in (b"\xff\xfe", b"\xc3\x28", b"a.py 1.5\n" + b"\xff", b"a.py 1.5\n\xc3\x28\nb.py 2\n"):
            self._refused(raw)

    def test_2_a_line_that_is_not_a_time_line_is_exit_2_nothing_sent_when_it_is_the_only_line(self):
        for line in ("5x", "1.2.3", ".", "#x 5", "a.py 5x", "a.py 1.2.3", "a.py .", "a.py 5.", "a.py .5", "a.py 5 6", "a.py -5"):
            self._refused((line + "\n").encode())

    def test_3_a_valid_file_through_the_real_read_is_committed(self):
        code, err, f, run_dir, tmp = real_file_cli(b"a.py 1.5\n")
        self.addCleanup(tmp.cleanup)
        self.assertEqual(code, 0, err)
        self.assertIn("git.commit.files", f.ops())
        self.assertIn("pr.create", f.ops())

    def _accepted(self, raw):
        code, err, f, run_dir, tmp = real_file_cli(raw)
        self.addCleanup(tmp.cleanup)
        self.assertEqual(code, 0, err)
        self.assertIn("git.commit.files", f.ops())
        self.assertIn("pr.create", f.ops())

    def test_4_utf8_bom_with_valid_lines_is_accepted_by_design(self):
        """By design of the consumer rule (dev/run_tests.py shard_weights skips junk lines): the BOM stays in the first name and the file is committed.
        The hand-over reads the file once to check it and the gateway re-reads it by path to commit it (check-then-use, module docstring LIMIT)."""
        self._accepted(b"\xef\xbb\xbfa.py 1.5\nb.py 2\n")
        self._accepted(b"\xef\xbb\xbf#x 5\n")   # the BOM stays in the name, so this first line does not start with # and counts; a BOM-stripping read would skip it

    def test_5_a_nul_inside_a_valid_file_is_accepted_by_design(self):
        """By design of the consumer rule (dev/run_tests.py shard_weights skips junk lines); the gateway re-reads the file by path (check-then-use, module docstring LIMIT)."""
        self._accepted(b"a.py 1.5\nb\x00.py 2\n")

    def test_6_a_path_like_name_is_accepted_by_design(self):
        """By design of the consumer rule (dev/run_tests.py shard_weights splits at the first space and does not check the name); the gateway re-reads the file by path (check-then-use, module docstring LIMIT)."""
        self._accepted(b"../x.py 1.5\n")

    def test_7_one_valid_line_with_garbage_lines_is_accepted_by_design(self):
        """By design of the consumer rule (dev/run_tests.py shard_weights skips junk lines, one time line is enough); the gateway re-reads the file by path (check-then-use, module docstring LIMIT)."""
        self._accepted(b"garbage\n# c\n12.5 test_a.py\na.py 1.5\nb.py twelve\n")


if __name__ == "__main__":
    unittest.main()
