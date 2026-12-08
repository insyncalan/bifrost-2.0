"""#2121: the gate results kept on the KV row (engine/bifrost/gate_results.py), written by the pickup move and by the tick. A recording guard.write stands in for the bucket."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import gate_results as gr, kv_ledger  # noqa: E402
import live_gates_write  # noqa: E402
import pickup_path  # noqa: E402

HEAD = "a" * 40


def repo_inputs(tickets, head):      # row 2171 AP3: no default repo, so a --kv apply run names the repo of every ticket (--repos) and its main sha (--heads)
    d, inputs = tempfile.mkdtemp(), {}
    for k, v in (("repos", {str(t): "insyncalan/bifrost-2.0" for t in tickets}), ("heads", {"insyncalan/bifrost-2.0": head})):
        inputs[k] = os.path.join(d, k + ".json")
        with open(inputs[k], "w") as f:
            json.dump(v, f)
    return inputs
NOW = 1700000000


class Stale(Exception):
    pass


class Kvl:
    """get(), b, guard.write (records, compare-and-set on rev), log_path, _run."""
    def __init__(self, row, rev=7, stale=False):
        self.r, self.rev, self.b, self.log_path, self.stale, self.calls = row, rev, "B", "LOG", stale, []
        self.guard = type("G", (), {})()
        self.guard.write = self._write

    async def _write(self, b, key, new, **kw):
        self.calls.append((key, new, kw))
        if self.stale or kw["last"] != self.rev:
            raise Stale("revision %s is not %s" % (kw["last"], self.rev))
        self.r, self.rev = new, self.rev + 1
        return self.rev

    def get(self, t):
        return (self.r, self.rev)

    def _run(self, c):
        import asyncio
        return asyncio.run(c)


def row(**kw):
    return dict(dict(row=5, stage=2, pr=12, owner="Owner-x", title="t", sub_state="build"), **kw)


def facts(**kw):
    f = dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_title="Row 5: thing", pr_body="Built by: Cap\nrest",
             checks=dict(runs=[["Tests passed", "success", NOW], ["Scan", "success", NOW], ["bifrost-point-map", "success", NOW],
                               ["bifrost-closes-guard", "success", NOW], ["bifrost-test-exists", "success", NOW], ["bifrost-release-label", "failure", NOW]], statuses=[]), reads=[])
    f.update(kw)
    return f


class GateResults(unittest.TestCase):
    def test_a_pickup_move_writes_the_stage_1_and_branch_results(self):
        check = {"result": "pass", "failing": []}
        res = gr.pickup_results(check, "done", "row-5", "insyncalan/bifrost-2.0")
        self.assertEqual(sorted(res), ["branch_exists", "lint", "no_file_clash", "review_stamp"])
        k = Kvl(row(stage=1))
        drow = {"ticket": "5", "check": check}
        pickup_path.leave_results(lambda t, r: gr.write_gate_results(k, t, r, "pickup-path", "pickup-path", "why", apply=True, now=NOW), drow, "done", "row-5", "insyncalan/bifrost-2.0")
        got = k.r["gate_results"]
        self.assertEqual({g: v["result"] for g, v in got.items()}, {"lint": "pass", "review_stamp": "pass", "no_file_clash": "pass", "branch_exists": "pass"})
        self.assertTrue(all(isinstance(v["at"], int) and v["basis"] for v in got.values()))
        bad = gr.pickup_results({"result": "fail", "failing": [{"check": "file_clash", "why": "same files as: 9"}]}, "conflict", "row-5")
        self.assertEqual((bad["no_file_clash"]["result"], bad["lint"]["result"], bad["branch_exists"]["result"]), ("fail", "pass", "fail"))

    def test_a_resume_keeps_the_stage_1_results_and_writes_only_branch_exists(self):
        old = {g: {"result": "pass", "at": NOW - 100, "basis": "entry check"} for g in ("lint", "review_stamp", "no_file_clash")}
        k = Kvl(row(stage=2, gate_results=old))
        drow = {"ticket": "5", "action": "resume"}      # no `check` on a resumed row
        pickup_path.leave_results(lambda t, r: gr.write_gate_results(k, t, r, "pickup-path", "pickup-path", "why", apply=True, now=NOW), drow, "done", "row-5", None)
        got = k.r["gate_results"]
        self.assertEqual({g: got[g]["result"] for g in ("lint", "review_stamp", "no_file_clash", "branch_exists")}, {"lint": "pass", "review_stamp": "pass", "no_file_clash": "pass", "branch_exists": "pass"})
        self.assertEqual(got["lint"], old["lint"])

    def test_a_resume_through_kv_run_leaves_the_stage_1_results(self):
        old = {"lint": {"result": "pass", "at": NOW - 100, "basis": "entry check"}}
        k = Kvl(row(stage=2, gate_results=old))
        real = pickup_path.kv_decide
        pickup_path.kv_decide = lambda rows, tickets, head, pickup, data, *a, **kw: [{"ticket": "5", "stage": 2, "action": "resume", "head": HEAD}]
        try:
            gw = lambda t, r: gr.write_gate_results(k, t, r, "pickup-path", "pickup-path", "why", apply=True, now=NOW)      # noqa: E731
            out = pickup_path.kv_run({"5": k.r}, [], ["5"], HEAD, "q", repo_inputs(["5"], HEAD), apply=True, client=lambda op, payload, key, repo=None: {"status": "done"}, mover=None, gate_writer=gw)
        finally:
            pickup_path.kv_decide = real
        self.assertEqual(out["rows"][0].get("branch"), "row-5")
        self.assertEqual(k.r["gate_results"]["lint"], old["lint"])
        self.assertEqual(k.r["gate_results"]["branch_exists"]["result"], "pass")

    def _run_skip(self, drow, rowkw, gw_stale=False):
        k = Kvl(row(stage=1, **rowkw), stale=gw_stale)
        real = pickup_path.kv_decide
        pickup_path.kv_decide = lambda rows, tickets, head, pickup, data, *a, **kw: [drow]
        try:
            gw = lambda t, r: gr.write_gate_results(k, t, r, "pickup-path", "pickup-path", "why", apply=True, now=NOW)      # noqa: E731
            out = pickup_path.kv_run({"5": k.r}, [], ["5"], HEAD, "q", {}, apply=True, client=lambda *a, **kw: self.fail("no order"), mover=None, gate_writer=gw)
        finally:
            pickup_path.kv_decide = real
        return k, out

    def test_a_failed_entry_check_leaves_its_reason_on_the_row(self):
        chk = {"result": "fail", "failing": [{"check": "file_clash", "why": "same files as: 9"}]}
        k, out = self._run_skip({"ticket": "5", "stage": 1, "action": "skip", "skipped": "entry check failed", "check": chk}, {})
        got = k.r["gate_results"]
        self.assertEqual((got["no_file_clash"]["result"], got["no_file_clash"]["basis"]), ("fail", "entry check: same files as: 9"))
        self.assertEqual((got["lint"]["result"], got["review_stamp"]["result"]), ("pass", "pass"))
        self.assertNotIn("branch_exists", got)
        self.assertEqual(k.r["stage"], 1)

    def test_a_passed_row_skipped_for_the_limit_is_not_written(self):
        k, _ = self._run_skip({"ticket": "5", "stage": 1, "action": "skip", "skipped": "no free slot", "check": {"result": "pass", "failing": []}}, {})
        self.assertEqual(k.calls, [])

    def test_an_unread_check_stays_not_checked_never_pass(self):
        chk = {"result": "fail", "failing": [{"check": "lint", "why": "not checked: no lint file"}]}
        k, _ = self._run_skip({"ticket": "5", "stage": 1, "action": "skip", "skipped": "x", "check": chk}, {})
        self.assertEqual(k.r["gate_results"]["lint"]["result"], "not_checked")

    def test_stage_0_or_checkless_rows_are_never_written(self):
        k, _ = self._run_skip({"ticket": "5", "stage": 0, "action": "skip", "skipped": "blocked"}, {})
        self.assertEqual(k.calls, [])
        k, _ = self._run_skip({"ticket": "5", "stage": 1, "action": "skip", "skipped": "held: x"}, {})
        self.assertEqual(k.calls, [])

    def test_a_stale_revision_writes_nothing_and_the_tick_goes_on(self):
        chk = {"result": "fail", "failing": [{"check": "lint", "why": "bad"}]}
        k, out = self._run_skip({"ticket": "5", "stage": 1, "action": "skip", "skipped": "x", "check": chk}, {}, gw_stale=True)
        self.assertNotIn("gate_results", k.r)
        self.assertIn("REFUSED", out["rows"][0]["gate_results_note"])

    def test_pr_cites_row_matches_the_whole_row_number(self):
        def cites(row_no, title):
            return gr.tick_results(row(row=row_no), facts(pr_title=title), NOW)["pr_cites_row"]["result"]
        self.assertEqual(cites(5, "Row 5: thing"), "pass")
        self.assertEqual(cites(5, "Fixes #5"), "pass")
        self.assertEqual(cites(5, "Row 50: thing"), "fail")
        self.assertEqual(cites(5, "Fixes #51"), "fail")
        self.assertEqual(cites(50, "Row 5: thing"), "fail")

    def test_a_tick_refreshes_the_stage_2_and_3_results(self):
        k = Kvl(row(stage=2, gate_results={"scan": {"result": "fail", "at": NOW - 5000, "basis": "old"}}))
        out = live_gates_write.gate_line(k, "5", facts(), True)
        self.assertIn("gate_results written", out)
        got = k.r["gate_results"]
        self.assertEqual({g: got[g]["result"] for g in ("pr_cites_row", "scan", "engine", "closes_guard", "point_map", "test_exists", "release_label")},
                         {"pr_cites_row": "pass", "scan": "pass", "engine": "pass", "closes_guard": "pass", "point_map": "pass", "test_exists": "pass", "release_label": "fail"})
        self.assertGreater(got["scan"]["at"], NOW - 5000)

    def test_an_errored_read_writes_not_checked(self):
        res = {"lint": {"result": "pass", "error": "dume timed out"}, "scan": {"result": "pass", "read_ok": False}, "engine": {"result": "maybe"}, "closes_guard": None}
        k = Kvl(row())
        r = gr.write_gate_results(k, "5", res, "t", "t", "why", apply=True, now=NOW)
        self.assertTrue(r["applied"])
        self.assertEqual({g: v["result"] for g, v in k.r["gate_results"].items()}, {g: "not_checked" for g in res})
        t = gr.tick_results(row(), facts(pr=99), NOW)      # facts of another PR: every tick gate not checked
        self.assertTrue(t and all(v["result"] == "not_checked" for v in t.values()))
        self.assertEqual(gr.pickup_results(None, None)["lint"]["result"], "not_checked")

    def test_the_write_changes_only_the_gate_results(self):
        base = row(stage=3, hold=None, src="x", by="y", ts=5, stage_numbering=2)
        k = Kvl(dict(base))
        gr.write_gate_results(k, "5", {"scan": {"result": "pass", "basis": "ok"}}, "t", "t", "why", apply=True, now=NOW)
        self.assertEqual({a: v for a, v in k.r.items() if a != "gate_results"}, base)
        self.assertEqual(list(k.r["gate_results"]), ["scan"])
        kw = k.calls[0][2]
        self.assertEqual((kw["mode"], kw["last"], kw["old"]), ("update", 7, base))
        again = gr.write_gate_results(k, "5", {"scan": {"result": "pass", "basis": "ok"}}, "t", "t", "why", apply=True, now=NOW + 1)
        self.assertEqual((again["changed"], len(k.calls)), (False, 1))      # unchanged and fresh: no second write
        self.assertEqual(gr.write_gate_results(k, "5", {"nope": {"result": "pass"}}, "t", "t", "w", apply=True)["refused"], True)

    def test_a_stale_revision_is_refused(self):
        k = Kvl(row(), stale=True)
        r = gr.write_gate_results(k, "5", {"scan": {"result": "pass", "basis": "ok"}}, "t", "t", "why", apply=True, now=NOW)
        self.assertEqual((r["refused"], r["applied"], r["changed"], r["rev"]), (True, False, False, None))
        self.assertIn("REFUSED", r["notes"][-1])
        self.assertNotIn("gate_results", k.r)
        self.assertEqual(len(k.calls), 1)


if __name__ == "__main__":
    unittest.main()
