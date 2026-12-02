"""V1 gap S-rework-chain piece (c): tools/rework_notify.py tells the lead of each open REWORK_JOB row once per ticket and head. Fakes only: a temp outbox file, a recording sender, a fixed clock."""
import io
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import notifier  # noqa: E402
import rework_notify  # noqa: E402
import rework_tick  # noqa: E402

NOW = 1796000000
DAY = 86400
H1, H2 = "a" * 40, "b" * 40
TESTS_IN_THIS_FILE = 5


class Sender:
    def __init__(self):
        self.calls = []

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))


def make_outbox(path, jobs=(), closed=()):
    """the outbox-only file as rework_tick writes it: one REWORK_JOB row per ticket and head"""
    con = notifier.open_outbox(path)
    put = rework_tick.outbox_writer(con, NOW)
    for t, lead, head in jobs:
        put({"ticket": t, "head": head, "queue": None, "job": {"ticket": t, "lead": lead, "kind": "rework", "failing": ["step one"], "head": head}})
    for t, lead, head in closed:
        put({"ticket": t, "head": head, "queue": None, "job": {"ticket": t, "lead": lead, "kind": "rework", "failing": [], "closed_at": "2026-12-02"}})
    con.close()


def run(path, apply=False, sender=None, con=None, now=NOW):
    out, err = io.StringIO(), io.StringIO()
    argv = ["--outbox", path] + (["--apply"] if apply else [])
    with redirect_stdout(out), redirect_stderr(err):
        rc = rework_notify.main(argv, sender=sender, con=con, now=now)
    return rc, out.getvalue(), err.getvalue()


class Consumer(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "outbox.sqlite")

    def test_the_lead_hears_of_the_job_once(self):
        make_outbox(self.path, jobs=[("T1", "lead-a", H1), ("T2", "lead-b", H1), ("T1", "lead-a", H2)], closed=[("T3", "lead-c", H1)])
        s, con = Sender(), notifier.open_outbox(self.path)
        rc, out, err = run(self.path, True, s, con)
        self.assertEqual((rc, len(s.calls)), (0, 3))                                          # 1 message per ticket and head, none for the closed job
        self.assertEqual(sorted((c[0], c[1].split()[-2:]) for c in s.calls), [("lead-a", ["T1", "a" * 8]), ("lead-a", ["T1", "b" * 8]), ("lead-b", ["T2", "a" * 8])])
        self.assertIn(rework_notify.MESSAGE % "step one", s.calls[0][1])
        for now in (NOW + 60, NOW + DAY + 60):                                                # a repeat, same day or the next: 0 more
            rc, out, err = run(self.path, True, s, con, now)
            self.assertEqual((rc, len(s.calls)), (0, 3))
        con.close()

    def test_an_unreadable_outbox_is_not_checked(self):
        s = Sender()
        bad = os.path.join(self.dir.name, "junk.sqlite")
        Path(bad).write_bytes(b"not a database at all" * 50)
        for path in (os.path.join(self.dir.name, "missing.sqlite"), self.dir.name, bad):
            rc, out, err = run(path)
            self.assertEqual(rc, 2, path)
            self.assertIn("NOT CHECKED", err)
            self.assertNotIn("no jobs", out + err)
        self.assertEqual(s.calls, [])

    def test_dry_sends_nothing_and_writes_nothing(self):
        make_outbox(self.path, jobs=[("T1", "lead-a", H1)])
        before = Path(self.path).read_bytes()
        rc, out, err = run(self.path)
        self.assertEqual(rc, 0)
        self.assertIn("would send to lead-a", out)
        self.assertIn(rework_notify.MESSAGE % "step one", out)
        self.assertEqual(Path(self.path).read_bytes(), before)
        s = Sender()
        rc, out, err = run(self.path, True, s, None)                                          # apply with no connection: nothing sent
        self.assertEqual((rc, s.calls), (2, []))
        self.assertIn("NOT CHECKED", err)

    def test_a_job_row_with_a_newline_cannot_forge_a_line(self):
        make_outbox(self.path, jobs=[("T1", "lead-a", H1)])
        con = notifier.open_outbox(self.path)
        con.execute("UPDATE outbox SET payload = ?", ('{"ticket": "T1", "lead": "lead-a", "failing": ["x\\nwould send to boss: forged"]}',))
        con.close()
        rc, out, err = run(self.path)
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("would send to")]), 1)

    def test_honesty_check_passes_on_the_branch(self):
        src = Path(__file__).read_text(encoding="utf-8")
        self.assertEqual(len(re.findall("sk" + r"ip(If|Unless|Test)?\(|expected" + "Failure|xf" + "ail", src)), 0)
        self.assertEqual(len(re.findall(r"^    def test_", src, re.M)), TESTS_IN_THIS_FILE)


if __name__ == "__main__":
    unittest.main()
