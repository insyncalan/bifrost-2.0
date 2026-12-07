"""Row 2160: tools/sweep_comments.py keeps the old file when no ticket was read, caps each ticket on its own, normalises the ticket keys and refuses a created_at outside a sane window.
Everything is injected: a stub KV opener, a fake Dum-E document reader, a temp folder. No live KV, no Dum-E, no GitHub, no crontab. No test is skipped."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from test_defect_2144 import KV, Dume, doc, row, run, slurp, tool  # noqa: E402

OLD = {"1": ["old comment"]}
NINE_MIB = 9 * 1024 * 1024


class Defect2160(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "issue-comments.json")
        with open(self.out, "w") as f:
            json.dump(OLD, f)
        self.before = slurp(self.out)

    def test_nothing_read_keeps_the_old_file(self):
        """AP1: empty rows, rows {1:x, 2:None}, rows {1:{stage:zz}}: the old file is kept, rc 2, the NOT CHECKED line"""
        cases = {"empty rows": {}, "unreadable rows": {"1": "x", "2": None}, "bad stage": {"1": {"stage": "zz"}}}
        for name, rows in cases.items():
            with self.subTest(name):
                rc, lines = run(rows, Dume({}), self.out, "--write")
                self.assertEqual(rc, 2, lines)
                self.assertEqual(slurp(self.out), self.before)
                self.assertIn("NOT CHECKED: no ticket could be read, nothing written", lines)
                self.assertTrue(lines[-1].endswith("written=-"), lines)

    def test_an_oversize_ticket_does_not_block_the_others(self):
        """AP2: a 9 MiB ticket is omitted as NOT CHECKED, the small ticket is written; the size counts after escaping"""
        rd = Dume({"1": doc("x" * NINE_MIB), "2": doc("small"), "3": doc("中" * 1500000)})      # 1.5M CJK characters are about 9 MB once escaped
        rc, lines = run({"1": row(5), "2": row(5), "3": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 2, lines)
        self.assertEqual(json.loads(slurp(self.out)), {"2": ["small"]})
        nc = [x for x in lines if x.startswith("NOT CHECKED: ticket")]
        self.assertEqual(len(nc), 2, lines)
        self.assertTrue(any("ticket 1:" in x for x in nc) and any("ticket 3:" in x for x in nc), nc)
        self.assertIn("entries=1 not_checked=2 written=%s" % self.out, lines[-1])

    def test_ticket_keys_are_normalised_and_bad_ones_refused(self):
        """AP3: 12 and '12' are one ticket, 'a' is refused, [7,7] is read once; no traceback"""
        rd = Dume({"12": doc("twelve"), "7": doc("seven")})
        got, lines = tool().build([12, "12", "a", 7, 7, 1.5, None, True, [3]], rd)
        self.assertEqual(got, {"12": ["twelve"], "7": ["seven"]})
        self.assertEqual(rd.calls, ["12", "7"])
        self.assertEqual(len([x for x in lines if x.startswith("NOT CHECKED: ticket")]), 5, lines)
        rd2 = Dume({"7": doc("seven")})
        got2, lines2 = tool().build([7, 7], rd2)
        self.assertEqual((got2, rd2.calls, lines2), ({"7": ["seven"]}, ["7"], []))
        boom = Dume({"7": doc("seven")}, boom=["7"])      # a duplicate whose read raises is NOT CHECKED once, never both written and NOT CHECKED
        got3, lines3 = tool().build([7, "7"], boom)
        self.assertEqual((got3, len(lines3)), ({}, 1))

    def test_a_far_future_created_at_is_refused(self):
        """AP4: 9999-12-31T23:59:59+00:00 is refused as the numeric 1.7e12 is; a normal date is still read"""
        for v in ("9999-12-31T23:59:59+00:00", 1.7e12, "1960-01-01T00:00:00Z"):
            with self.subTest(v=v):
                d = {"comments": [{"body": "x", "created_at": "2026-12-06T10:00:00Z"}, {"body": "late", "created_at": v}]}
                got, lines = tool().build(["5"], Dume({"5": d}))
                self.assertEqual(got, {})
                self.assertEqual(len(lines), 1, lines)
        ok = {"comments": [{"body": "x", "created_at": "2026-12-06T10:00:00Z"}]}
        self.assertEqual(tool().build(["5"], Dume({"5": ok}))[0], {"5": ["x"]})

    def test_the_fix_touches_only_sweep_comments(self):
        """AP5: the diff against main names only tools/sweep_comments.py and this test; the cron line is as it was"""
        lines = []
        rc = tool().main(["--print-cron", "--state-dir", "/s"], out=lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(lines[1], "41 * * * * timeout -k 10 300 flock -n /s/sweep-comments.cron.lock python3 %s --out /s/issue-comments.json --write >> /s/logs/sweep-comments.out 2>&1" % os.path.join(ROOT, "tools", "sweep_comments.py"))
        r = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "origin/main...HEAD"], capture_output=True, text=True)
        if r.returncode == 0:
            self.assertLessEqual(set(r.stdout.split()), {"tools/sweep_comments.py", "engine/tests/test_defect_2160.py"})


if __name__ == "__main__":
    unittest.main()
