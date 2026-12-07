"""pickup_path --kv: the decision is the pure kv_decide over rows = {ticket: row dict} and the input data dicts: stage and the stage 2-4 tickets by name, the event facts (ready hash, entry-check head) NOT CHECKED. No store here."""
import io
import json
import tempfile
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import pickup_path  # noqa: E402

HEAD_SHA = "a" * 40


def repo_inputs(tickets, head):      # row 2171 AP3: no default repo, so a --kv apply run names the repo of every ticket (--repos) and its main sha (--heads)
    d, inputs = tempfile.mkdtemp(), {}
    for k, v in (("repos", {str(t): "insyncalan/bifrost-2.0" for t in tickets}), ("heads", {"insyncalan/bifrost-2.0": head})):
        inputs[k] = os.path.join(d, k + ".json")
        with open(inputs[k], "w") as f:
            json.dump(v, f)
    return inputs
QUOTE = "pick up 1 (30-11-2026 10:00)"
PICKUP = pickup_path.kv_pickup(QUOTE, now=0)


def rows(stages):
    return {k: {"row": int(k), "stage": s, "stage_numbering": 2} for k, s in stages.items()}


def go(r, tickets, **data):
    """-> the run_kv shape {"rows": [...]} from the pure decision."""
    return {"head": HEAD_SHA, "rows": pickup_path.kv_decide(r, tickets, HEAD_SHA, PICKUP, data)}


class KvPickup(unittest.TestCase):
    def test_failed_queue_head_makes_the_entry_check_not_checked(self):
        r = rows({"2": 1})      # the key of ticket 1 failed to read: not in rows
        q = dict(queue=["1", "2"], claims={"2": ["x"]}, deps={"2": []}, files={"2": ["a.py"]})
        bad = pickup_path.kv_decide(r, ["2"], HEAD_SHA, PICKUP, q, failed=["1"])[0]
        self.assertIsNone(bad["facts"]["queue_top"])
        self.assertIn("NOT CHECKED: queue top: read of ticket 1 failed", bad["not_checked"])
        self.assertTrue(any(x["check"] == "file_clash" and "skipped row 1" in x["why"] for x in bad["check"]["failing"]))      # row 2200: 1 is skipped, its files are unreadable = a clash
        ok = pickup_path.kv_decide(r, ["2"], HEAD_SHA, PICKUP, q)[0]      # no failed: as before, 2 follows the missing 1
        self.assertEqual(ok["facts"]["queue_top"], "1")
        late = pickup_path.kv_decide(rows({"1": 1, "2": 1}), ["1"], HEAD_SHA, PICKUP, q, failed=["2"])[0]
        self.assertEqual(late["facts"]["queue_top"], "1")
        self.assertNotIn("not_checked", {k: v for k, v in late.items() if "queue top" in str(v)})

    def test_open_pr_of_a_stage_1_row_clashes_and_the_next_row_is_taken(self):
        r = rows({"1189": 1, "1582": 1, "1600": 1})
        q = dict(queue=["1582", "1600"], claims={"1582": ["x"], "1600": ["x"]}, deps={"1582": [], "1600": []}, files={"1582": ["a.py", "b.py"], "1600": ["z.py"]},
                 open_prs={"1189": {"pr": 2679, "files": ["b.py", "c.py"]}})
        out = pickup_path.kv_decide(r, ["1582", "1600"], HEAD_SHA, PICKUP, q)
        bad = out[0]
        self.assertEqual(bad["action"], "skip")
        self.assertEqual(bad["facts"]["open_pr_files"], {"1189": {"pr": 2679, "files": ["b.py", "c.py"]}})
        why = [x["why"] for x in bad["check"]["failing"] if x["check"] == "file_clash"][0]
        for s in ("1189", "#2679", "b.py"):
            self.assertIn(s, why)
        self.assertIn("file_clash", bad["skipped"])
        self.assertNotIn("NOT CHECKED: open pull requests not read: file_clash covers stages 2-4 only", bad.get("not_checked") or [])
        nxt = out[1]
        self.assertEqual(nxt["facts"]["open_pr_files"], {"1189": {"pr": 2679, "files": ["b.py", "c.py"]}})
        self.assertEqual([x for x in nxt["check"]["failing"] if x["check"] == "file_clash"], [])

    def test_own_open_pr_is_left_out_of_the_facts(self):
        r = rows({"1582": 1})
        q = dict(queue=["1582"], files={"1582": ["a.py"]}, open_prs={"1582": {"pr": 5, "files": ["a.py"]}})
        row = pickup_path.kv_decide(r, ["1582"], HEAD_SHA, PICKUP, q)[0]
        self.assertEqual(row["facts"]["open_pr_files"], {})

    def test_absent_open_prs_keeps_the_check_and_says_not_checked(self):
        r = rows({"1582": 1})
        q = dict(queue=["1582"], files={"1582": ["a.py"]})
        row = pickup_path.kv_decide(r, ["1582"], HEAD_SHA, PICKUP, q)[0]
        self.assertNotIn("open_pr_files", row["facts"])
        self.assertEqual([x for x in row["check"]["failing"] if x["check"] == "file_clash"], [])
        self.assertIn("NOT CHECKED: open pull requests not read: file_clash covers stages 2-4 only", row["not_checked"])

    def test_stage_one_ticket_gets_the_check_and_the_ready_hash_is_not_checked(self):
        out = go(rows({"1": 1}), ["1"], queue=["1"], claims={"1": ["x"]}, deps={"1": []}, files={"1": ["a.py"]}, bodies={"1": "body"}, stamps={"1": "current"}, adds={"1": []}, on_main=[])
        row = out["rows"][0]
        self.assertIsNone(row["facts"]["five_hash"]["ready"])
        self.assertEqual(row["check"]["result"], "fail")
        self.assertTrue(any(x["check"] == "five_hash" or "hash" in x["check"] for x in row["check"]["failing"]))
        self.assertIn("NOT CHECKED: the KV row has no ready_hash", str(row))
        self.assertNotIn("branch", row)

    def test_ready_hash_override_file_is_the_inputs_not_the_kv(self):
        out = go(rows({"1": 1}), ["1"], ready_hash={"1": "h"})
        self.assertEqual(out["rows"][0]["facts"]["five_hash"]["ready"], "h")

    def test_ready_hash_of_the_row_is_read(self):
        r = {"1": {"stage": 1, "stage_numbering": 2, "ready_hash": "rowhash"}}
        self.assertEqual(go(r, ["1"])["rows"][0]["facts"]["five_hash"]["ready"], "rowhash")

    def test_kv7_reads_as_engine_5_not_1(self):
        out = go(rows({"1": 5, "2": 6}), ["1", "2"])
        self.assertEqual(out["rows"][0]["stage"], 5)
        self.assertEqual(out["rows"][1]["stage"], 6)
        self.assertIn("not 1", out["rows"][0]["skipped"])

    def test_provisional_stage_is_named(self):
        out = go(rows({"1": 3, "2": 4}), ["1", "2"])
        self.assertIn("provisional", out["rows"][0]["skipped"])
        self.assertIn("provisional", out["rows"][1]["skipped"])
        self.assertEqual((out["rows"][0]["stage"], out["rows"][1]["stage"]), (3, 4))

    def test_missing_row_is_not_checked(self):
        out = go(rows({"1": 1}), ["99"])
        self.assertIn("no row in the KV", out["rows"][0]["skipped"])

    def test_stage_two_cannot_resume_the_head_is_not_checked(self):
        out = go(rows({"1": 2}), ["1"])
        self.assertIn("NOT CHECKED: the KV row has no entry_head", out["rows"][0]["skipped"])

    def test_stage_two_with_an_entry_head_resumes_with_a_dry_note(self):
        out = go({"1": {"stage": 2, "stage_numbering": 2, "entry_head": "b" * 40}}, ["1"])
        r = out["rows"][0]
        self.assertEqual((r["action"], r["head"]), ("resume", "b" * 40))
        self.assertIn("dry run", r["note"])

    def test_busy_tickets_are_the_engine_stage_2_to_4_rows_of_the_kv(self):
        r = rows({"1": 1, "2": 2, "3": 3, "4": 5})      # KV 3 -> engine 3 (provisional), KV 5 -> engine 5
        out = go(r, ["1"], queue=["1"], files={"1": ["a"], "2": ["a"], "3": ["b"], "4": ["a"]})
        busy = out["rows"][0]["facts"]["busy"]
        self.assertEqual(sorted((b["ticket"], b["stage"]) for b in busy), [("2", 2), ("3", 3)])
        self.assertTrue(any("clash" in x["check"] or x["check"] == "file_clash" for x in out["rows"][0]["check"]["failing"]))

    def test_decide_does_not_change_its_input_rows(self):
        r = rows({"1": 1, "2": 5})
        before = {t: dict(x) for t, x in r.items()}
        go(r, ["1", "2"], queue=["1"])
        self.assertEqual(r, before)      # never writing the real KV without --apply is the live check (live_kv/check_reads.py)

    def test_exit_code_is_2_when_anything_is_not_checked(self):
        self.assertEqual(pickup_path.kv_exit(go(rows({"1": 1}), ["1"])), 2)

    def test_exit_code_is_0_when_every_ticket_passes_or_resumes(self):
        self.assertEqual(pickup_path.kv_exit({"rows": [{"check": {"result": "pass"}}, {"resumed": "x"}]}), 0)
        self.assertEqual(pickup_path.kv_exit({"rows": [{"check": {"result": "fail"}}]}), 1)

    def test_a_blank_quote_is_refused(self):
        with self.assertRaises(ValueError):
            pickup_path.kv_pickup("  ")

    def test_cli_kv_says_live_kv_not_wired_and_exits_2(self):
        def refuse(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test")
        saved, kv_ledger.open_live = kv_ledger.open_live, refuse
        try:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = pickup_path.main(["1", "--kv", "--quote", "q"])
        finally:
            kv_ledger.open_live = saved
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: live KV not reachable", out.getvalue() + err.getvalue())


class RunKvFailedKeys(unittest.TestCase):
    """run_kv hands kvl.failed on to the decision: the stand-in below is a stub with the three members run_kv reads (rows(), failed, failed_lines()), not a bucket."""

    def make(self, failed):
        import json
        import tempfile
        from types import SimpleNamespace
        d = tempfile.mkdtemp()
        q = os.path.join(d, "queue.json")
        with open(q, "w") as f:
            json.dump(["1", "2"], f)
        r = rows({"2": 1})      # ticket 1 is not in the rows: its read failed (or it has no row)
        kvl = SimpleNamespace(rows=lambda: r, failed=failed,
                              failed_lines=lambda: ["NOT CHECKED: read of ticket %s failed: %s" % (k, v) for k, v in sorted(failed.items())])
        return kvl, {"queue": q}

    def test_a_key_in_kvl_failed_makes_the_queue_top_not_checked_through_run_kv(self):
        kvl, inputs = self.make({"1": "TimeoutError"})
        out = pickup_path.run_kv(kvl, ["2"], HEAD_SHA, QUOTE, inputs)
        row = next(x for x in out["rows"] if x["ticket"] == "2")
        self.assertIsNone(row["facts"]["queue_top"])
        self.assertIn("NOT CHECKED: queue top: read of ticket 1 failed", row["not_checked"])

    def test_without_a_failed_key_the_missing_head_is_the_queue_top_as_before(self):
        kvl, inputs = self.make({})
        out = pickup_path.run_kv(kvl, ["2"], HEAD_SHA, QUOTE, inputs)
        row = next(x for x in out["rows"] if x["ticket"] == "2")
        self.assertEqual(row["facts"]["queue_top"], "1")


class Apply(unittest.TestCase):
    """run_kv's apply path through kv_run (plain rows in) with a recording mover: no bucket, no store."""

    def setUp(self):
        self.calls = []
        self.r = {t: {"stage": 1, "stage_numbering": 2, "ready_hash": "h"} for t in "123"}
        self.data = {"queue": "123"}
        self.client = lambda op, payload, key, repo=None: {"status": "done"}      # #2117: the branch is ordered first; a pick is moved only after an order answered done/noop

    def mover(self, fail=()):
        def mv(t, step, cmd, reason, fields=None):
            self.calls.append((t, step, cmd, reason))
            if t in fail:
                raise fail[t]
            return {"frm": 1, "to": 2, "applied": True, "rev": 7}
        return mv

    def run_it(self, apply, mover, decide_pass=("1", "2", "3")):
        real = pickup_path.kv_decide

        def decide(rows, tickets, head, pickup, data, apply=False, limit=None, stopped=(), failed=()):
            out = []
            for t in tickets:
                x = {"ticket": t, "stage": 1, "action": "pick" if t in decide_pass else "skip", "check": {"result": "pass"}}
                if t not in decide_pass:
                    x["skipped"] = "entry check failed"
                out.append(x)
            return out
        pickup_path.kv_decide = decide
        try:
            return pickup_path.kv_run(self.r, [], ["1", "2", "3"], HEAD_SHA, QUOTE, repo_inputs("123", HEAD_SHA), apply=apply, mover=mover, client=self.client)
        finally:
            pickup_path.kv_decide = real

    def test_dry_run_never_calls_the_mover(self):
        self.run_it(False, self.mover())
        self.assertEqual(self.calls, [])

    def test_apply_calls_the_mover_once_per_picked_row_not_for_skipped(self):
        out = self.run_it(True, self.mover(), decide_pass=("1", "3"))
        self.assertEqual(self.calls, [("1", 2, "pickup-path", QUOTE), ("3", 2, "pickup-path", QUOTE)])
        self.assertEqual([r["ticket"] for r in out["rows"] if "moved" in r], ["1", "3"])
        self.assertEqual(out["skipped"], ["skipped 2: entry check failed"])

    def test_a_not_checked_or_refused_move_marks_the_row_and_the_run_goes_on(self):
        mv = self.mover({"1": kv_ledger.NotChecked("engine stage x"), "2": RuntimeError("guard refused")})
        out = self.run_it(True, mv)
        self.assertEqual([c[0] for c in self.calls], ["1", "2", "3"])
        by = {r["ticket"]: r for r in out["rows"]}
        self.assertTrue(by["1"]["skipped"].startswith("NOT CHECKED"))
        self.assertTrue(by["2"]["skipped"].startswith("REFUSED"))
        self.assertIn("moved", by["3"])
        self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_row_2132_eight_pass_one_fails_the_eight_move_and_the_one_stays_at_stage_1_with_its_reason(self):
        tickets = [str(i) for i in range(1, 10)]
        self.r = {t: {"stage": 1, "stage_numbering": 2, "ready_hash": "h"} for t in tickets}
        real = pickup_path.kv_decide

        def decide(rows, tk, head, pickup, data, apply=False, limit=None, stopped=(), failed=()):
            return [{"ticket": t, "stage": 1, "action": "skip", "skipped": "file_clash: a.py", "check": {"result": "fail"}} if t == "5"
                    else {"ticket": t, "stage": 1, "action": "pick", "check": {"result": "pass"}} for t in tk]
        pickup_path.kv_decide = decide
        try:
            out = pickup_path.kv_run(self.r, [], tickets, HEAD_SHA, QUOTE, repo_inputs(tickets, HEAD_SHA), apply=True, mover=self.mover(), client=self.client)
        finally:
            pickup_path.kv_decide = real
        self.assertEqual([c[0] for c in self.calls], [t for t in tickets if t != "5"])      # 8 moves, none for 5
        by = {r["ticket"]: r for r in out["rows"]}
        self.assertEqual(sum("moved" in r for r in out["rows"]), 8)
        self.assertNotIn("moved", by["5"])
        self.assertEqual((by["5"]["stage"], by["5"]["action"], by["5"]["skipped"]), (1, "skip", "file_clash: a.py"))
        self.assertEqual(out["skipped"], ["skipped 5: file_clash: a.py"])      # the reason is in the report (and the pickup_path log)
        self.assertEqual(pickup_path.kv_exit(out), 1)      # some rows passed: rc 1, not 2

    def test_row_2132_a_stage_0_or_blocked_row_never_moves(self):
        r = {"0": {"stage": 0, "stage_numbering": 2}, "3": {"stage": 3, "stage_numbering": 2}, "1": {"stage": 1, "stage_numbering": 2, "ready_hash": "h"},
             "2": {"stage": 1, "stage_numbering": 2, "ready_hash": "h", "stopped": {"at": 1, "reason": "x", "by": "y"}}}
        out = pickup_path.kv_run(r, [], ["0", "3", "1", "2"], HEAD_SHA, QUOTE, repo_inputs("0312", HEAD_SHA), apply=True, mover=self.mover(), client=self.client)
        by = {x["ticket"]: x for x in out["rows"]}
        for t in ("0", "3", "2"):
            self.assertNotIn("moved", by[t], t)
            self.assertEqual(by[t]["action"], "skip", t)
        self.assertNotIn("0", [c[0] for c in self.calls])
        self.assertNotIn("3", [c[0] for c in self.calls])
        self.assertNotIn("2", [c[0] for c in self.calls])

    def test_exit_is_2_when_every_row_was_skipped_and_when_a_read_failed(self):
        self.assertEqual(pickup_path.kv_exit({"rows": [{"action": "skip", "skipped": "x", "check": {"result": "fail"}}]}), 2)
        self.assertEqual(pickup_path.kv_exit({"rows": [{"action": "pick", "check": {"result": "pass"}}], "not_checked_reads": ["NOT CHECKED: read of ticket 5 failed: X"]}), 2)


if __name__ == "__main__":
    unittest.main()
