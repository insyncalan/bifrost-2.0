"""W6-0: pins on .mergify.yml (check name is a CI job, label and squash, batch size 5). Plain line matching, no YAML library."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MERGIFY = (ROOT / ".mergify.yml").read_text().splitlines()


def values(key):
    """Every `key: value` or `- key = value` line of the Mergify file, value as written."""
    out = []
    for line in MERGIFY:
        m = re.match(r"^\s*(?:- )?%s\s*[:=]\s*(.+?)\s*$" % re.escape(key), line)
        if m:
            out.append(m.group(1))
    return out


def ci_job_names():
    names = set()
    for wf in (ROOT / ".github" / "workflows").glob("*.y*ml"):
        in_jobs = False
        for line in wf.read_text().splitlines():
            if re.match(r"^jobs:\s*$", line):
                in_jobs = True
            elif in_jobs and re.match(r"^\S", line):
                in_jobs = False
            elif in_jobs:
                m = re.match(r"^  ([\w-]+):\s*$", line) or re.match(r"^    name:\s*(.+?)\s*$", line)
                if m:
                    names.add(m.group(1))
    return names


class MergifyConfig(unittest.TestCase):
    def test_mergify_check_name_is_a_ci_job(self):
        checks = values("check-success")
        self.assertTrue(checks)
        self.assertEqual(set(checks), {"engine", "read-gate", "Scan"}, checks)   # review count replaced by the read gate and Scan (Alan 08-12)
        for c in set(checks):
            self.assertIn(c, ci_job_names(), c)

    def test_the_queue_uses_the_queue_label_and_squash(self):
        labels = values("label")
        self.assertEqual(len(labels), 2, labels)  # queue conditions and the pull_request rule
        self.assertEqual(set(labels), {"queue"})
        self.assertEqual(values("merge_method"), ["squash"])

    def test_the_batch_size_is_five(self):
        self.assertEqual(values("batch_size"), ["5"])
        self.assertEqual(values("batch_max_wait_time"), ["10 min"])


if __name__ == "__main__":
    unittest.main()
