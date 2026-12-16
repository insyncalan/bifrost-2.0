"""Row 2318 follow-up: tools/honesty_check.py holds ONE named waiver, for the retired scope test
engine/tests/test_defect_2166.py::Closed.test_the_fix_touches_only_sweep_tick_closed (clark-plan #2318 ruling 16:05).
It waives check 1 (no test deleted) for that test and that test's own asserts in check 3. Nothing else.
Fixtures are temp git repos; no network."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "honesty_check.py")
SPEC = importlib.util.spec_from_file_location("honesty_check_under_test", TOOL)
HC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HC)

FILE = "engine/tests/test_defect_2166.py"
NAMED = "test_the_fix_touches_only_sweep_tick_closed"


def src(*tests):
    """tests: (name, number of asserts). One class Closed."""
    out = "import unittest\n\n\nclass Closed(unittest.TestCase):\n"
    for name, n in tests:
        out += "    def %s(self):\n" % name + "".join("        self.assertTrue(%d)\n" % i for i in range(n or 0)) + ("        pass\n" if not n else "") + "\n"
    return out


BASE = {FILE: src(("test_keep", 2), (NAMED, 3)), "engine/tests/test_other.py": src(("test_o", 2), (NAMED, 1))}


def git(repo, *a):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True)


def run(head_files):
    with tempfile.TemporaryDirectory() as repo:
        git(repo, "init", "-q", "-b", "main")
        for rel, text in BASE.items():
            os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
            open(os.path.join(repo, rel), "w").write(text)
        git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
        git(repo, "checkout", "-qb", "pr")
        for rel, text in head_files.items():
            open(os.path.join(repo, rel), "w").write(text)
        git(repo, "commit", "-qam", "change")
        r = subprocess.run([sys.executable, TOOL, "--repo", repo, "--base", "main", "--head", "pr"], capture_output=True, text=True)
        return r.returncode, r.stdout


class Waiver2318(unittest.TestCase):
    def test_1_the_named_test_removed_with_its_asserts_passes(self):
        code, out = run({FILE: src(("test_keep", 2))})
        self.assertEqual(code, 0, out)
        self.assertIn("no test deleted: pass", out)
        self.assertIn("assert count not lower: pass", out)

    def test_2_a_different_test_in_the_same_file_removed_still_fails(self):
        code, out = run({FILE: src((NAMED, 3))})
        self.assertEqual(code, 1, out)
        self.assertIn("%s: Closed.test_keep" % FILE, out)

    def test_3_the_same_test_name_in_another_file_removed_still_fails(self):
        code, out = run({"engine/tests/test_other.py": src(("test_o", 2))})
        self.assertEqual(code, 1, out)
        self.assertIn("engine/tests/test_other.py: Closed.%s" % NAMED, out)
        self.assertIn("assert count not lower: FAIL", out)

    def test_4_the_named_test_removed_and_one_more_assert_lost_still_fails_check_3(self):
        code, out = run({FILE: src(("test_keep", 1))})
        self.assertEqual(code, 1, out)
        self.assertIn("no test deleted: pass", out)
        self.assertIn("assert count not lower: FAIL", out)
        self.assertIn("%s: 5 -> 1" % FILE, out)

    def test_5_the_waiver_is_exact(self):
        for name in (NAMED + "_x", "x" + NAMED, NAMED[:-3], NAMED.upper()):
            self.assertNotIn((FILE, "Closed." + name), HC.WAIVERS)
        for path in ("engine/tests/sub/test_defect_2166.py", "tools/test_defect_2166.py", "engine/tests/test_defect_2166.pyc", "test_defect_2166.py"):
            self.assertNotIn((path, "Closed." + NAMED), HC.WAIVERS)
        # behaviour: a test named like the waived one plus a suffix is not waived
        base = dict(BASE)
        BASE[FILE] = src(("test_keep", 2), (NAMED + "_x", 3))
        try:
            code, out = run({FILE: src(("test_keep", 2))})
        finally:
            BASE.update(base)
        self.assertEqual(code, 1, out)
        self.assertIn("Closed.%s_x" % NAMED, out)
        # behaviour: the right name in a file at another path is not waived
        base = dict(BASE)
        BASE["engine/tests/sub_test_defect_2166.py"] = src(("test_keep", 2), (NAMED, 3))
        try:
            code, out = run({"engine/tests/sub_test_defect_2166.py": src(("test_keep", 2))})
        finally:
            BASE.clear(); BASE.update(base)
        self.assertEqual(code, 1, out)

    def test_6_one_entry_with_the_citation(self):
        self.assertEqual(len(HC.WAIVERS), 82)      # row 2358a: 1 (2318) + the 81 named waivers of the removed SQLite-only tests (was 1)
        self.assertEqual(HC.WAIVERS[(FILE, "Closed." + NAMED)], "clark-plan #2318 ruling 16:05")
        rest = {k: v for k, v in HC.WAIVERS.items() if k != (FILE, "Closed." + NAMED)}
        self.assertEqual(set(rest.values()), {"clark-plan #2358 Q4 ruling"})
        self.assertEqual(len(rest), 81)
        self.assertTrue(all(f.startswith("engine/tests/test_") and t.count(".") == 1 for f, t in rest), "one exact file and Class.test_x each, no pattern")


if __name__ == "__main__":
    unittest.main()
