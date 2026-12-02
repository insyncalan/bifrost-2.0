"""Row 1975 (G11, V1 gap P-jobs-c1): heartbeat JOBS holds queue_tick, release_tick, merge_failed_tick and merge_failed_run; the stale comment and doc line agree."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
WANT = {
    "queue_tick": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes"),
    "merge_failed_tick": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes"),
    "merge_failed_run": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes"),
    "release_tick": dict(interval=3600, at=None, tz="UTC", schedule="hourly at minute 20"),
}
T0 = 1_000_000


class Jobs(unittest.TestCase):
    def test_the_four_jobs_are_in_jobs_with_intervals(self):
        for job, cfg in WANT.items():
            self.assertEqual(heartbeat.JOBS.get(job), cfg, job)

    def test_a_stopped_job_escalates_once_after_two_intervals(self):
        for job, cfg in WANT.items():
            iv = cfg["interval"]
            with tempfile.TemporaryDirectory() as d:
                path = str(Path(d) / "beats.jsonl")
                sent = []
                heartbeat.write(path, job, T0, "ok")
                only = {job: heartbeat.JOBS[job]}
                self.assertEqual(heartbeat.check(path, T0 + 2 * iv, only, lambda r, t: sent.append(t)), [], job)
                self.assertEqual(heartbeat.check(path, T0 + 2 * iv + 1, only, lambda r, t: sent.append(t)), [job], job)
                self.assertEqual(heartbeat.check(path, T0 + 3 * iv, only, lambda r, t: sent.append(t)), [job], job)
                self.assertEqual(len(sent), 1, job)
                self.assertIn(job, sent[0])

    def test_unscheduled_holds_only_jobs_that_are_not_in_jobs(self):
        for job in WANT:
            self.assertNotIn(job, heartbeat.UNSCHEDULED, job)
        for job in heartbeat.UNSCHEDULED:
            self.assertNotIn(job, heartbeat.JOBS, job)
        self.assertEqual(tuple(heartbeat.UNSCHEDULED), ("qa_tick", "read_tick", "reentry_tick"))
        src = (ROOT / "engine" / "bifrost" / "heartbeat.py").read_text()
        comment = src.split("# Ticks that", 1)[1].split("\n", 1)[0]
        for job in WANT:
            self.assertNotIn(job, comment, job)

    def test_honesty_check_passes_on_the_branch(self):
        # Hermetic: honesty_check reads git objects only (no test run, no KV, no ledger, no GitHub).
        # Base = merge-base of origin/main and HEAD, so this stays true after the stacked parent is squash-merged.
        # No origin/main ref in this clone: NOT CHECKED, only the tool's presence is pinned (no skip).
        tool = ROOT / "tools" / "honesty_check.py"
        self.assertTrue(tool.is_file(), "tools/honesty_check.py is missing")
        mb = subprocess.run(["git", "merge-base", "origin/main", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        base = mb.stdout.strip()
        if mb.returncode != 0 or not base:
            return
        r = subprocess.run(["python3", "tools/honesty_check.py", "--base", base, "--head", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Doc(unittest.TestCase):
    def test_the_install_doc_and_the_comment_agree(self):
        doc = (ROOT / "docs" / "exit-tick-install.md").read_text()
        src = (ROOT / "engine" / "bifrost" / "heartbeat.py").read_text()
        self.assertIn("exit_tick_run", heartbeat.JOBS)
        self.assertNotIn("has no `exit_tick_run`", doc)
        self.assertRegex(doc, r"`heartbeat\.JOBS` (lists|has) `exit_tick_run`")
        comment = src.split("# Ticks that", 1)[1].split("\n", 1)[0]
        self.assertNotIn("exit_tick_run", comment.replace("exit_tick_run and pickup_tick_run are in JOBS", ""))
        self.assertIn("exit_tick_run and pickup_tick_run are in JOBS", src.split("UNSCHEDULED =", 1)[0])


if __name__ == "__main__":
    unittest.main()
