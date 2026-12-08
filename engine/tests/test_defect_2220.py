"""Row 2220: a PR_REVERTED collector event becomes a back_move job (T29 merged row -> Build on a fresh branch, T34 released row -> one new Backlog ticket request).
Fake KV bucket under the real KVLedger and the tower-ref guard; a fake requester; nothing real is opened, written or sent."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
from bifrost import back_move as bm  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from tests.test_w9_4b_poller import Fake  # noqa: E402
import merge_tick_run  # noqa: E402

SHA = "%040x" % 9


def merged_row(**k):
    return krow(stage=5, sub=None, pr=11, owner="lead-orig", scan="ok", approval={"by": "x"}, checks=["c"],
                gh_state={"pr": 11, "merge_sha": SHA, "checks": {"runs": [["Scan", "success", 1]]}, "head_sha": SHA}, **k)


def released_row(**k):
    return krow(stage=6, sub=None, pr=11, owner="lead-orig", gh_state={"pr": 11, "merge_sha": SHA}, **k)


def rev_event(ticket="7", revert_pr=21, reverted_pr=11, **k):
    return dict(dict(event_id="github:pr:%s:merged:abc" % revert_pr, source="github", name="PR_REVERTED", ticket=ticket, revert_pr=revert_pr,
                     reverted_pr=reverted_pr, actor="somebody-else", time="2026-12-07 08:00", result="pass", evidence="u", outside_pipeline=True), **k)


class Req:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, op, payload, key):
        self.calls.append((op, payload, key))
        if self.fail:
            raise RuntimeError("down")
        return {"status": "done"}


class Spy:
    """wraps the real guard: records every write's identity and refuses on demand"""
    def __init__(self, guard, refuse=None):
        self._g, self.writes, self.refuse = guard, [], refuse

    def __getattr__(self, n):
        return getattr(self._g, n)

    async def write(self, bucket, key, new, **kw):
        if self.refuse:
            raise self.refuse
        self.writes.append((key, kw.get("by"), new))
        return await self._g.write(bucket, key, new, **kw)


def kv_with(rows, refuse=None):
    k = fk.kvl(rows, by="someone")
    k.guard = Spy(k.guard, refuse)
    return k


class Defect2220(unittest.TestCase):
    def test_a_revert_of_a_merged_row_moves_it_back_to_build_once(self):
        kv = kv_with({"7": merged_row()})
        r = bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())
        row = kv.bucket.row("7")
        self.assertEqual((row["stage"], row.get("sub_state")), (2, None))
        for k in ("scan", "checks", "approval"):
            self.assertNotIn(k, row)
        self.assertNotIn("checks", row["gh_state"])
        self.assertEqual(row["branch"], "row-7-revert-21")
        self.assertEqual((r["moved"], len(kv.bucket.updates)), (["7"], 1))
        rev = kv.bucket.rev
        r2 = bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())      # the same event twice writes once
        self.assertEqual((kv.bucket.rev, len(kv.bucket.updates), r2["moved"]), (rev, 1, []))
        self.assertEqual(len(r2["handled"]), 1)

    def test_a_revert_of_a_released_row_makes_one_new_ticket(self):
        kv, req, done = kv_with({"7": released_row()}), Req(), set()
        r = bm.run_reverts(kv, [rev_event()], apply=True, requester=req, done=done)
        self.assertEqual((kv.bucket.updates, kv.bucket.row("7")["stage"], len(req.calls)), ([], 6, 1))
        op, payload, key = req.calls[0]
        self.assertEqual((payload["state"], payload["from_ticket"]), ("0", "7"))
        self.assertEqual(r["requested"], [key])
        r2 = bm.run_reverts(kv, [rev_event()], apply=True, requester=req, done=set(r["requested"]))      # a repeat makes none
        self.assertEqual((len(req.calls), r2["requested"]), (1, []))

    def test_an_unmatched_revert_is_not_checked_and_writes_nothing(self):
        kv, req = kv_with({"7": merged_row(), "8": krow(stage=3, sub="qa", pr=11)}), Req()
        evs = [rev_event(ticket=None), rev_event(ticket="99"), rev_event(reverted_pr=None), rev_event(ticket="8")]
        r = bm.run_reverts(kv, evs, apply=True, requester=req)
        self.assertEqual((kv.bucket.updates, kv.guard.writes, req.calls), ([], [], []))
        self.assertEqual(len(r["not_checked"]), 4)
        self.assertTrue(all(x.startswith("NOT CHECKED") for x in r["not_checked"]))
        self.assertEqual(r["moved"] + r["requested"], [])

    def test_a_failed_write_keeps_the_old_row_and_the_job(self):
        for why in (RuntimeError("bucket down"), kv_ledger.NotChecked("x")):
            before = merged_row()
            kv = kv_with({"7": before}, refuse=why)
            ev = rev_event()
            r = bm.run_reverts(kv, [ev], apply=True, requester=Req())
            self.assertEqual(kv.bucket.row("7"), before)
            self.assertEqual((r["moved"], r["handled"], r["kept"]), ([], [], [ev]))
            self.assertTrue(any("7" in x and "NOT CHECKED" in x for x in r["not_checked"]))
        req = Req(fail=True)      # a failed ticket request is kept too
        kv = kv_with({"7": released_row()})
        r = bm.run_reverts(kv, [rev_event()], apply=True, requester=req)
        self.assertEqual((r["requested"], r["handled"], len(r["kept"])), ([], [], 1))

    def test_hostile_revert_input_is_not_checked_and_builds_no_branch(self):
        kv, req = kv_with({"7": merged_row()}), Req()
        bad = [rev_event(ticket=True), rev_event(ticket="-3"), rev_event(ticket="7\n"), rev_event(revert_pr=None), rev_event(branch="../x"), rev_event(branch="-rf"),
               rev_event(title="x" * 100000), rev_event(ticket=-4), rev_event(revert_pr=True), rev_event(reverted_pr="11")]
        r = bm.run_reverts(kv, bad, apply=True, requester=req)
        self.assertEqual((kv.bucket.updates, kv.guard.writes, req.calls), ([], [], []))
        self.assertEqual(len(r["not_checked"]), len(bad))
        self.assertIsNone(bm.revert_branch("7", None))
        self.assertIsNone(bm.revert_branch("7\n", 3))
        self.assertEqual(bm.revert_branch("7", 3), "row-7-revert-3")
        r = bm.run_reverts(kv, ["junk", 5, None, {"name": "PR_REVERTED"}], apply=True, requester=req)      # no traceback
        self.assertEqual(kv.bucket.updates, [])

    def test_the_original_lead_is_kept_and_the_engine_identity_is_used(self):
        kv = kv_with({"7": merged_row(builder="b-orig")})
        bm.run_reverts(kv, [rev_event(actor="the-reverter", merged_by="the-reverter", lead="the-reverter")], apply=True, requester=Req())
        row = kv.bucket.row("7")
        self.assertEqual((row["owner"], row["builder"]), ("lead-orig", "b-orig"))
        self.assertEqual([(k, by) for k, by, _ in kv.guard.writes], [("7", bm.REVERT_BY)])
        self.assertNotIn("the-reverter", json.dumps(row))

    def test_dry_is_the_default_and_the_existing_back_move_tests_pass(self):
        kv = kv_with({"7": merged_row(), "8": released_row()})
        req = Req()
        r = bm.run_reverts(kv, [rev_event(), rev_event(ticket="8")], requester=req)      # no apply: planned, written 0
        self.assertEqual((kv.bucket.updates, req.calls, r["moved"], r["requested"], r["handled"]), ([], [], [], [], []))
        self.assertEqual(len([x for x in r["lines"] if "dry" in x]), 2)
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(merge_tick_run.revert_live(d))
            Path(d, "revert-live").mkdir()
            self.assertFalse(merge_tick_run.revert_live(d))      # a folder is no flag
            os.rmdir(os.path.join(d, "revert-live"))
            Path(d, "elsewhere").write_text("")
            os.symlink(os.path.join(d, "elsewhere"), os.path.join(d, "revert-live"))
            self.assertFalse(merge_tick_run.revert_live(d))      # a link is no flag
            os.unlink(os.path.join(d, "revert-live"))
            Path(d, "revert-live").write_text("")
            self.assertTrue(merge_tick_run.revert_live(d))
        import unittest as u
        res = u.TextTestRunner(stream=open(os.devnull, "w")).run(u.defaultTestLoader.loadTestsFromNames(["tests.test_back_move", "tests.test_kv_back_move"]))
        self.assertEqual(res.failures, [])
        self.assertTrue(all("Cannot find package 'xstate'" in tb for _t, tb in res.errors), "an existing back_move test errored for a reason other than the missing node package xstate")      # CI has node_modules: there errors is empty

    def test_the_tick_runner_keeps_an_unwritten_revert_and_drops_a_written_one(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "poll.json").write_text(json.dumps({"last_id": 50}))
            Path(d, "merge-events.json").write_text(json.dumps([rev_event()]))
            kv = kv_with({"7": merged_row()})
            op = lambda name: fk.kv_ledger.KVLedger(kv.bucket, kv.guard, by=name)

            def go():
                lines = []
                rc = merge_tick_run.main(["--repo", "o/n", "--state-dir", d], fetch=Fake([], per_page=30), opener=op, client=Req(), out=lines.append)
                return rc, "\n".join(lines)
            go()
            self.assertEqual(kv.bucket.updates, [])      # dry: nothing written, the job stays
            self.assertEqual(len(json.loads(Path(d, "merge-events.json").read_text())), 1)
            Path(d, "revert-live").write_text("")
            go()
            self.assertEqual(kv.bucket.row("7")["stage"], 2)
            self.assertEqual(json.loads(Path(d, "merge-events.json").read_text()), [])


class Defect2220Hawkeye(unittest.TestCase):
    """Hawkeye CHANGES at 759ed3cc: the tick runner wires a requester (T34 requests), and a bad revert-requests.json is NOT CHECKED rc 2."""

    def _run(self, rows, req_text=None):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        Path(d, "poll.json").write_text(json.dumps({"last_id": 50}))
        Path(d, "merge-events.json").write_text(json.dumps([rev_event()]))
        Path(d, "revert-live").write_text("")
        if req_text is not None:
            Path(d, "revert-requests.json").write_text(req_text)
        kv = kv_with(rows)
        op = lambda name: fk.kv_ledger.KVLedger(kv.bucket, kv.guard, by=name)
        req, lines = Req(), []
        rc = merge_tick_run.main(["--repo", "o/n", "--state-dir", d], fetch=Fake([], per_page=30), opener=op, client=req, out=lines.append)
        return d, kv, req, rc, "\n".join(lines)

    def test_a_live_revert_of_a_released_row_requests_t34_through_the_runner(self):
        d, kv, req, rc, text = self._run({"7": released_row()})
        self.assertEqual([c[0] for c in req.calls], ["ticket.request"])
        self.assertEqual(req.calls[0][1]["from_ticket"], "7")
        self.assertEqual(json.loads(Path(d, "revert-requests.json").read_text()), [req.calls[0][2]])
        self.assertEqual(json.loads(Path(d, "merge-events.json").read_text()), [])
        self.assertIn("revert step live: moved=0 requested=1 kept=0", text)      # rc is 2 here only for the missing board file, not the revert step

    def _bad_requests_file(self, txt):
        d, kv, req, rc, text = self._run({"7": merged_row()}, txt)
        self.assertEqual(rc, 2, text)
        self.assertIn("NOT CHECKED", text)
        self.assertIn("revert events kept: request file", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual((kv.bucket.updates, req.calls), ([], []))
        self.assertEqual(Path(d, "revert-requests.json").read_text(), txt)
        self.assertEqual(len(json.loads(Path(d, "merge-events.json").read_text())), 1)

    def test_a_revert_requests_file_of_a_list_in_a_list_is_not_checked_rc_2(self):
        self._bad_requests_file("[[1]]")

    def test_a_100000_deep_revert_requests_file_is_not_checked_rc_2(self):
        self._bad_requests_file("[" * 100000 + "]" * 100000)


class Defect2220BadHead(unittest.TestCase):
    """Reader CHANGES at 88a89801: a stale event is dropped, the 5 to 2 move drops the stale build fields, a folder at revert-requests.json asks nothing."""

    def test_the_same_revert_on_a_row_already_moved_on_to_stage_3_is_handled_not_kept(self):
        kv = kv_with({"7": merged_row()})
        bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())
        row = dict(kv.bucket.row("7"), stage=3, sub_state="qa")
        kv = kv_with({"7": row})
        r = bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())
        self.assertEqual((len(r["handled"]), r["not_checked"], r["kept"], kv.bucket.updates), (1, [], [], []))

    def test_a_second_revert_of_the_same_pr_on_a_row_already_sent_back_is_handled_not_kept(self):
        kv = kv_with({"7": merged_row()})
        bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())
        r = bm.run_reverts(kv, [rev_event(revert_pr=22)], apply=True, requester=Req())
        self.assertEqual((len(r["handled"]), r["not_checked"], r["kept"]), (1, [], []))
        self.assertEqual(kv.bucket.row("7")["revert_event"], {"revert_pr": 21, "reverted_pr": 11})

    def test_the_move_to_2_drops_the_stale_build_fields(self):
        kv = kv_with({"7": merged_row(entry_head=SHA, ready_hash="h", qa={"abcd1234": [{"r": 1}]})})
        bm.run_reverts(kv, [rev_event()], apply=True, requester=Req())
        row = kv.bucket.row("7")
        for k in ("entry_head", "ready_hash", "qa"):
            self.assertNotIn(k, row)
        self.assertNotIn("merge_sha", row["gh_state"])
        self.assertEqual(row["owner"], "lead-orig")

    def test_a_folder_at_revert_requests_json_is_not_checked_and_asks_nothing(self):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        Path(d, "poll.json").write_text(json.dumps({"last_id": 50}))
        Path(d, "merge-events.json").write_text(json.dumps([rev_event()]))
        Path(d, "revert-live").write_text("")
        os.mkdir(os.path.join(d, "revert-requests.json"))
        kv = kv_with({"7": released_row()})
        op = lambda name: fk.kv_ledger.KVLedger(kv.bucket, kv.guard, by=name)
        req, lines = Req(), []
        rc = merge_tick_run.main(["--repo", "o/n", "--state-dir", d], fetch=Fake([], per_page=30), opener=op, client=req, out=lines.append)
        text = "\n".join(lines)
        self.assertEqual((rc, req.calls), (2, []), text)
        self.assertIn("NOT CHECKED: revert events kept: request file", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(len(json.loads(Path(d, "merge-events.json").read_text())), 1)


if __name__ == "__main__":
    unittest.main()
