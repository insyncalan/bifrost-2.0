"""Row 2155 (G11 defect): the stage 3 race in tools/build_progress_tick.py. The KV row turns stage 3 between the read and the move; before the fix the BUILD_STOPPED event
(sqlite stage 1) was already written, the move failed and the KV stayed at stage 3: a split nothing repaired. Now the KV move comes first and the event only after it is confirmed;
a split that exists anyway (written by the old order) is named in one SPLIT line and the install doc says what to do. The race is FAKED with a stub KV (the real race cannot be forced).
Reuses the fakes of the 2136b test file (FakeKV, temp ledger, runner). No test is skipped."""
import os
import re
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402
from bifrost import db, kv_ledger, red_marker  # noqa: E402
from test_g11_v2136_build_stopped_kv_move import Base, entry, SINCE, NOW  # noqa: E402

DOC = os.path.join(ROOT, "docs", "build-progress-install.md")
SPLIT_LINE = "SPLIT: sqlite stage 1, KV stage 3, ticket 10"


class Race(Base):
    def counts(self):
        con = db.connect(self.dbpath)
        try:
            return (tuple(con.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in ("event_log", "outbox")),
                    [tuple(r) for r in con.execute("SELECT * FROM ticket_state ORDER BY ticket")])
        finally:
            con.close()

    def racing_kv(self):
        """the first read answers stage 2 (revision 1); every later read answers stage 3 (revision 2): the row turned between the reads."""
        kv, reads = self.kv, []

        def get(t):
            reads.append(t)
            return ({"stage": 2, "stage_numbering": 2}, 1) if len(reads) == 1 else ({"stage": 3, "stage_numbering": 2, "sub_state": "qa"}, 2)

        def move(t, step, cmd, reason, apply=False, if_rev=None, **k):
            if if_rev != get(t)[1]:
                raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % t)
            kv.moves.append(((t, step), k))
        kv.get, kv.move = get, move
        return reads

    def leave_old_split(self):
        """what the old order left behind: the BUILD_STOPPED event (+ its BOARD_SET orders) in sqlite, the KV row at stage 3."""
        con = db.connect(self.dbpath)
        try:
            res = red_marker.send_back(con, "10", 5, {"action": "stop"}, SINCE, NOW)
            self.assertEqual(res["status"], "accepted", res)
        finally:
            con.close()
        self.kv.row = {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}

    def test_a_stage_3_race_leaves_sqlite_and_outbox_unchanged(self):
        before = self.counts()
        reads = self.racing_kv()
        rc = self.run_main(entry())
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(self.counts(), before)      # 0 events written, outbox and ticket_state as they were
        self.assertEqual(self.kv.moves, [])
        self.assertGreaterEqual(len(reads), 2)       # the move did read the row again and refused it
        self.assertTrue(any("NOT CHECKED" in l and "10" in l for l in self.lines), self.lines)
        self.assertFalse(any(l.startswith("written:") for l in self.lines), self.lines)

    def test_the_event_comes_after_the_confirmed_move(self):
        seen = []
        real = red_marker.send_back

        def spy(con, *a, **k):
            seen.append(len(self.kv.moves))      # moves done at the moment the event is written
            return real(con, *a, **k)
        with mock.patch.object(red_marker, "send_back", spy):
            rc = self.run_main(entry())
        self.assertEqual((rc, seen), (0, [1]), self.lines)

    def test_a_split_prints_one_split_line(self):
        self.leave_old_split()
        before = self.counts()
        rc = self.run_main(entry())
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual([l for l in self.lines if l.startswith("SPLIT:")], [SPLIT_LINE])
        self.assertEqual(self.counts(), before)      # the run adds nothing to the split
        self.assertEqual((self.ran, self.kv.moves), ([], []))
        with open(DOC) as f:
            doc = f.read()
        self.assertEqual(len(re.findall(r"^#{2,3} .*SPLIT", doc, re.M)), 1, "the install doc needs one section about the SPLIT line")
        self.assertIn(SPLIT_LINE.replace("ticket 10", "ticket <t>").replace("KV stage 3", "KV stage <s>"), doc)

    def test_the_stage_3_rerun_line_names_the_split(self):
        self.leave_old_split()
        self.assertEqual(self.run_main(entry()), 2, self.lines)
        nc = [l for l in self.lines if l.startswith("ticket 10 NOT CHECKED")]
        self.assertEqual(len(nc), 1, self.lines)
        self.assertIn("SPLIT", nc[0])
        self.assertIn("docs/build-progress-install.md", nc[0])
        # no split in the ledger: the plain stage line, no SPLIT claim
        self.lines.clear()
        os.remove(self.dbpath)
        self.seed("10")
        self.assertEqual(self.run_main(entry()), 2, self.lines)
        self.assertFalse(any("SPLIT" in l for l in self.lines), self.lines)
        self.assertTrue(any("engine stage 3" in l for l in self.lines), self.lines)

    def test_an_earlier_stop_at_another_since_does_not_hide_the_ledger_refusal(self):
        con = db.connect(self.dbpath)
        try:
            self.assertEqual(red_marker.send_back(con, "10", 5, {"action": "stop"}, SINCE, NOW)["status"], "accepted")
        finally:
            con.close()
        before = self.counts()                                      # sqlite at stage 1 after the first stop, the KV row back at stage 2
        rc = self.run_main(entry(since=SINCE + 3600))
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual((self.ran, self.kv.moves), ([], []))       # the refusal is found BEFORE the bundle and the move
        self.assertEqual(self.counts(), before)
        self.assertTrue(any("ledger refused" in l and "10" in l for l in self.lines), self.lines)

    def test_a_stage_3_row_with_an_earlier_stop_at_another_since_is_no_split(self):
        con = db.connect(self.dbpath)
        try:
            self.assertEqual(red_marker.send_back(con, "10", 5, {"action": "stop"}, SINCE, NOW)["status"], "accepted")
        finally:
            con.close()
        self.kv.row = {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}
        rc = self.run_main(entry(since=SINCE + 3600))
        self.assertEqual(rc, 2, self.lines)
        self.assertFalse(any("SPLIT" in l for l in self.lines), self.lines)
        self.assertTrue(any("engine stage 3" in l for l in self.lines), self.lines)
        self.assertEqual((self.ran, self.kv.moves), ([], []))

    def test_the_rev_only_case_still_recovers(self):
        self.racing_kv()
        self.assertEqual(self.run_main(entry()), 2, self.lines)      # the race: nothing written, nothing recorded
        self.assertEqual(self.counts()[0][0], 3)
        self.kv.row = {"stage": 2, "stage_numbering": 2}             # KV still at stage 2: the plain rerun
        self.kv.get = lambda t: (dict(self.kv.row), 1)
        self.kv.move = lambda t, step, *a, **k: self.kv.moves.append(((t, step), k))
        self.lines.clear()
        rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        bundles = [a[-2] for a in self.ran]
        self.assertEqual(len(bundles), 2)                            # one per run, to the same path
        self.assertEqual(bundles[0], bundles[1])
        self.assertEqual(len(self.kv.moves), 1)
        self.assertEqual(self.kv.moves[0][0][:2], ("10", "1"))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "state", "build-stop-10-%d.done" % SINCE)))
        self.assertEqual(self.counts()[0][0], 4)                     # BUILD_STOPPED written once

    def test_the_fix_installs_no_cron_line(self):
        calls = []

        def fake_run(argv, *a, **k):
            calls.append(list(argv))
            return types.SimpleNamespace(returncode=0)
        stub = types.SimpleNamespace(run=fake_run, DEVNULL=-3, SubprocessError=Exception)
        with mock.patch.object(build_progress_tick, "subprocess", stub), mock.patch.object(os, "system", side_effect=AssertionError("os.system")):
            rc = self.run_main(entry(), runner=False)
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual([c[0] for c in calls], ["git"])      # one bundle, never a crontab
        with open(DOC) as f:
            cron = [l for l in f.read().splitlines() if l.lstrip().startswith("*/5 ")]
        self.assertEqual(len(cron), 1)
        self.assertNotIn("--apply", cron[0])
        with open(os.path.join(ROOT, "tools", "build_progress_tick.py")) as f:
            self.assertNotIn("crontab -", f.read())


if __name__ == "__main__":
    unittest.main()
