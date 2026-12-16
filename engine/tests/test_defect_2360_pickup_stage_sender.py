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

        def fake_run_kv(kvl, *a, **kw):      # the one stage move pickup_path's default mover makes, made while the handle is still open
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
    git.ref.create answers `conflict` (the branch exists). CURRENT behaviour, pinned here as it is (found while building; NOT a fix, see the PR body): a stage-1 PICK does not adopt an
    existing branch (only a stage-2 RESUME does, row 2171 AP2, pickup_path.py conflict block): it is skipped with one NOT DONE line, no move, whatever the branch head is."""
    MAIN, ENTRY, OTHER = "b" * 40, "a" * 40, "d" * 40
    REPO = "insyncalan/bifrost-2.0"

    def run_pick(self, branch_head, descends):
        log, moves = [], []

        def client(op, payload, key, repo="DEFAULT"):
            log.append((op, repo, payload["ref"]))
            return {"status": "conflict", "detail": {"err": "refs/heads/row-10 exists"}}

        def commit_reader(repo, ref):
            sha = branch_head if ref.startswith("row-") else ref
            return {"status": "done", "detail": {"sha": sha}}

        def decide(rows, tickets_, hd, pickup, dt, apply=False, limit=None, stopped=(), failed=()):
            return [{"ticket": t, "stage": 1, "action": "pick", "head": self.MAIN, "check": {"ok": True}} for t in tickets_]
        data = {"repos": {"10": self.REPO}, "heads": {self.REPO: self.MAIN}}
        mover = lambda t, step, cmd, reason, fields=None: moves.append((t, step)) or {"applied": True, "from": 1, "to": 2}      # noqa: E731
        with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: data.get(key)):
            out = pickup_path.kv_run({"10": {"stage": 1}}, [], ["10"], self.MAIN, "q (07-12-2026 10:00)", {}, apply=True, mover=mover, client=client,
                                     commit_reader=commit_reader, ancestor_reader=lambda repo, base, head: descends)
        return out, log, moves

    def test_ap3_a_stage_1_pick_with_an_existing_branch_is_not_adopted_even_when_it_descends_from_main(self):
        out, log, moves = self.run_pick(self.OTHER, True)
        r = out["rows"][0]
        self.assertEqual(log, [("git.ref.create", self.REPO, "refs/heads/row-10")])
        self.assertEqual(r["action"], "skip")
        self.assertTrue(r["skipped"].startswith("NOT DONE:"), r)
        self.assertEqual(r["skipped"].count("NOT DONE"), 1)
        self.assertNotIn("branch", r)
        self.assertEqual(moves, [])      # the row stays at stage 1: no move without an adopted branch
        self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_ap4_the_same_when_the_branch_does_not_descend_from_main_and_no_ancestor_read_is_made(self):
        out, log, moves = self.run_pick(self.OTHER, False)
        r = out["rows"][0]
        self.assertEqual((r["action"], r["skipped"].startswith("NOT DONE:"), "branch" in r, moves), ("skip", True, False, []))
        self.assertEqual(len(log), 1)


if __name__ == "__main__":
    unittest.main()
