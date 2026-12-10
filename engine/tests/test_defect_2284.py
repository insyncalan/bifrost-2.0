"""Defect 2284: tools/exit_facts_run.py --apply with every ticket body unreadable must keep the old exit-bodies.json.
Fixtures only: temp folders, an injected runner and reader. No ~/wo/state, no network, no KV, no Dum-E."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_facts_run  # noqa: E402

OLD = '{"1": "old body"}'


def ok_run(argv, timeout, env):
    return 0, ""


def bad_reader(t):
    raise ValueError("unreadable")


def good_reader(t):
    return "Row body %s" % t


class Defect2284(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.gh = os.path.join(self.d, "gh")
        os.makedirs(self.gh)
        for n in ("2284", "2285"):
            with open(os.path.join(self.gh, "%s-aaaaaaaa.json" % n), "w") as f:
                f.write("{}")
        self.path = os.path.join(self.d, "exit-bodies.json")

    def old_file(self):
        with open(self.path, "w") as f:
            f.write(OLD)
        os.utime(self.path, (1000000000, 1000000000))

    def go(self, reader):
        lines = []
        args = ["--state-dir", self.d, "--runlog", os.path.join(self.d, "r.jsonl"), "--db", os.path.join(self.d, "l.db"),
                "--gh-facts-dir", self.gh, "--wo-dir", self.d, "--apply"]
        rc = exit_facts_run.main(args, run=ok_run, out=lines.append, read_body=reader)
        return rc, lines

    def test_all_unreadable_keeps_the_old_file(self):      # AP1
        self.old_file()
        before = os.stat(self.path)
        self.go(bad_reader)
        after = os.stat(self.path)
        with open(self.path) as f:
            self.assertEqual(f.read(), OLD)
        self.assertEqual(before.st_mtime_ns, after.st_mtime_ns)

    def test_all_unreadable_says_not_checked(self):      # AP2
        self.old_file()
        rc, lines = self.go(bad_reader)
        self.assertNotEqual(rc, 0)
        self.assertTrue(any(ln.startswith("NOT CHECKED:") and "no ticket body" in ln for ln in lines), lines)

    def test_one_readable_body_still_writes(self):      # AP3
        self.old_file()

        def one(t):
            if t == "2285":
                raise ValueError("unreadable")
            return "Row body %s" % t
        self.go(one)
        with open(self.path) as f:
            self.assertEqual(json.load(f)["bodies"], {"2284": "Row body 2284"})

    def test_no_old_file_and_none_readable_writes_nothing(self):      # AP4
        self.go(bad_reader)
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_no_temp_file_is_left_behind(self):      # AP5
        # refused write: nothing read, no temp file
        self.old_file()
        self.go(bad_reader)
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        # failed write: the final replace raises, our temp file is removed and the old file stays
        real = exit_facts_run.os.replace

        def boom(src, dst):
            raise OSError("replace refused")
        exit_facts_run.os.replace = boom
        try:
            self.go(good_reader)
        finally:
            exit_facts_run.os.replace = real
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        with open(self.path) as f:
            self.assertEqual(f.read(), OLD)


if __name__ == "__main__":
    unittest.main()
