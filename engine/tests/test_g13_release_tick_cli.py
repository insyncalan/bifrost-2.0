"""G13 F4 caller: tools/release_tick.py. Reads the ledger file, calls release_trigger.release_tick; dry by default, --apply writes the RELEASE_CHECK_PASSED event through collector -> feed.envelope -> ledger.submit.
Board and issue close are injected callables (not wired by default: NOT CHECKED). The git runner is injected; no git, no GitHub here."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import db, ledger  # noqa: E402
import release_tick  # noqa: E402

TAG, SHA = "v2.0.1", "c" * 40
WHEN = "2026-11-30T10:00:00+04:00"


class Git:
    """A stub for the subprocess module: exit code per call."""
    def __init__(self, code=0, boom=False):
        self.code, self.boom, self.calls = code, boom, []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        if self.boom:
            raise OSError("git down")
        return type("R", (), {"returncode": self.code})()


def make(path, tag=TAG, tickets=("1",)):
    con = db.migrate(db.connect(path))
    n = [0]

    def sub(t, typ, **extra):
        n[0] += 1
        r = ledger.submit(con, {"ticket": t, "source": "t", "source_id": str(n[0]), "event": {"type": typ, **extra}, "actor": "x", "role": "Builder", "ts": 1000 + n[0]}, writer="Builder")
        assert r["status"] == "accepted", r
    for t in tickets:
        sub(t, "TICKET_CREATED")
        sub(t, "READY_CHECK_PASSED", body_hash="h0")
        sub(t, "MERGED", evidence=SHA)
    if tag:
        env = {"ticket": "None", "source": "github", "source_id": "release:%s:9" % tag, "event": {"type": "RELEASE_PUBLISHED", "evidence": tag}, "actor": "github-actions[bot]", "role": "GitHub", "ts": 5000}
        ledger.inbox_put(con, "github:release:%s:9" % tag, env, 5000)      # as the feed keeps it; the ledger itself refuses it (no ticket row)
    con.close()


def stage(path, t="1"):
    con = sqlite3.connect(path)
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
    con.close()
    return r[0] if r else None


def count(path):
    con = sqlite3.connect(path)
    n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
    con.close()
    return n


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db, self.state = os.path.join(self.d.name, "l.sqlite"), os.path.join(self.d.name, "s.json")
        self.out, self.boards = [], []

    def tearDown(self):
        self.d.cleanup()

    def run_(self, *args, git=None, wired=False):
        kw = dict(out=self.out.append, git=git or Git())
        if wired:
            kw.update(board=lambda i: self.boards.append(i), close=lambda i: self.boards.append(i))
        return release_tick.main(["--db", self.db, "--state", self.state, "--repo", self.d.name, *args], **kw)

    def test_1_dry_run_writes_nothing(self):
        make(self.db)
        before = count(self.db)
        code = self.run_()
        self.assertEqual((code, count(self.db), stage(self.db), self.boards, os.path.exists(self.state)), (0, before, 5, [], False))
        self.assertIn("dry-run", self.out[-1])

    def test_2_apply_takes_a_stage_5_ticket_with_a_published_tag_to_6(self):
        make(self.db)
        code = self.run_("--apply", wired=True)
        self.assertEqual((code, stage(self.db)), (0, 6))
        self.assertEqual([i["kind"] for i in self.boards], ["board", "board", "issue_close"])
        self.assertEqual(json.load(open(self.state))["done"], [["1", TAG]])

    def test_3_a_second_run_is_a_no_op(self):
        make(self.db)
        self.run_("--apply", wired=True)
        n, b = count(self.db), len(self.boards)
        code = self.run_("--apply", wired=True)
        self.assertEqual((code, count(self.db), len(self.boards)), (0, n, b))

    def test_4_no_published_tag_is_a_no_op(self):
        make(self.db, tag=None)
        g = Git()
        n = count(self.db)
        code = self.run_("--apply", git=g, wired=True)
        self.assertEqual((code, count(self.db), stage(self.db), g.calls, self.boards), (0, n, 5, [], []))

    def test_5_a_failing_or_missing_check_is_not_checked_and_writes_nothing(self):
        make(self.db)
        n = count(self.db)
        code = self.run_("--apply", git=Git(code=128), wired=True)
        self.assertEqual((code, count(self.db), stage(self.db), self.boards), (1, n, 5, []))
        self.assertIn("not_checked=1", self.out[-1])
        code = self.run_("--apply", git=Git(boom=True), wired=True)
        self.assertEqual((code, count(self.db), stage(self.db)), (1, n, 5))

    def test_6_exit_codes_and_unwired_board(self):
        self.assertEqual(self.run_(), 2)      # no ledger file
        make(self.db)
        open(self.state, "w").write("not json")
        self.assertEqual(self.run_(), 2)      # state unreadable
        os.remove(self.state)
        code = self.run_("--apply")      # board and close not wired: the ledger moves, the rest is NOT CHECKED
        self.assertEqual((code, stage(self.db)), (1, 6))
        self.assertIn("not wired: NOT CHECKED", json.dumps(self.out))
        self.assertEqual(json.load(open(self.state))["moved"], [["1", TAG]])
