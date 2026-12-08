"""Row 2058 (AP1, AP2): .github/CODEOWNERS owns /engine/bifrost/, and the check name Mergify waits for is a job of the CI workflow.
Reads three files of the checkout only; no network, no token, no GitHub setting (AP3 to AP6 are repo settings Jarvis reads, not tested here)."""
import os
import re
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class Owners(unittest.TestCase):
    def test_engine_bifrost_is_owned(self):
        lines = [ln.split() for ln in read(".github", "CODEOWNERS").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        got = [ln for ln in lines if ln[0] == "/engine/bifrost/"]
        self.assertEqual(got, [["/engine/bifrost/", "@insyncalan"]])      # 1 path, 1 owner, written once

    def test_the_owned_path_is_a_real_folder_and_the_older_lines_stay(self):
        self.assertTrue(os.path.isdir(os.path.join(ROOT, "engine", "bifrost")))
        paths = [ln.split()[0] for ln in read(".github", "CODEOWNERS").splitlines() if ln.strip()]
        for p in ("/.github/", "/.mergify.yml", "/tools/", "/engine/run_tests.py", "/engine/tests/"):
            self.assertIn(p, paths)


class Names(unittest.TestCase):
    def test_mergify_check_is_a_ci_job(self):
        mergify = read(".mergify.yml")
        names = set(re.findall(r"(?m)^\s*-\s*check-success\s*=\s*(\S+)\s*$", mergify))
        self.assertEqual(names, {"engine", "read-gate", "Scan"})      # engine in the queue, merge and rule conditions; read-gate and Scan replace the review count (Alan 08-12)
        ci = read(".github", "workflows", "bifrost-ci.yml")
        jobs = re.search(r"(?m)^jobs:\s*\n((?:[ \t]+.*\n|\s*\n)*)", ci).group(1)
        ids = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", jobs)
        self.assertEqual(ids.count("engine"), 1, ids)


if __name__ == "__main__":
    unittest.main()
