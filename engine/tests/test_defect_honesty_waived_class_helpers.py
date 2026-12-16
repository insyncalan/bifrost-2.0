"""Row 2366 (follow-up of row 2358a): tools/honesty_check.py CLASS_WAIVERS = exact (file, class) keys; a class named there that is gone at the head gives
back the asserts it held at the base (check 3, assert count not lower). An unnamed class, or the same name in another file, gets nothing back; checks 1 and 2 are unchanged. The two dead helper classes row 2358a kept
for the count are gone. Fixtures are temp git repos; WAIVERS is patched in the loaded module; no network."""
import ast
import importlib.util
import os
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "tools", "honesty_check.py")
SPEC = importlib.util.spec_from_file_location("honesty_check_2366", TOOL)
HC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HC)

F = "engine/tests/test_sub_2366.py"


def cls(name, helper=0, **tests):
    """One class: a helper method with `helper` asserts and one test per keyword with that many asserts."""
    out = "class %s(unittest.TestCase):\n" % name
    if helper:
        out += "    def helper(self):\n" + "".join("        self.assertTrue(%d)\n" % i for i in range(helper)) + "\n"
    for t, n in tests.items():
        out += "    def %s(self):\n" % t + "".join("        self.assertTrue(%d)\n" % i for i in range(n)) + "        pass\n\n"
    return out


def mod(*classes):
    return "import unittest\n\n\n" + "\n\n".join(classes) + "\n"


def run(base_src, head_src, waived=(), classes=()):
    with tempfile.TemporaryDirectory() as repo:
        def git(*a):
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        os.makedirs(os.path.join(repo, "engine/tests"))
        open(os.path.join(repo, F), "w").write(base_src)
        git("add", "-A"); git("commit", "-qm", "base")
        git("checkout", "-qb", "pr")
        open(os.path.join(repo, F), "w").write(head_src)
        git("commit", "-qam", "change")
        with mock.patch.dict(HC.WAIVERS, {(F, n): "t" for n in waived}, clear=True), mock.patch.dict(HC.CLASS_WAIVERS, {(f, c): "t" for f, c in classes}, clear=True):
            return HC.check(repo, "main", "pr")


KEEP = cls("Keep", test_k=2)


HELPERS = "class Helpers:\n    def h(self):\n        assert 1\n        assert 2\n        assert 3\n\n"


class NamedClassWaivers(unittest.TestCase):
    def test_a_named_class_that_is_gone_gives_its_asserts_back(self):      # AP1
        r = run(mod(HELPERS, KEEP), mod(KEEP), classes=((F, "Helpers"),))
        self.assertEqual((r["deleted"], r["asserts"], r["ok"]), ([], [], True), r)

    def test_an_unnamed_class_gets_nothing_back(self):      # AP2
        r = run(mod(HELPERS, KEEP), mod(KEEP))
        self.assertEqual(len(r["asserts"]), 1, r)

    def test_a_named_class_gives_back_only_its_own_asserts_in_its_own_file(self):      # AP3
        other = "class Other:\n    def h(self):\n        assert 1\n        assert 2\n\n"
        r = run(mod(HELPERS, other, KEEP), mod(KEEP), classes=((F, "Helpers"),))      # Other is not named: its 2 asserts are lost and not given back
        self.assertEqual(len(r["asserts"]), 1, r)
        r = run(mod(HELPERS, KEEP), mod(KEEP), classes=(("engine/tests/test_other_file.py", "Helpers"),))      # the same class name named in ANOTHER file gives nothing
        self.assertEqual(len(r["asserts"]), 1, r)
        r = run(mod(HELPERS, KEEP), mod(HELPERS, KEEP) + "# touched\n", classes=((F, "Helpers"),))      # a named class that is still there: nothing lost, nothing to give
        self.assertEqual(r["asserts"], [], r)

    def test_checks_1_and_2_are_unchanged(self):      # AP4: a pin, passes before and after
        r = run(mod(cls("Gone", helper=3, test_a=2), KEEP), mod(KEEP))
        self.assertEqual(r["deleted"], [F + ": Gone.test_a"], r)
        skipped = "import unittest\n\n\nclass Keep(unittest.TestCase):\n    @unittest.skip('x')\n    def test_k(self):\n        self.assertTrue(0)\n        self.assertTrue(1)\n"
        r = run(mod(KEEP), skipped)
        self.assertEqual(len(r["skips"]), 1, r)

    def test_the_two_dead_helper_classes_are_gone(self):      # AP5
        for rel, name, count in (("test_entry_check_unread_dependency.py", "FactsHelpers", 14), ("test_entry_facts_queue_rows.py", "QueueRowsHelpers", 13)):
            src = open(os.path.join(HERE, rel)).read()
            self.assertNotIn(name, [n.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ClassDef)], rel)
            self.assertEqual(HC.asserts_in(src), count, rel)      # the count of the file without the helper class (1352 body: 21 -> 14 and 32 -> 13)


if __name__ == "__main__":
    unittest.main()
