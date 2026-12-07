"""Row 2198: tools/merged_to_5.py moves a stage 2 row whose PR is MERGED on its exact head to 5 through the guard; tools/sweep_tick.py goes live only with an explicit ALLOWED and --state.
Fake bucket under the real KVLedger and the tower-ref guard (tests/kvfake_merge.py); no live KV, no GitHub."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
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


def run_tool(k, prs, *flags, reads=None, raw=None):
    """main() on a stub opener, the PR data in a temp file, the guard's Keeper data given. -> (rc, output lines)."""
    with tempfile.TemporaryDirectory() as d:
        pf = os.path.join(d, "prs.json")
        Path(pf).write_text(json.dumps(prs) if raw is None else raw)
        ks = os.path.join(d, "keeper.json")
        Path(ks).write_text(json.dumps({"reads": {"by_cid": reads or {}}, "closed_prs": {}}))
        buf = io.StringIO()
        with mock.patch.object(fk.ledger_guard, "KEEPER_STATE", ks), mock.patch.object(fk.ledger_guard, "wo_reads", lambda pr, path=None: []), mock.patch.object(fk.ledger_guard, "LOG", os.path.join(d, "l.log")), mock.patch.object(fk.ledger_guard, "KEYLOG", os.path.join(d, "k.log")), contextlib.redirect_stdout(buf):
            rc = m5.main(["--kv", "--prs", pf, *flags], opener=lambda by: k)
        return rc, buf.getvalue().splitlines()


APPROVE = {"3": [[7, HEAD[:8], "APPROVE"]]}


def imports_guard(path):
    """AST scan: True when the file imports any module whose name holds ledger_guard"""
    import ast
    for n in ast.walk(ast.parse(Path(path).read_text())):
        names = [a.name for a in n.names] + [a.asname or "" for a in n.names] if isinstance(n, ast.Import) else ([n.module or ""] + [a.name for a in n.names] if isinstance(n, ast.ImportFrom) else [])
        if any("ledger_guard" in x for x in names):
            return True
    return False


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
        self.assertFalse(imports_guard(m5.__file__))      # the tool never imports or edits the guard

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


class MergedTo5Fixes(unittest.TestCase):
    """Findings of the PR #1031 reads: crashes (C1-C4) and PR-to-row ties (T1-T6)."""

    def nc(self, rows, prs, *flags, reads=APPROVE, stage_of=None):
        k = guarded(rows)
        rc, out = run_tool(k, prs, *flags, reads=reads)
        self.assertEqual(k.bucket.updates, [], out)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), out)
        self.assertFalse(any("MOVED" in x for x in out), out)
        self.assertFalse(any("Traceback" in x for x in out), out)
        return out

    def test_non_dict_row_is_not_checked_not_traceback(self):
        for bad in (None, [], "s", 7, 1.5, True):
            out = self.nc({"1": bad}, {"7": rec()}, "--apply")
            self.assertTrue(any("ticket 1" in x for x in out), bad)

    def test_surrogate_ticket_id_prints(self):
        k = guarded({})
        k.rows = lambda: {"\ud800": krow(pr=None)}
        rc, out = run_tool(k, {})
        self.assertEqual(rc, 0)
        self.assertTrue(any("refused" in x for x in out))

    def test_main_rows_not_dict_not_checked(self):
        for bad in ([], None, [1]):
            k = guarded({})
            k.rows = lambda bad=bad: bad
            rc, out = run_tool(k, {"7": rec()}, "--apply")
            self.assertEqual(rc, 2, bad)
            self.assertTrue(out and out[0].startswith("NOT CHECKED"), bad)
        with tempfile.TemporaryDirectory() as d:
            pf = os.path.join(d, "p.json")
            Path(pf).write_text("{}")
            k = guarded({})
            k.rows = lambda: {1: krow()}
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = m5.main(["--kv", "--prs", pf], opener=lambda by: k)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED", buf.getvalue())

    def test_checks_entries_not_lists_not_checked(self):
        bad = {"entry not list": [1, None], "entry empty": [[]], "entry dict": [{}], "entry 2 long": [["a", "b"]], "entry non str": [[1, "b", "c"]],
               "repo not str": None, "repo newline": "insyncalan/bifrost-2.0\n", "no tz": "2026-12-01T10:00:00", "year 1": "0001-01-01T00:00:00Z"}
        for name, v in bad.items():
            if name.startswith("repo"):
                r = rec(repo=v)
            elif name in ("no tz", "year 1"):
                r = rec(merged_at=v)
            else:
                r = rec(checks=v)
            for flags in ((), ("--apply",)):
                self.nc({"1": krow()}, {"7": r}, *flags)

    def test_two_rows_same_pr_both_not_checked(self):
        k = guarded({"1": krow(), "2": krow(row=2)})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"], k.bucket.row("2")["stage"]), (2, [], 2, 2))
        self.assertTrue(any("PR 7 claimed by rows 1, 2" in x for x in out), out)
        self.assertIn("moved=0", out[-1])

    def test_row_pr_differs_from_gh_state_pr_not_checked(self):
        for g in (8, None, "7", True, 7.0):
            row = krow()
            row["gh_state"]["pr"] = g
            self.nc({"1": row}, {"7": rec()}, "--apply")

    def test_record_pr_field_differs_from_key_not_checked(self):
        self.nc({"1": krow()}, {"7": rec(pr=8)}, "--apply")
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec(pr=7)}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.row("1")["stage"]), (0, 5))

    def test_repo_mismatch_not_checked(self):
        row = krow()
        row["gh_state"]["repo"] = "insyncalan/clark"
        self.nc({"1": row}, {"7": rec()}, "--apply")
        self.nc({"1": krow()}, {"7": rec(repo=None)}, "--apply")

    def test_dry_and_apply_agree_on_foreign_repo(self):
        row = krow()
        row["gh_state"]["repo"] = "evil/x"
        for flags in ((), ("--apply",)):
            self.nc({"1": row}, {"7": rec(repo="evil/x")}, *flags)
            self.nc({"1": krow()}, {"7": rec(repo="evil/x")}, *flags)

    def test_stage2_row_with_pr_held_by_stage5_row_not_checked(self):
        for held in (5, 6):
            k = guarded({"1": krow(), "2": krow(row=2, stage=held, pr=7)})
            rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), held)
            self.assertTrue(any(x.startswith("NOT CHECKED") and "PR 7" in x for x in out), held)

    def test_duplicate_pr_key_in_file_not_checked(self):
        k = guarded({"1": krow()})
        with tempfile.TemporaryDirectory() as d:
            pf = os.path.join(d, "p.json")
            Path(pf).write_text('{"7": {"state": "OPEN"}, "7": ' + json.dumps(rec()) + "}")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = m5.main(["--kv", "--prs", pf, "--apply"], opener=lambda by: k)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED", buf.getvalue())


class MergedTo5Extra(unittest.TestCase):
    """Extra findings X1-X9 of the PR #1031 reads."""

    def test_evidence_flag_refuses_stage_1_3_4R(self):
        rules = me.back_move.load_rules()
        for s in (0, "none", 1, 3, "4R"):
            self.assertFalse(me.merge_allowed(rules, s, False, True), s)
        self.assertTrue(me.merge_allowed(rules, 2, False, True))
        for bad in (1, "yes", None, False, [1]):
            self.assertFalse(me.merge_allowed(rules, 2, False, bad), bad)

    def env_for(self, **ev):
        e = me.build_envelope({"pr": 7, "sha": MSHA, "merged_by": "t", "ts": 1780000000, "outside_pipeline": False, "title": None, "ticket": "1", "merged_at": "2026-12-01T10:00:00Z", "head_sha": HEAD, "merge_sha": MSHA, "checks": CHECKS}, {"ticket": "1"}, "1")
        e["event"]["merged_pr_evidence"] = True
        e["event"].update(ev)
        return e

    def test_kv_plan_evidence_head_mismatch_not_checked(self):
        rules = me.back_move.load_rules()
        e = self.env_for()
        e["event"]["gh_state_facts"]["head_sha"] = "d" * 40
        with self.assertRaises(kv_ledger.NotChecked):
            me.kv_plan(krow(), e, rules)
        new, _ = me.kv_plan(krow(), self.env_for(), rules)
        self.assertEqual(new["stage"], 5)

    def test_kv_plan_evidence_head_none_not_checked(self):
        rules = me.back_move.load_rules()
        e = self.env_for()
        e["event"]["gh_state_facts"]["head_sha"] = None
        with self.assertRaises(kv_ledger.NotChecked):
            me.kv_plan(krow(), e, rules)
        with self.assertRaises(kv_ledger.NotChecked):
            me.kv_plan(krow(head=None), self.env_for(), rules)

    def test_kv_plan_truthy_non_true_evidence_refused(self):
        rules = me.back_move.load_rules()
        for bad in (1, "yes", [1]):
            e = self.env_for()
            e["event"]["merged_pr_evidence"] = bad
            with self.assertRaises(kv_ledger.NotChecked):
                me.kv_plan(krow(), e, rules)

    def test_failed_or_missing_scan_is_not_moved(self):
        cases = {"scan failed": [["Bifrost CI", "success", 1], ["Scan", "failure", 2]], "no scan": [["Bifrost CI", "success", 1]],
                 "ci failed": [["Bifrost CI", "failure", 1], ["Scan", "success", 2]], "no ci": [["Scan", "success", 2]],
                 "scan rerun failed last": [["Scan", "success", 1], ["Bifrost CI", "success", 2], ["Scan", "failure", 3]]}
        for name, ck in cases.items():
            k = guarded({"1": krow()})
            rc, out = run_tool(k, {"7": rec(checks=ck)}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), name)

    def test_dry_run_does_not_claim_a_row_the_guard_refuses(self):
        for reads in ({}, {"3": [[7, "d" * 8, "APPROVE"]]}, {"3": [[8, HEAD[:8], "APPROVE"]]}, {"3": [[7, HEAD[:8], "CHANGES"]]}):
            for flags in ((), ("--apply",)):
                k = guarded({"1": krow()})
                rc, out = run_tool(k, {"7": rec()}, *flags, reads=reads)
                self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), (reads, flags))
                self.assertFalse(any("WOULD MOVE" in x or "MOVED" in x for x in out), (reads, flags))
                self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), (reads, flags))
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual(rc, 0)
        self.assertTrue(any(x.startswith("WOULD MOVE") for x in out))
        self.assertTrue(any("guard's stage 7 check was run read only" in x for x in out))

    def test_marker_reason_names_pr_and_head(self):
        k = guarded({"1": krow()})
        seen = []
        orig = k.guard.write

        async def spy(*a, **kw):
            seen.append(kw.get("reason"))
            return await orig(*a, **kw)
        k.guard = mock.Mock(write=spy, stage7_check=k.guard.stage7_check)
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual(rc, 0, out)
        self.assertEqual(seen, ["merge of PR 7 (%s) on head %s" % (MSHA, HEAD[:8])])

    def test_future_merged_at_is_not_checked(self):
        for fut in ("2099-01-01T00:00:00Z", "2100-06-01T00:00:00+04:00"):
            k = guarded({"1": krow()})
            rc, out = run_tool(k, {"7": rec(merged_at=fut)}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), fut)

    def test_reason_text_pinned_in_refusals(self):
        k = guarded({"1": krow(pr=None)})
        rc, out = run_tool(k, {}, "--apply")
        self.assertIn("ticket 1: refused: no PR on the row", out)
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec(state="OPEN")}, "--apply")
        self.assertIn("ticket 1: refused: PR 7 is OPEN, not MERGED", out)
        rc, out = run_tool(k, {"7": rec(head_sha="d" * 40)}, "--apply")
        self.assertIn("ticket 1: refused: PR 7 merged on head %s, the row head is %s" % ("d" * 40, HEAD), out)
        k = guarded({"1": krow(pr=0)})
        rc, out = run_tool(k, {}, "--apply")
        self.assertTrue(any(x.startswith("ticket 1: refused: the row pr 0 is not a whole number") for x in out), out)

    def test_the_tool_never_imports_the_guard_by_ast(self):
        import tempfile as tf
        with tf.TemporaryDirectory() as d:
            f = os.path.join(d, "x.py")
            Path(f).write_text("def f():\n    import ledger_guard\n")
            self.assertTrue(imports_guard(f))
            Path(f).write_text("from tower import ledger_guard as g\n")
            self.assertTrue(imports_guard(f))
            Path(f).write_text("x = 'import ledger_guard'\n")
            self.assertFalse(imports_guard(f))
        self.assertFalse(imports_guard(m5.__file__))
        self.assertFalse(imports_guard(me.__file__))

    def test_allowed_without_apply_is_validated_in_dry(self):
        with tempfile.TemporaryDirectory() as d:
            lines = []
            rc = sweep_tick.main(["--state-dir", d, "--allowed", "bad:x"], opener=lambda by: Stub(), out=lines.append, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
            self.assertEqual(rc, 2)
            self.assertTrue(lines and lines[0].startswith("NOT CHECKED") and "bad:x" in lines[0], lines)
            lines.clear()
            rc = sweep_tick.main(["--state-dir", d, "--allowed", "act:ok"], opener=lambda by: Stub(), out=lines.append, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
            self.assertEqual(rc, 0, lines)


class MergedTo5Second(unittest.TestCase):
    """Findings of the second read (hostile reads 1 to 3 of PR head 3e7e9f42)."""

    def test_a_huge_check_ts_is_not_checked_and_does_not_abort_the_run(self):
        k = guarded({"1": krow(), "2": krow(row=2, pr=8)})
        bad = rec(checks=[["Bifrost CI", "success", 10 ** 400], ["Scan", "success", 2]])
        rc, out = run_tool(k, {"7": rec(), "8": bad}, "--apply", reads={"3": [[7, HEAD[:8], "APPROVE"], [8, HEAD[:8], "APPROVE"]]})
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 2") for x in out), out)
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("2")["stage"], k.bucket.updates), (5, 2, ["1"]))
        self.assertTrue(any(x.startswith("merged-to-5 apply") for x in out), out)

    def test_equal_ts_runs_with_different_conclusions_are_not_checked(self):
        for name in ("Bifrost CI", "Scan"):
            other = "Scan" if name == "Bifrost CI" else "Bifrost CI"
            for pair in (["failure", "success"], ["success", "failure"]):
                ck = [[name, pair[0], 5], [name, pair[1], 5], [other, "success", 2]]
                k = guarded({"1": krow()})
                rc, out = run_tool(k, {"7": rec(checks=ck)}, "--apply", reads=APPROVE)
                self.assertEqual((rc, k.bucket.updates), (2, []), (name, pair, out))

    def test_unreadable_check_ts_is_not_checked(self):
        for bad in ("zzz", "nan", "inf", "1e400", " "):
            k = guarded({"1": krow()})
            rc, out = run_tool(k, {"7": rec(checks=[["Bifrost CI", "success", bad], ["Scan", "success", 2]])}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates), (2, []), (bad, out))

    def test_a_run_ts_in_the_future_is_not_checked(self):
        ck = [["Bifrost CI", "success", 1], ["Scan", "failure", 1764583200], ["Scan", "success", 1764583100000]]
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec(checks=ck)}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)

    def test_a_row_at_stage_3_with_the_same_pr_makes_the_stage_2_row_not_checked(self):
        for st in (0, 1, 3, 4):
            k = guarded({"1": krow(), "2": krow(row=2, stage=st, pr=7)})
            rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), (st, out))
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") and "PR 7" in x for x in out), (st, out))

    def test_record_pr_true_is_not_checked(self):
        k = guarded({"1": krow(pr=1)})
        rc, out = run_tool(k, {"1": rec(pr=True)}, "--apply", reads={"3": [[1, HEAD[:8], "APPROVE"]]})
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("names PR True" in x for x in out), out)

    def test_dry_without_a_guard_check_exits_2(self):
        k = guarded({"1": krow()})
        k.guard = types.SimpleNamespace()      # an opened ledger with no stage7_check
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("NOT consulted" in x for x in out), out)

    def test_dry_footer_says_not_consulted_when_the_guard_gate_does_not_apply(self):
        k = guarded({"1": krow()})
        with mock.patch.object(fk.ledger_guard, "stage7_check", lambda *a, **kw: (None, None)):
            rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any("NOT consulted" in x for x in out), out)
        self.assertFalse(any("run read only" in x for x in out), out)

    def test_missing_read_approve_text_does_not_ask_alan_for_a_guard_change(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec()}, reads={})
        line = [x for x in out if x.startswith("NOT CHECKED")]
        self.assertEqual((rc, len(line)), (2, 1), out)
        self.assertIn("dry: the guard would refuse", line[0])
        self.assertNotIn("change for Alan", line[0])

    def test_duplicate_pr_key_is_refused_even_with_read_approve(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, raw='{"7": {"state": "OPEN"}, "7": ' + json.dumps(rec()) + "}")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 2), out)
        self.assertTrue(any("duplicate key" in x for x in out), out)

    def test_stage_1_3_4_rows_with_a_merged_pr_are_not_moved(self):
        for st in (1, 3, 4):
            k = guarded({"1": krow(stage=st)})
            rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, [], st), (st, out))
            self.assertFalse(any("NOT CHECKED" in x or "MOVED" in x for x in out), (st, out))

    def test_sweep_without_state_dir_is_refused(self):
        opened = []
        with contextlib.redirect_stderr(io.StringIO()):
            rc = sweep_tick.main(["--apply", "--allowed", "act:x"], opener=lambda by: opened.append(by) or Stub(), out=lambda l: None, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
        self.assertEqual((rc, opened), (1, []))      # argparse refuses: --state-dir has no default (exit 1 as before)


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
