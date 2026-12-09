"""Row 2128 part 2: build_results --head-source wires the live head source of row 2143 (Dum-E commit.get, read only) as the head_reader. Fake Dum-E reader only: no live KV, GitHub or Dum-E."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import HEAD, SINCE, GOOD  # noqa: E402
from test_defect_2128 import branch_row  # noqa: E402
import build_results  # noqa: E402
import head_source as live  # noqa: E402

TOOLS = os.path.join(HERE, "..", "..", "tools")


def fake_dume(shas, calls):
    def read(repo, branch):
        calls.append((repo, branch))
        sha = shas.get(branch)
        return {"status": "done", "detail": {"sha": sha}} if sha else {"status": "error", "detail": {}}
    return read


class Part2(n3a.Base):
    def run_with(self, argv_extra, rows, shas, calls):
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + argv_extra
        self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")      # row 2288: a run folder must exist on the head, else NOT CHECKED
        lines = []
        hr = build_results.live_head_reader(source=fake_dume(shas, calls)) if "--head-source" in argv_extra else None
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=hr)
        return rc, lines

    def test_build_results_uses_the_live_head_source(self):
        calls = []
        rc, lines = self.run_with(self.write_args() + ["--head-source"], {"10": branch_row()}, {"row-10": HEAD}, calls)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(calls, [("insyncalan/bifrost-2.0", "row-10")])
        self.assertEqual(self.made()["10"]["branch"], "row-10")

    def test_without_the_flag_a_branch_only_row_is_still_not_checked(self):
        calls = []
        rc, lines = self.run_with([], {"10": branch_row()}, {"row-10": HEAD}, calls)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(calls, [])

    def test_a_branch_the_source_cannot_read_is_not_checked_for_that_row_only(self):
        calls = []
        rows = {"10": branch_row(), "11": branch_row()}
        rc, lines = self.run_with(self.write_args() + ["--head-source"], rows, {"row-10": HEAD}, calls)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(sorted(self.made()), ["10"])
        nc = [l for l in lines if l.startswith("NOT CHECKED: ticket 11:")]
        self.assertEqual(len(nc), 1, lines)
        self.assertIn("branch head not read", nc[0])

    def test_no_dume_on_the_box_is_not_checked_never_a_sha(self):
        rd = live.live_reader(wo=self.dir)      # no dume_cli.py there
        with self.assertRaises(build_results.HeadNotRead):      # R4: was assertIsNone, row 2288 raises with the reason
            build_results.live_head_reader(source=rd)("10", {})

    def test_cli_branch_builds_the_live_reader_from_head_source_and_repo(self):
        from unittest import mock
        calls = []
        rd = fake_dume({"row-10": HEAD}, calls)
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args() + ["--head-source", "--repo", "x/y"]
        self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")
        lines = []
        with mock.patch.object(live, "live_reader", return_value=rd):
            rc = build_results.main(argv, reader=lambda: ({"10": branch_row()}, []), clock=lambda: SINCE + 10, out=lines.append)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(calls, [("x/y", "row-10")])

    def test_repo_replaces_the_reader_the_cron_entry_prewires(self):
        from unittest import mock
        calls = []
        rd = fake_dume({"row-10": HEAD}, calls)
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args() + ["--repo", "x/y"]
        self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")
        lines = []
        with mock.patch.object(live, "live_reader", return_value=rd):
            prewired = build_results.live_head_reader()      # what the __main__ block passes in (row 2288): the default repo
            rc = build_results.main(argv, reader=lambda: ({"10": branch_row()}, []), head_reader=prewired, clock=lambda: SINCE + 10, out=lines.append)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(calls, [("x/y", "row-10")])

    def test_dry_sweep_script_refuses_one_folder_for_scratch_and_state_and_a_step_that_did_not_run_is_exit_1(self):
        import tempfile
        path = os.path.join(TOOLS, "dry_sweep_log.sh")
        with tempfile.TemporaryDirectory() as d:
            for n, c in (("sweep-events.json", "[]"), ("bodies.json", "{}")):
                with open(os.path.join(d, n), "w") as f:
                    f.write(c)
            same = subprocess.run(["sh", path, d, d], capture_output=True, text=True)
            self.assertEqual(same.returncode, 2)
            self.assertEqual(sorted(os.listdir(d)), ["bodies.json", "sweep-events.json"])      # nothing made in the state folder
            scratch = os.path.join(d, "scratch")
            r = subprocess.run(["sh", path, scratch, d], capture_output=True, text=True, env={**os.environ, "PYTHON": os.path.join(d, "no-such-python")})
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("build_results rc=127", r.stdout)

    def test_print_cron_carries_head_source_only_when_asked(self):
        base = ["--print-cron", "--state-dir", "/s"]
        a, b = [], []
        build_results.main(base, out=a.append)
        build_results.main(base + ["--head-source"], out=b.append)
        self.assertNotIn("--head-source", a[1])
        self.assertTrue(b[1].endswith("--head-source >> /s/logs/build-results.out 2>&1"), b)
        self.assertNotIn("--write", b[1])

    def test_dry_sweep_script_exists_writes_only_to_scratch_and_applies_nothing(self):
        path = os.path.join(TOOLS, "dry_sweep_log.sh")
        with open(path) as f:
            text = f.read()
        for want in ("--head-source", "build_progress_tick.py", "--results"):
            self.assertIn(want, text)
        for bad in ("--apply", "--switch", "crontab"):
            self.assertNotIn(bad, text)
        self.assertEqual(subprocess.run(["sh", path], capture_output=True).returncode, 2)      # usage, nothing run

    def test_dry_sweep_script_runs_both_steps_logs_not_checked_and_stays_in_scratch(self):
        import tempfile
        path = os.path.join(TOOLS, "dry_sweep_log.sh")
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "state")
            scratch = os.path.join(d, "scratch")
            os.makedirs(state)
            for n, c in (("sweep-events.json", "[]"), ("bodies.json", "{}")):
                with open(os.path.join(state, n), "w") as f:
                    f.write(c)
            before = sorted(os.listdir(state))
            r = subprocess.run(["sh", path, scratch, state], capture_output=True, text=True, env={**os.environ, "BIFROST_HEARTBEATS": ""})
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(scratch, "dry-sweep.log")) as f:
                log = f.read()
            self.assertEqual(log, r.stdout)
            for want in ("== build_results --head-source", "build_results rc=", "== build_progress_tick --results", "build_progress_tick rc="):
                self.assertIn(want, log)
            self.assertNotIn("BUILD_STOPPED applied", log)
            self.assertEqual(sorted(os.listdir(state)), before)      # state dir read only


if __name__ == "__main__":
    unittest.main()
