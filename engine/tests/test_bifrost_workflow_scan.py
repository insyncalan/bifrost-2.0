"""Row 1874 (AP7): .github/workflows/bifrost-ci.yml has a job named Scan that
runs tools/ci_scan.py. The yml is read as text (no YAML library needed)."""
import os
import re
import unittest

YML = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "bifrost-ci.yml")


def _text():
    with open(YML, encoding="utf-8") as f:
        return f.read()


def _job_blocks(t):
    """-> {job id: its text}: the jobs are the 2-space keys under 'jobs:'."""
    body = t.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _scan_job(t):
    for jid, blk in _job_blocks(t).items():
        if re.search(r"(?m)^    name:\s*Scan\s*$", blk):
            return jid, blk
    return None, ""


class Workflow(unittest.TestCase):
    def test_bifrost_ci_has_a_scan_job_that_runs_ci_scan(self):
        t = _text()
        jid, blk = _scan_job(t)
        self.assertIsNotNone(jid, "no job named exactly Scan")
        self.assertIn("engine", _job_blocks(t))  # the existing job is still there
        self.assertIn("python3 tools/ci_scan.py", blk)
        self.assertIn("--repo .", blk)
        self.assertIn("--base", blk)
        self.assertIn("--head", blk)
        self.assertRegex(blk, r"fetch-depth:\s*0")  # the base must be in the clone
        self.assertNotIn("continue-on-error", blk)  # a refused scan fails the job
        self.assertNotIn("|| true", blk)
        self.assertNotRegex(blk.replace("    if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')\n", ""), r"(?m)^\s*(- )?if:|set \+e")   # row 2081 (WO-GRANT-2081b): the draft guard line is the only if: allowed
        self.assertNotIn("secrets.", blk)
        self.assertIn("pull_request", t)
        self.assertRegex(t, r"(?m)^    types: \[opened, synchronize, reopened, ready_for_review\]$")   # row 2081 (WO-GRANT-2081b): the push trigger is dropped on purpose

    def test_the_scan_job_does_not_widen_permissions(self):
        t = _text()
        jid, blk = _scan_job(t)
        self.assertIsNotNone(jid, "no job named exactly Scan")
        top = t.split("\njobs:\n", 1)[0]
        self.assertRegex(top, r"(?m)^permissions:\n  contents: read\n(?!  )")  # contents: read only
        self.assertNotRegex(blk, r"(?m)^    permissions:")  # no job-level override
        self.assertNotRegex(t, r"(?i):\s*write\b")
        self.assertNotIn("pull_request_target", t)
        self.assertNotIn("secrets.", t)


if __name__ == "__main__":
    unittest.main()
