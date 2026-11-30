"""WP3: tests_changed on clark's flat tests/ layout and on engine/tests, with a renamed file, a moved class, async, helper-only and manifest-only changes. Fictional repo."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import exit_check

G = ["git", "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com"]
A = "import unittest\n\n\nclass K(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"


def run(*a, cwd):
    return subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Layout(unittest.TestCase):
    def repo(self, root, before, after):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", d]))
        run("git", "init", "-q", cwd=d)
        for rel, txt in before.items():
            Path(d, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(d, rel).write_text(txt)
        run("git", "add", "-A", cwd=d)
        run(*G, "commit", "-q", "-m", "a", cwd=d)
        base = run("git", "rev-parse", "HEAD", cwd=d)
        for rel, txt in after.items():
            if txt is None:
                run("git", "rm", "-q", rel, cwd=d)
                continue
            Path(d, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(d, rel).write_text(txt)
        run("git", "add", "-A", cwd=d)
        run(*G, "commit", "-q", "-m", "b", cwd=d)
        return d, base, run("git", "rev-parse", "HEAD", cwd=d)

    def named(self, before, after):
        d, b, h = self.repo(None, before, after)
        return exit_check.tests_changed(d, b, h)

    def test_clark_flat_tests_folder_is_read(self):
        self.assertEqual(self.named({"tests/test_a.py": A}, {"tests/test_a.py": A.replace("(2, 2)", "(2, 3)[0:0] or None")}), ["tests/test_a.py::test_two"])

    def test_bifrost_engine_tests_still_gives_the_same_form(self):
        self.assertEqual(self.named({"engine/tests/test_a.py": A}, {"engine/tests/test_a.py": A + "\n    def test_three(self):\n        pass\n"}), ["tests/test_a.py::test_three"])

    def test_a_pure_rename_names_nothing_and_a_rename_with_an_edit_names_only_the_edit(self):
        self.assertEqual(self.named({"tests/test_a.py": A}, {"tests/test_a.py": None, "tests/test_b.py": A}), [])
        self.assertEqual(self.named({"tests/test_a.py": A}, {"tests/test_a.py": None, "tests/test_b.py": A.replace("(1, 1)", "(1, 1, 'x')")}), ["tests/test_b.py::test_one"])

    def test_async_tests_are_named(self):
        self.assertEqual(self.named({"tests/test_a.py": A}, {"tests/test_a.py": A + "\n\nclass J(unittest.IsolatedAsyncioTestCase):\n    async def test_wait(self):\n        pass\n"}), ["tests/test_a.py::test_wait"])

    def test_manifest_only_and_helper_only_change_name_nothing(self):
        self.assertEqual(self.named({"tests/core_manifest.txt": "a\n", "tests/test_a.py": "H = 1\n" + A}, {"tests/core_manifest.txt": "b\n", "tests/test_a.py": "H = 2\n" + A}), [])

    def test_a_class_moved_with_an_unchanged_body_is_not_named_but_a_collapsed_name_is_the_known_limit(self):
        moved = "import unittest\n\n\nclass Z(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"
        self.assertEqual(self.named({"tests/test_a.py": A}, {"tests/test_a.py": moved}), [])


if __name__ == "__main__":
    unittest.main()
