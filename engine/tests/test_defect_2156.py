"""Row 2156: branch_head reads the row's OWN branch, never another. A stub reader stands in for Dum-E; nothing real is read."""
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import entry_check as ec, head_source as hs  # noqa: E402

SHA = "ab12" * 10
REPO = "insyncalan/bifrost-2.0"


def facts(branch):
    return {"ticket": "12", "branch": branch}


class Defect2156(unittest.TestCase):
    def test_a_branch_that_is_not_row_ticket_is_not_checked(self):
        for x in ("feature/other", "row-99", "main", "..", "-x", "a b", "x" * 100000):
            calls = []

            def runner(repo, branch):
                calls.append(branch)
                return {"status": "done", "detail": {"ref": branch, "sha": SHA}}
            r = ec.entry_check(facts(x), head_reader=hs.as_head_reader(runner, REPO))
            bh = [b for b in r["failing"] if b["check"] == "branch_head"]
            with self.subTest(branch=x[:20]):
                self.assertEqual(len(bh), 1)
                self.assertTrue(bh[0]["why"].startswith("not checked"), bh)
                self.assertEqual(calls, [])
                self.assertNotEqual(r["head"], SHA)

    def test_the_row_own_branch_is_still_read(self):
        calls = []

        def runner(repo, branch):
            calls.append(branch)
            return {"status": "done", "detail": {"ref": branch, "sha": SHA}}
        self.assertEqual(hs.as_head_reader(runner, REPO)("12", {"ticket": "12", "branch": "row-12"}), SHA)
        self.assertEqual(hs.as_head_reader(runner, REPO)("12", {"ticket": "12"}), SHA)
        self.assertEqual(calls, ["row-12", "row-12"])

    def test_read_head_checks_the_echoed_branch(self):
        for d in ({"ref": "main", "sha": SHA}, {"ref": "row-12", "branch": "other", "sha": SHA}):
            r = hs.read_head("12", lambda repo, b, d=d: {"status": "done", "detail": d}, REPO)
            with self.subTest(detail=d):
                self.assertIsNone(r["sha"])
                self.assertTrue(r["note"].startswith("NOT CHECKED: "), r)
        ok = hs.read_head("12", lambda repo, b: {"status": "done", "detail": {"ref": "row-12", "branch": "row-12", "sha": SHA}}, REPO)
        self.assertEqual(ok["sha"], SHA)

    def test_the_head_cache_key_carries_the_clock(self):
        keys = []

        def client(op, repo, branch, payload, requester, key, wait=0):
            keys.append(key)
            return {"status": "done", "detail": {"ref": branch, "sha": SHA}}
        rd = hs.dume_reader(client)
        with mock.patch("time.time_ns", side_effect=[1000000, 2000000]):
            rd(REPO, "row-12")
            rd(REPO, "row-12")
        self.assertEqual(len(set(keys)), 2, keys)
        self.assertIn(":1000:", keys[0])
        self.assertIn(":2000:", keys[1])

    def test_an_interrupt_escapes_entry_check_by_design(self):
        for exc in (SystemExit, KeyboardInterrupt):
            def rd(ticket, row=None, exc=exc):
                raise exc()
            with self.subTest(exc=exc.__name__):
                with self.assertRaises(exc):
                    ec.entry_check(facts("row-12"), head_reader=rd)
        src = open(os.path.join(ROOT, "engine", "bifrost", "entry_check.py"), encoding="utf-8").read()
        self.assertIn("an interrupt must stop the run", src)

    def test_the_fix_touches_only_the_head_source_files(self):
        base = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT, capture_output=True, text=True)
        if base.returncode != 0:
            print("NOT CHECKED: no origin/main here, AP5 file list not compared", file=sys.stderr)
            return
        out = subprocess.run(["git", "diff", "--name-only", base.stdout.strip(), "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        allowed = {"engine/bifrost/head_source.py", "engine/bifrost/entry_check.py", "engine/tests/test_defect_2156.py"}
        self.assertEqual(sorted(set(out) - allowed), [])

    def test_ap5_check_reports_not_checked_not_failed_without_origin_main(self):
        gone = subprocess.CompletedProcess([], 128, "", "fatal")
        with mock.patch("subprocess.run", return_value=gone):
            self.test_the_fix_touches_only_the_head_source_files()   # must not fail the run; it reports NOT CHECKED

    def test_reply_without_echo_is_accepted_by_design(self):
        r = hs.read_head("12", lambda repo, b: {"status": "done", "detail": {"sha": SHA}}, REPO)
        self.assertEqual((r["sha"], r["note"]), (SHA, None))

    def test_a_none_echo_is_shown_as_none_not_as_a_string(self):
        r = hs.read_head("12", lambda repo, b: {"status": "done", "detail": {"ref": None, "sha": SHA}}, REPO)
        self.assertIsNone(r["sha"])
        self.assertTrue(r["note"].startswith("NOT CHECKED: "), r)
        self.assertNotIn("'None'", r["note"])


if __name__ == "__main__":
    unittest.main()
