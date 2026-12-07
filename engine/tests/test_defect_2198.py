"""Row 2198: tools/merged_to_5.py moves a stage 2 row whose PR is MERGED on its exact head to 5 through the guard; tools/sweep_tick.py goes live only with an explicit ALLOWED and --state.
Fake bucket under the real KVLedger and the tower-ref guard (tests/kvfake_merge.py); no live KV, no GitHub."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger, merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import merged_to_5 as m5  # noqa: E402
import sweep_tick  # noqa: E402

HEAD = "c" * 40
MSHA = "a" * 40
CHECKS = [["Bifrost CI", "success", 1], ["Scan", "success", 2]]


def rec(**k):
    return dict({"state": "MERGED", "head_sha": HEAD, "merged_at": "2026-12-01T10:00:00Z", "merge_sha": MSHA, "repo": "insyncalan/bifrost-2.0", "checks": CHECKS}, **k)


def krow(pr=7, head=HEAD, **k):
    r = dict(row=1, stage=2, pr=pr, title="t", owner="o", stage_numbering=2, gh_state=dict(pr=pr, head_sha=head, repo="insyncalan/bifrost-2.0"))
    return dict(r, **k)


def guarded(rows):
    b = fk.Bucket(rows)
    k = kv_ledger.KVLedger(fk.ledger_guard.GuardedKV(b), fk.ledger_guard, by="t")
    k.bucket = b
    k.close = lambda: None      # main() closes the ledger; the tests reuse it
    return k


def run_tool(k, prs, *flags, reads=None):
    """main() on a stub opener, the PR data in a temp file, the guard's Keeper data given. -> (rc, output lines)."""
    with tempfile.TemporaryDirectory() as d:
        pf = os.path.join(d, "prs.json")
        Path(pf).write_text(json.dumps(prs))
        ks = os.path.join(d, "keeper.json")
        Path(ks).write_text(json.dumps({"reads": {"by_cid": reads or {}}, "closed_prs": {}}))
        buf = io.StringIO()
        with mock.patch.object(fk.ledger_guard, "KEEPER_STATE", ks), mock.patch.object(fk.ledger_guard, "wo_reads", lambda pr, path=None: []), mock.patch.object(fk.ledger_guard, "LOG", os.path.join(d, "l.log")), mock.patch.object(fk.ledger_guard, "KEYLOG", os.path.join(d, "k.log")), contextlib.redirect_stdout(buf):
            rc = m5.main(["--kv", "--prs", pf, *flags], opener=lambda by: k)
        return rc, buf.getvalue().splitlines()


APPROVE = {"3": [[7, HEAD[:8], "APPROVE"]]}


class MergedTo5(unittest.TestCase):
    def test_a_merged_pr_on_the_exact_head_moves_the_row_to_5(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        r = k.bucket.row("1")
        self.assertEqual((rc, r["stage"], k.bucket.updates), (0, 5, ["1"]))
        self.assertEqual((r["gh_state"]["pr_state"], r["gh_state"]["head_sha"], r["gh_state"]["merge_sha"]), ("merged", HEAD, MSHA))
        moved = [x for x in out if x.startswith("MOVED")]
        self.assertEqual(len(moved), 1)
        self.assertIn("PR 7", moved[0])
        self.assertIn(HEAD, moved[0])

    def test_no_evidence_means_no_move(self):
        cases = {"no PR": (krow(pr=None), {}), "open": (krow(), {"7": rec(state="OPEN")}), "closed not merged": (krow(), {"7": rec(state="CLOSED")}), "head differs": (krow(), {"7": rec(head_sha="d" * 40)})}
        for name, (row, prs) in cases.items():
            k = guarded({"1": row})
            rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, [], 2), name)
            self.assertTrue(any("refused" in x for x in out), name)

    def test_an_unreadable_pr_state_is_not_checked(self):
        bad = {"error": {"7": {"error": "boom"}}, "timeout": {}, "partial": {"7": rec(merged_at=None)}}
        for name, prs in bad.items():
            k = guarded({"1": krow()})
            rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), name)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), name)
            self.assertFalse(any("MOVED" in x for x in out), name)

    def test_dry_by_default_and_a_repeat_is_a_duplicate(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, [], 2))
        self.assertTrue(any(x.startswith("WOULD MOVE") and "PR 7" in x and HEAD in x for x in out))
        run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        rev = k.bucket.rev
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.rev, k.bucket.updates), (0, rev, ["1"]))
        self.assertTrue(any("duplicate" in x for x in out))

    def test_a_guard_refusal_is_reported_and_not_bypassed(self):
        k = guarded({"1": krow()})
        async def refuse(*a, **kw):
            raise fk.ledger_guard.Stage7GateRefused("the stage 7 gate is not met")
        k.guard = mock.Mock(write=refuse)
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        line = [x for x in out if x.startswith("NOT CHECKED")]
        self.assertEqual(len(line), 1)
        self.assertIn("Stage7GateRefused", line[0])
        self.assertIn("change for Alan", line[0])
        self.assertNotIn("import ledger_guard", Path(m5.__file__).read_text())      # the tool never imports or edits the guard

    def test_no_gate_is_waived_and_a_missing_read_approve_is_not_checked(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads={})
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2))
        self.assertTrue(any("NOT CHECKED" in x and "Stage7GateRefused" in x for x in out))
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec(checks=[["Bifrost CI", "failure", 1], ["Scan", "success", 2]])}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []))

    def test_hostile_pr_and_head_values_are_refused(self):
        heads = ["", None, "abcdef1", "C" * 40, "z" * 40, [HEAD], True]
        for h in heads:
            for where in ("row", "pr"):
                k = guarded({"1": krow(head=h if where == "row" else HEAD)})
                prs = {"7": rec(head_sha=h if where == "pr" else HEAD)}
                rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
                self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 2), (h, where))
                self.assertTrue(any("refused" in x for x in out), (h, where))
        for pr in ("", None, 7.0, True, [7], "7", 0, -1, 10 ** 9):
            k = guarded({"1": krow(pr=pr)})
            rc, out = run_tool(k, {"7": rec(), "1": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 2), pr)
            self.assertTrue(any("refused" in x for x in out), pr)


class Stub:
    def __init__(self):
        self.guard_calls = []

    def rows(self):
        return {}

    def failed_lines(self):
        return []

    def close(self):
        pass


class SweepLive(unittest.TestCase):
    def go(self, *args):
        opened, lines = [], []
        with tempfile.TemporaryDirectory() as d:
            rc = sweep_tick.main(["--state-dir", d, *args], opener=lambda by: opened.append(by) or Stub(), out=lines.append, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
            left = sorted(os.listdir(d))
        return rc, lines, opened, left

    def test_the_sweep_goes_live_only_with_allowed_and_state(self):
        self.assertEqual(sweep_tick.ALLOWED, frozenset())
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "state.json")
            cases = {"no ALLOWED": ["--apply", "--state", st], "no --state": ["--apply", "--allowed", "act:baseline"], "neither": ["--apply"], "blank item": ["--apply", "--state", st, "--allowed", "act:a,,"], "bad form": ["--apply", "--state", st, "--allowed", "fail:x"]}
            for name, args in cases.items():
                rc, lines, opened, left = self.go(*args)
                self.assertEqual((rc, opened), (2, []), name)      # the KV is not opened
                self.assertIn(left, ([], ["sweep-tick.lock"]), name)      # nothing written but the lock file every run creates; no state file
                self.assertTrue(lines and lines[0].startswith("NOT CHECKED"), name)
            self.assertFalse(os.path.exists(st))
            rc, lines, opened, left = self.go()      # dry stays the default
            self.assertEqual((rc, opened, left), (0, ["sweep-tick"], ["sweep-tick.lock"]))
            self.assertIn("shadow=True", lines[-1])
            rc, lines, opened, left = self.go("--apply", "--state", st, "--allowed", "act:baseline")      # both given: live
            self.assertEqual((rc, opened), (0, ["sweep-tick"]))
            self.assertIn("shadow=False", lines[-1])


if __name__ == "__main__":
    unittest.main()
