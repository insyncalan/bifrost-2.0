"""Row 2360: tools/pickup_path.py --kv --apply opens its write handle with a Dum-E stage_sender (as build_progress_tick does since row 2328), so the stage move of a passing ticket
(KV stage 1 -> 2) is ONE ledger.correct request and no longer QueueUnreachable (kv_ledger refuses a stage change without a sender, row 2276). A dry run opens with no sender and loads no client.
Fakes only: the tower dume client is a recording function, the KV is the in-memory bucket of kvfake_merge under the real KVLedger; no network, no queue."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick  # noqa: E402
import pickup_path  # noqa: E402
import ready_fix_tick  # noqa: E402
import kvfake_merge as fk  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402

kv_ledger = fk.kv_ledger


class Rig(unittest.TestCase):
    def setUp(self):
        self.bucket = fk.Bucket({"10": {"stage": 1, "stage_numbering": 2}})
        self.dume_calls, self.reply, self.opened, self.loaded = [], {"status": "done"}, [], []
        self.queue = None

    def dume_send(self, op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3):
        self.dume_calls.append({"op": op, "repo": repo, "target": target, "payload": payload, "requester": requester, "key": key, "reason": reason})
        if self.reply.get("status") in ("done", "noop"):
            self.queue(op, target, payload, key, requester, reason)
        return self.reply

    def open_live(self, by, wo_dir=None, stage_sender=None):
        self.opened.append((by, stage_sender))
        kvl = kv_ledger.KVLedger(self.bucket, fk.ledger_guard, by=by, stage_sender=stage_sender)
        self.queue = FakeStageSender()
        self.queue.bind(kvl)
        self.addCleanup(kvl.loop.close)
        return kvl

    def load(self):
        self.loaded.append(1)
        return self.dume_send

    def args(self, apply):
        return SimpleNamespace(db=None, submit=False, controls=None, apply=apply, head="a" * 40, quote="q", actor="relay", when=None, tickets=["10"], repo=".",
                               **{k: None for k in pickup_path.INPUTS})

    def main_kv(self, apply, load=None):
        """main_kv with every outside call stubbed except the open: -> (rc, the KVLedger that run_kv was handed)."""
        seen = {}

        def fake_run_kv(kvl, *a, **kw):
            seen["behind"] = kw.get("behind_reader")      # the one stage move pickup_path's default mover makes, made while the handle is still open
            seen["kvl"] = kvl
            try:
                seen["res"] = kvl.move("10", "2", cmd="pickup", reason="entry check passed", apply=True) if apply else None
            except kv_ledger.NotChecked as e:
                seen["exc"] = e
            return {"rows": []}
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", load or self.load), \
                mock.patch.object(pickup_path.ctl_mod, "pause_view", lambda ctl, name: ("run", [])), \
                mock.patch.object(pickup_path, "_dume_client", lambda: "client"), mock.patch.object(pickup_path, "_dume_readers", lambda: (None, None)), \
                mock.patch.object(pickup_path, "run_kv", fake_run_kv), mock.patch.object(pickup_path, "kv_exit", lambda out: 0), \
                mock.patch("build_results.live_head_reader", lambda **kw: None), mock.patch("sys.stdout", new=__import__("io").StringIO()), \
                mock.patch("sys.stderr", new=__import__("io").StringIO()) as err:
            rc = pickup_path.main_kv(self.args(apply))
        return rc, seen, err.getvalue()


class StageSender(Rig):
    def test_apply_opens_with_a_dume_stage_sender_and_the_move_is_one_ledger_correct(self):
        rc, seen, _ = self.main_kv(True)
        self.assertEqual(rc, 0)
        self.assertEqual([by for by, _s in self.opened], ["pickup-path"])
        self.assertIsNotNone(self.opened[0][1])
        self.assertTrue(seen["res"], seen)
        self.assertEqual(len(self.dume_calls), 1, self.dume_calls)
        c = self.dume_calls[0]
        self.assertEqual((c["op"], c["target"], c["payload"]["stage"], c["requester"]), ("ledger.correct", "10", 2, build_progress_tick.REQUESTER))
        self.assertEqual(self.bucket.row("10")["stage"], 2)

    def test_main_kv_wires_the_git_reader_under_apply_only(self):
        self.assertTrue(callable(self.main_kv(True)[1]["behind"]))
        self.assertIsNone(self.main_kv(False)[1]["behind"])

    def test_dry_run_opens_with_no_sender_and_loads_no_client(self):
        rc, _seen, _ = self.main_kv(False)
        self.assertEqual((rc, self.opened, self.loaded, self.dume_calls), (0, [("pickup-path", None)], [], []))

    def test_a_client_that_cannot_be_loaded_is_not_checked_and_nothing_is_opened(self):
        def no_client():
            raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in /x: Dum-E cannot be reached")
        rc, _seen, _ = self.main_kv(True, load=no_client)
        self.assertEqual((rc, self.opened, self.bucket.row("10")["stage"]), (2, [], 1))

    def test_a_queue_that_does_not_answer_done_is_not_checked_and_the_stage_stays(self):
        self.reply = {"status": "queued"}
        _rc, seen, _ = self.main_kv(True)
        self.assertIsInstance(seen.get("exc"), kv_ledger.NotChecked)
        self.assertEqual(self.bucket.row("10")["stage"], 1)


class RerunWithExistingBranch(unittest.TestCase):
    """The rerun after QueueUnreachable (row 2360 AP3/AP4): the first run ordered branch row-10 but the stage move failed, so the row is still at stage 1 (action pick) and the second run's
    git.ref.create answers `conflict` (the branch exists). Romanoff's amendment of #2360: a stage-1 PICK adopts the existing branch ONLY when its head equals bh
    (the same adopt_conflict as a resume, with no ancestor reader: no ancestry guess); any other head, or a head that cannot be read, is one NOT CHECKED line (a person decides), no move."""
    MAIN, ENTRY, OTHER = "b" * 40, "a" * 40, "d" * 40
    REPO = "insyncalan/bifrost-2.0"

    def run_pick(self, branch_head, descends, behind=None):
        log, moves = [], []

        def client(op, payload, key, repo="DEFAULT"):
            log.append((op, repo, payload["ref"]))
            return {"status": "conflict", "detail": {"err": "refs/heads/row-10 exists"}}

        def commit_reader(repo, ref):
            if ref.startswith("row-") and branch_head is None:
                return {"status": "failed", "detail": {"err": "HTTP 404"}}
            return {"status": "done", "detail": {"sha": branch_head if ref.startswith("row-") else ref}}

        def decide(rows, tickets_, hd, pickup, dt, apply=False, limit=None, stopped=(), failed=()):
            return [{"ticket": t, "stage": 1, "action": "pick", "head": self.MAIN, "check": {"ok": True}} for t in tickets_]
        data = {"repos": {"10": self.REPO}, "heads": {self.REPO: self.MAIN}}
        mover = lambda t, step, cmd, reason, fields=None: moves.append((t, step)) or {"frm": 1, "to": 2, "applied": True, "rev": 5}      # noqa: E731
        with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: data.get(key)):
            out = pickup_path.kv_run({"10": {"stage": 1}}, [], ["10"], self.MAIN, "q (07-12-2026 10:00)", {}, apply=True, mover=mover, client=client,
                                     commit_reader=commit_reader, ancestor_reader=lambda repo, base, head: descends, behind_reader=behind)
        return out, log, moves

    def test_ap3_a_stage_1_pick_adopts_an_existing_branch_whose_head_is_bh_and_moves(self):
        out, log, moves = self.run_pick(self.MAIN, None)
        r = out["rows"][0]
        self.assertEqual(log, [("git.ref.create", self.REPO, "refs/heads/row-10")])
        self.assertEqual(r.get("branch"), "row-10", r)
        self.assertNotIn("skipped", r)
        self.assertEqual(moves, [("10", 2)], moves)

    def test_ap4_a_branch_at_another_head_is_one_not_checked_line_no_move_and_no_ancestry_guess(self):
        for descends in (True, None):      # even a branch that DESCENDS from main is not adopted on a pick
            out, log, moves = self.run_pick(self.OTHER, descends)
            r = out["rows"][0]
            self.assertEqual(r["action"], "skip")
            self.assertTrue(r["skipped"].startswith("NOT CHECKED:"), r)
            self.assertEqual(r["skipped"].count("NOT CHECKED"), 1)
            self.assertIn("a person decides", r["skipped"])
            self.assertNotIn("branch", r)
            self.assertEqual((moves, out["stuck_lines"], pickup_path.kv_exit(out)), ([], ["stuck rows: 10"], 2))

    def test_ap4b_a_branch_head_that_cannot_be_read_is_not_adopted(self):
        out, log, moves = self.run_pick(None, None)
        self.assertEqual((out["rows"][0]["action"], moves), ("skip", []))
        self.assertTrue(out["rows"][0]["skipped"].startswith("NOT CHECKED:"))

    def test_ap7_a_branch_behind_main_read_positively_is_adopted_and_moved(self):      # Romanoff v1bed2b6f: ancestor of main, 0 unique commits
        asked = []

        def behind(repo, branch_head, bh):
            asked.append((repo, branch_head, bh))
            return True
        out, log, moves = self.run_pick(self.OTHER, None, behind=behind)
        r = out["rows"][0]
        self.assertEqual(r.get("branch"), "row-10", r)
        self.assertNotIn("skipped", r)
        self.assertEqual(moves, [("10", 2)])
        self.assertEqual(asked, [(self.REPO, self.OTHER, self.MAIN)])

    def test_ap8_a_branch_with_a_unique_commit_or_an_unreadable_place_is_one_not_checked_and_no_move(self):
        def boom(repo, branch_head, bh):
            raise OSError("no git")
        for behind in (lambda *a: False, lambda *a: None, boom):
            out, log, moves = self.run_pick(self.OTHER, None, behind=behind)
            r = out["rows"][0]
            self.assertEqual((r["action"], moves, out["stuck_lines"]), ("skip", [], ["stuck rows: 10"]))
            self.assertEqual(r["skipped"].count("NOT CHECKED"), 1)
            self.assertNotIn("branch", r)


class GitBehindReader(unittest.TestCase):
    """The production reader on a REAL temp git repo: ancestor True, a branch with a unique commit False, an unknown object None."""
    def test_real_git(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "a")
            a = git("rev-parse", "HEAD")
            git("commit", "-q", "--allow-empty", "-m", "b")
            b = git("rev-parse", "HEAD")
            git("checkout", "-q", "-b", "side", a)
            git("commit", "-q", "--allow-empty", "-m", "c")
            c = git("rev-parse", "HEAD")
            rd = pickup_path.git_behind_reader(d)
            self.assertIs(rd("r", a, b), True)
            self.assertIs(rd("r", c, b), False)
            self.assertIs(rd("r", "e" * 40, b), None)
            self.assertIs(rd("r", "junk", b), None)
            self.assertIs(pickup_path.git_behind_reader("/nonexistent-dir")("r", a, b), None)


if __name__ == "__main__":
    unittest.main()
