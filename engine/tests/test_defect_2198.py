"""Defect 2198: a merged row at stage 2 reaches 5 by evidence (tools/merged_to_5.py), and tools/sweep_tick.py goes live only with an explicit ALLOWED list and an explicit --state.
Fake KV under the real KVLedger; the guard is the tower-ref copy or a stand-in that refuses like merge_gate (the tower's real merge_gate is NOT CHECKED here). Nothing real is opened or written."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
try:
    import merged_to_5  # noqa: E402
except ImportError:      # RED on main: the tool is not there yet
    merged_to_5 = None
import sweep_tick  # noqa: E402

HEAD = "c" * 40
MSHA = "a" * 40
REPO = "insyncalan/bifrost-2.0"
CHECKS = [["Bifrost CI", "success", 1700000000], ["Scan", "success", 1700000001]]
GUARD_FILE = os.path.join(ROOT, "tower-ref", "ledger_guard.py")


def krow(stage=2, pr=7, **k):
    r = dict(row=1, stage=stage, pr=pr, title="t", owner="o", stage_numbering=2)
    return dict(r, **k)


def rec(**k):
    return dict(dict(pr=7, state="MERGED", head_sha=HEAD, merged_at="2026-12-07T01:00:00Z", merge_sha=MSHA, checks=CHECKS, repo=REPO), **k)


class Guard:
    """A stand-in for merge_gate: a write to engine 5 needs the stored gh_state and a counted READ APPROVE on that head; else the guard's own refusal."""
    def __init__(self, approved_heads):
        self.approved, self.calls = set(approved_heads), []
        self.DirectWriteRefused = fk.ledger_guard.DirectWriteRefused

    async def write(self, b, key, new, **kw):
        g = new.get("gh_state") or {}
        if new.get("stage") == 5 and g.get("head_sha") not in self.approved:
            raise fk.ledger_guard.Stage7GateRefused("row %s stays below stage 5: read on the final head %s: none recorded" % (key, (g.get("head_sha") or "?")[:8]))
        self.calls.append((key, new, kw))
        return await fk.ledger_guard.write(b, key, new, **kw)


def run(k, prs, *a, **kw):
    lines = []
    rc = merged_to_5.main(["--kv", "--prs", PRS] + list(a), opener=lambda by: k, out=lines.append)
    return rc, "\n".join(lines)


_d = tempfile.mkdtemp(prefix="t2198_")
PRS = os.path.join(_d, "prs.json")


def put(prs):
    Path(PRS).write_text(json.dumps(prs))
    return prs


class Base(unittest.TestCase):
    def setUp(self):
        self._orig_close = kv_ledger.KVLedger.close
        kv_ledger.KVLedger.close = lambda s: None      # the fake is reused after main(); the test closes nothing real
        self.addCleanup(setattr, kv_ledger.KVLedger, "close", self._orig_close)

    def kv(self, rows, approved=(HEAD,)):
        k = fk.kvl(rows)
        k.guard = Guard(approved)
        return k


class Move(Base):
    def test_a_merged_pr_on_the_exact_head_moves_the_row_to_5(self):
        k = self.kv({"1": krow()})
        put({"1": rec()})
        rc, text = run(k, None, "--apply")
        r = k.bucket.row("1")
        self.assertEqual((rc, r["stage"], k.bucket.updates), (0, 5, ["1"]))
        self.assertEqual((r["gh_state"]["pr"], r["gh_state"]["pr_state"], r["gh_state"]["head_sha"], r["gh_state"]["merge_sha"]), (7, "merged", HEAD, MSHA))
        self.assertEqual(len([x for x in text.splitlines() if x.startswith("applied 1:")]), 1)
        self.assertIn("PR 7 MERGED on head " + HEAD, text)
        self.assertIn("PR 7 MERGED on head %s" % HEAD, k.guard.calls[0][2]["reason"])      # the reason line the guard logs names the PR and the head

    def test_no_evidence_means_no_move(self):
        cases = {
            "no PR on the row": (krow(pr=None), rec()),
            "open PR": (krow(), rec(state="OPEN")),
            "closed not merged": (krow(), rec(state="CLOSED")),
            "head differs from the row's head": (krow(gh_state={"pr": 7, "head_sha": "d" * 40}), rec()),
        }
        for name, (row, r) in cases.items():
            with self.subTest(name):
                k = self.kv({"1": row})
                put({"1": r})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (1, [], 2), text)
                self.assertIn("REFUSED 1:", text)
        k = self.kv({"1": krow()})                      # a stored PR that is not the row's pr
        put({"1": rec(pr=8)})
        self.assertEqual((run(k, None, "--apply")[0], k.bucket.updates), (1, []))

    def test_an_unreadable_pr_state_is_not_checked(self):
        reads = {"an error": {"error": "timeout after 30s"}, "not an object": "HTTP 502", "partial: no state": {"pr": 7}, "partial: no merge time": rec(merged_at=None), "no data at all": None}
        for name, r in reads.items():
            with self.subTest(name):
                k = self.kv({"1": krow()})
                put({"1": r} if r is not None else {})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), text)
                self.assertIn("NOT CHECKED: 1:", text)
                self.assertNotIn("applied", text)

    def test_dry_by_default_and_a_repeat_is_a_duplicate(self):
        k = self.kv({"1": krow()})
        put({"1": rec()})
        rc, text = run(k, None)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, [], 2))
        self.assertIn("dry run 1: would move", text)
        self.assertEqual(run(k, None, "--apply")[0], 0)
        rev = k.bucket.rev
        rc, text = run(k, None, "--apply", "--ticket", "1")
        self.assertEqual((rc, k.bucket.rev, k.bucket.updates), (0, rev, ["1"]))
        self.assertIn("1: duplicate, already at engine stage 5", text)
        self.assertEqual(len(k.guard.calls), 1)      # the only write ever made went through guard.write

    def test_a_guard_refusal_is_reported_and_not_bypassed(self):
        before = hashlib.sha256(Path(GUARD_FILE).read_bytes()).hexdigest()
        k = self.kv({"1": krow()})
        async def refuse(*a, **kw):
            raise fk.ledger_guard.Stage7GateRefused("the guard has no stage 2 to 5 move")
        k.guard = type("G", (), {"write": staticmethod(refuse), "DirectWriteRefused": fk.ledger_guard.DirectWriteRefused})()
        put({"1": rec()})
        rc, text = run(k, None, "--apply")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2))
        self.assertIn("NOT CHECKED: 1: the guard did not take the move", text)
        self.assertIn("Stage7GateRefused: the guard has no stage 2 to 5 move", text)      # the guard's own words
        self.assertIn("change for Alan: the guard's merge_gate must accept a write to engine 5 from engine 2", text)
        self.assertEqual(hashlib.sha256(Path(GUARD_FILE).read_bytes()).hexdigest(), before)      # no guard edit
        src = Path(merged_to_5.__file__).read_text()
        self.assertEqual([w for w in ("put(", ".update(", "create(", "purge(") if w in src], [])      # guard.write is the only write

    def test_no_gate_is_waived_and_a_missing_read_approve_is_not_checked(self):
        k = self.kv({"1": krow()}, approved=())      # no counted READ APPROVE on that head
        put({"1": rec()})
        rc, text = run(k, None, "--apply")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2))
        self.assertIn("NOT CHECKED: 1:", text)
        self.assertIn("read on the final head", text)
        k2 = self.kv({"1": krow()})                  # CI not success on the stored data: stopped by the tool before the guard
        put({"1": rec(checks=[["Bifrost CI", "failure", 1700000000], ["Scan", "success", 1700000001]])})
        rc, text = run(k2, None, "--apply")
        self.assertEqual((rc, k2.bucket.updates, k2.guard.calls), (2, [], []))
        self.assertIn("NOT CHECKED: 1:", text)
        k3 = self.kv({"1": krow()})                  # no Scan run: the same
        put({"1": rec(checks=[["Bifrost CI", "success", 1700000000]])})
        self.assertEqual((run(k3, None, "--apply")[0], k3.bucket.updates), (2, []))

    def test_hostile_pr_and_head_values_are_refused(self):
        hostile_pr = ["", None, 7.5, "7", [7], True, 0]
        hostile_head = ["", None, "abc1234", "C" * 40, "g" * 40, [HEAD], True]
        self.assertEqual((len(hostile_pr), len(hostile_head)), (7, 7))
        for v in hostile_pr:
            with self.subTest(row_pr=v):
                k = self.kv({"1": krow(pr=v)})
                put({"1": rec()})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates), (1, []), text)
                self.assertIn("REFUSED 1:", text)
        for v in hostile_pr[:-1]:
            with self.subTest(stored_pr=v):
                k = self.kv({"1": krow()})
                put({"1": rec(pr=v)})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates), (1, []), text)
        for v in hostile_head:
            with self.subTest(stored_head=v):
                k = self.kv({"1": krow()})
                put({"1": rec(head_sha=v)})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates), (1, []), text)
                self.assertIn("REFUSED 1:", text)
            with self.subTest(row_head=v):
                if v is None:
                    continue      # no recorded head on the row is the normal case
                k = self.kv({"1": krow(gh_state={"pr": 7, "head_sha": v})})
                put({"1": rec()})
                rc, text = run(k, None, "--apply")
                self.assertEqual((rc, k.bucket.updates), (1, []), text)


class Sweep(unittest.TestCase):
    """Rows and stubs of test_g11_sweep_tick."""
    def test_the_sweep_goes_live_only_with_allowed_and_state(self):
        from tests import test_g11_sweep_tick as t
        sd = tempfile.mkdtemp(prefix="t2198s_")
        Path(sd, "issue-comments.json").write_text("{}")
        rows = {"1": t.row(2, entered=None)}
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": t.NOW}]}
        old = sweep_tick.ALLOWED
        self.addCleanup(setattr, sweep_tick, "ALLOWED", old)
        self.assertEqual(sweep_tick.ALLOWED, frozenset())      # ships empty: no implicit allow
        st = os.path.join(sd, "state.json")

        def call(*extra):
            kv, lines = t.Stub(rows), []
            rc = sweep_tick.main(["--state-dir", sd, "--controls", sd] + list(extra), opener=lambda by: kv, gather=t.read, verify=t.good, now=t.NOW, out=lines.append, env={}, events=ev)
            return rc, lines, kv
        for name, extra in (("no ALLOWED", ["--apply", "--state", st]), ("no --state", ["--apply", "--allowed", "act:baseline"]), ("neither", ["--apply"])):
            with self.subTest(name):
                rc, lines, kv = call(*extra)
                self.assertEqual((rc, kv.guard.calls), (2, []), lines)
                self.assertTrue(any(l.startswith("NOT CHECKED: --apply needs") for l in lines), lines)
        rc, lines, kv = call()      # dry stays the default
        self.assertEqual(kv.guard.calls, [])
        rc, lines, kv = call("--apply", "--state", st, "--allowed", "act:baseline")      # both given: live, the one allowed write
        self.assertEqual(sorted(c[0] for c in kv.guard.calls), ["1"])
        self.assertIn("shadow=False", lines[-1])


if __name__ == "__main__":
    unittest.main()
