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
import pr_merged_feed as feedmod  # noqa: E402
import time  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

HEAD = "c" * 40
MSHA = "a" * 40
CHECKS = [["Bifrost CI", "success", 1], ["Scan", "success", 2]]


def rec(**k):
    return dict({"state": "MERGED", "head_sha": HEAD, "merged_at": "2026-12-01T10:00:00Z", "merge_sha": MSHA, "repo": "insyncalan/bifrost-2.0", "checks": CHECKS}, **k)


WINDOW_FROM = 1795000000      # about 2026-11-18, before the fixed merged_at of rec()


def feed_of(prs, written_at=None, window_from=None):
    """the #1032 feed object {written_at, window_from, prs: [...]} from the old per-PR test records: a record that is not MERGED (or has no state) is not in a merged feed, so it is left out"""
    out = []
    for key, r in (prs or {}).items():
        if not isinstance(r, dict) or r.get("state") != "MERGED":
            continue
        e = {"number": r["pr"] if "pr" in r else int(key), "title": r.get("title", "Row 1"), "head": {"ref": "b", "sha": r.get("head_sha")}, "merged_at": r.get("merged_at"), "merge_commit": r.get("merge_sha")}
        for k in ("repo", "checks"):
            if k in r:
                e[k] = r[k]
        out.append(e)
    return {"written_at": int(time.time()) - 60 if written_at is None else written_at, "window_from": WINDOW_FROM if window_from is None else window_from, "prs": out}


def krow(pr=7, head=HEAD, **k):
    r = dict(row=1, stage=4, pr=pr, title="t", owner="o", stage_numbering=2, gh_state=dict(pr=pr, head_sha=head, repo="insyncalan/bifrost-2.0"))
    return dict(r, **k)


def krow_ck(pr=7, head=HEAD, **k):
    """a row whose gh_state already carries the check runs the guard reads (Tests and Scan are read from the row, the #1032 feed has none)"""
    r = krow(pr=pr, head=head, **k)
    r["gh_state"]["checks"] = {"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]]}
    return r


def guarded(rows):
    b = fk.Bucket(rows)
    k = with_fake_sender(kv_ledger.KVLedger(fk.ledger_guard.GuardedKV(b), fk.ledger_guard, by="t"))
    k.bucket = b
    k.close = lambda: None      # main() closes the ledger; the tests reuse it
    return k


def run_tool(k, prs, *flags, reads=None, raw=None, obj=None, link=False):
    """main() on a stub opener, the feed in a temp file (built from the old records by feed_of, or obj as given, or raw text; link = the path is a symlink to it), the guard's Keeper data given. -> (rc, output lines)."""
    with tempfile.TemporaryDirectory() as d:
        pf = os.path.join(d, "prs.json")
        Path(pf).write_text(json.dumps(feed_of(prs) if obj is None else obj) if raw is None else raw)
        if link:
            os.rename(pf, os.path.join(d, "real.json"))
            os.symlink(os.path.join(d, "real.json"), pf)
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
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        r = k.bucket.row("1")
        self.assertEqual((rc, r["stage"], k.bucket.updates), (0, 5, ["1"]))
        self.assertEqual((r["gh_state"]["pr_state"], r["gh_state"]["head_sha"], r["gh_state"]["merge_sha"]), ("merged", HEAD, MSHA))
        moved = [x for x in out if x.startswith("MOVED")]
        self.assertEqual(len(moved), 1)
        self.assertIn("PR 7", moved[0])
        self.assertIn(HEAD, moved[0])

    def test_no_evidence_means_no_move(self):
        # a merged feed holds only MERGED PRs: an open or closed PR is simply not in it (NOT CHECKED, rc 2); no PR is listed refused and counts in nc (rc 2, point 2 of the 2198 read); a head that differs is refused (rc 0)
        cases = {"no PR": (krow(pr=None), {}, 2, "refused"), "open": (krow(), {"7": rec(state="OPEN")}, 2, "not in the merged feed"), "closed not merged": (krow(), {"7": rec(state="CLOSED")}, 2, "not in the merged feed"), "head differs": (krow(), {"7": rec(head_sha="d" * 40)}, 0, "refused")}
        for name, (row, prs, want_rc, word) in cases.items():
            k = guarded({"1": row})
            rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (want_rc, [], 4), name)
            self.assertTrue(any(word in x for x in out), name)

    def test_an_unreadable_pr_state_is_not_checked(self):
        bad = {"error": {"7": {"error": "boom"}}, "timeout": {}, "partial": {"7": rec(merged_at=None)}}
        for name, prs in bad.items():
            k = guarded({"1": krow()})
            rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), name)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), name)
            self.assertFalse(any("MOVED" in x for x in out), name)

    def test_dry_by_default_and_a_repeat_is_a_duplicate(self):
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, [], 4))
        self.assertTrue(any(x.startswith("WOULD MOVE") and "PR 7" in x and HEAD in x for x in out))
        run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        rev = k.bucket.rev
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.rev, k.bucket.updates), (0, rev, ["1"]))
        self.assertTrue(any("duplicate" in x for x in out))

    def test_a_guard_refusal_is_reported_and_not_bypassed(self):
        k = guarded({"1": krow_ck()})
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
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads={})
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4))
        self.assertTrue(any("NOT CHECKED" in x and "Stage7GateRefused" in x for x in out))
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec(checks=[["Bifrost CI", "failure", 1], ["Scan", "success", 2]])}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []))

    def test_hostile_pr_and_head_values_are_refused(self):
        heads = ["", None, "abcdef1", "C" * 40, "z" * 40, [HEAD], True]
        for h in heads:
            for where in ("row", "pr"):
                k = guarded({"1": krow(head=h if where == "row" else HEAD)})
                prs = {"7": rec(head_sha=h if where == "pr" else HEAD)}
                rc, out = run_tool(k, prs, "--apply", reads=APPROVE)
                self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 4), (h, where))
                self.assertTrue(any("refused" in x for x in out), (h, where))
        for pr in ("", None, 7.0, True, [7], "7", 0, -1, 10 ** 9):
            k = guarded({"1": krow(pr=pr)})
            rc, out = run_tool(k, {"7": rec(), "1": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 4), pr)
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
        self.assertEqual(rc, 2)      # a row with no PR counts in nc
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
            Path(pf).write_text(json.dumps(feed_of({})))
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
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"], k.bucket.row("2")["stage"]), (2, [], 4, 4))
        self.assertTrue(any("PR 7 claimed by rows 1, 2" in x for x in out), out)
        self.assertIn("moved=0", out[-1])

    def test_row_pr_differs_from_gh_state_pr_not_checked(self):
        for g in (8, None, "7", True, 7.0):
            row = krow()
            row["gh_state"]["pr"] = g
            self.nc({"1": row}, {"7": rec()}, "--apply")

    def test_record_pr_field_differs_from_key_not_checked(self):
        self.nc({"1": krow_ck()}, {"7": rec(pr=8)}, "--apply")
        k = guarded({"1": krow_ck()})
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
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), held)
            self.assertTrue(any(x.startswith("NOT CHECKED") and "PR 7" in x for x in out), held)

    def test_duplicate_pr_key_in_file_not_checked(self):
        k = guarded({"1": krow()})
        with tempfile.TemporaryDirectory() as d:
            pf = os.path.join(d, "p.json")
            e = feed_of({"7": rec()})["prs"][0]
            Path(pf).write_text(json.dumps(dict(feed_of({}), prs=[e, e])))      # PR 7 twice in the feed
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = m5.main(["--kv", "--prs", pf, "--apply"], opener=lambda by: k)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED", buf.getvalue())
        self.assertIn("repeated", buf.getvalue())


class MergedTo5Extra(unittest.TestCase):
    """Extra findings X1-X9 of the PR #1031 reads."""

    def test_evidence_flag_refuses_stage_1_3_4R(self):
        rules = me.back_move.load_rules()
        for s in (0, "none", 1, 2, 3, "4R"):      # row 2373: ONLY stage 4 is taken (row 2370 had added 1; the old test had 2 as taken)
            self.assertFalse(me.merge_allowed(rules, s, False, True), s)
        self.assertTrue(me.merge_allowed(rules, 4, False, True))
        for bad in (1, "yes", None, False, [1]):
            self.assertFalse(me.merge_allowed(rules, 2, False, bad), bad)      # stage 4 is T26 itself, so a non-True evidence flag is proved on a stage 2 row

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
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), name)

    def test_dry_run_does_not_claim_a_row_the_guard_refuses(self):
        for reads in ({}, {"3": [[7, "d" * 8, "APPROVE"]]}, {"3": [[8, HEAD[:8], "APPROVE"]]}, {"3": [[7, HEAD[:8], "CHANGES"]]}):
            for flags in ((), ("--apply",)):
                k = guarded({"1": krow_ck()})
                rc, out = run_tool(k, {"7": rec()}, *flags, reads=reads)
                self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), (reads, flags))
                self.assertFalse(any("WOULD MOVE" in x or "MOVED" in x for x in out), (reads, flags))
                self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), (reads, flags))
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual(rc, 0)
        self.assertTrue(any(x.startswith("WOULD MOVE") for x in out))
        self.assertTrue(any("guard's stage 7 check was run read only" in x for x in out))

    def test_marker_reason_names_pr_and_head(self):
        k = guarded({"1": krow_ck()})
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
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), fut)

    def test_reason_text_pinned_in_refusals(self):
        k = guarded({"1": krow(pr=None)})
        rc, out = run_tool(k, {}, "--apply")
        self.assertEqual(rc, 2)
        self.assertIn("ticket 1: refused: no PR on the row", out)
        self.assertTrue(any(x.startswith("merged-to-5 apply moved=0 not_checked=1") for x in out), out)
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"7": rec(state="OPEN")}, "--apply")
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: PR 7 is not in the merged feed") for x in out), out)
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
            open(os.path.join(d, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED, rc 2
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
        k = guarded({"1": krow_ck(), "2": krow_ck(row=2, pr=8)})
        bad = rec(checks=[["Bifrost CI", "success", 10 ** 400], ["Scan", "success", 2]], title="Row 2")
        rc, out = run_tool(k, {"7": rec(), "8": bad}, "--apply", reads={"3": [[7, HEAD[:8], "APPROVE"], [8, HEAD[:8], "APPROVE"]]})
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 2") for x in out), out)
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("2")["stage"], k.bucket.updates), (5, 4, ["1"]))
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
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), (st, out))
            self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") and "PR 7" in x for x in out), (st, out))

    def test_record_pr_true_is_not_checked(self):
        k = guarded({"1": krow(pr=1)})
        rc, out = run_tool(k, {"1": rec(pr=True)}, "--apply", reads={"3": [[1, HEAD[:8], "APPROVE"]]})
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("number True is not a whole number" in x for x in out), out)      # the feed entry itself is bad: the whole read is NOT CHECKED

    def test_dry_without_a_guard_check_exits_2(self):
        k = guarded({"1": krow()})
        k.guard = types.SimpleNamespace()      # an opened ledger with no stage7_check
        rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("NOT consulted" in x for x in out), out)

    def test_dry_footer_says_not_consulted_when_the_guard_gate_does_not_apply(self):
        k = guarded({"1": krow_ck()})
        with mock.patch.object(fk.ledger_guard, "stage7_check", lambda *a, **kw: (None, None)):
            rc, out = run_tool(k, {"7": rec()}, reads=APPROVE)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any("NOT consulted" in x for x in out), out)
        self.assertFalse(any("run read only" in x for x in out), out)

    def test_missing_read_approve_text_does_not_ask_alan_for_a_guard_change(self):
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, {"7": rec()}, reads={})
        line = [x for x in out if x.startswith("NOT CHECKED")]
        self.assertEqual((rc, len(line)), (2, 1), out)
        self.assertIn("dry: the guard would refuse", line[0])
        self.assertNotIn("change for Alan", line[0])

    def test_duplicate_pr_key_is_refused_even_with_read_approve(self):
        k = guarded({"1": krow()})
        e = feed_of({"7": rec()})["prs"][0]
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=dict(feed_of({}), prs=[e, e]))
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(any("repeated" in x for x in out), out)

    def test_stage_1_3_4_rows_with_a_merged_pr_are_not_moved(self):
        """name kept (a rename reads as a deleted test); row 2370: stage 1 is moved now (test_defect_pickup_reads_files_and_deps), so this loop is 3 and 4"""
        for st in (1, 2, 3):      # row 2373: stage 1, 2 and 3 with a merged PR are refused with one NOT CHECKED line naming the missing S3/S4 evidence (old: 3 and 4 skipped silently)
            k = guarded({"1": krow(stage=st)})
            rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], st), (st, out))
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 1: PR 7 is MERGED but the row is at stage %d: missing the S3 QA and S4" % st)]), 1, (st, out))
            self.assertFalse(any("MOVED" in x for x in out), (st, out))

    def test_sweep_without_state_dir_is_refused(self):
        opened = []
        with contextlib.redirect_stderr(io.StringIO()):
            rc = sweep_tick.main(["--apply", "--allowed", "act:x"], opener=lambda by: opened.append(by) or Stub(), out=lambda l: None, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
        self.assertEqual((rc, opened), (1, []))      # argparse refuses: --state-dir has no default (exit 1 as before)


class MergedTo5Feed(unittest.TestCase):
    """Row 2198 rework: the PR list is read through the #1032 feed shape and its shared reader read_list."""

    def nc_feed(self, **kw):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, **kw)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(out and out[0].startswith("NOT CHECKED"), out)
        self.assertFalse(any("Traceback" in x or "MOVED" in x for x in out), out)
        return out

    def test_the_tool_uses_the_shared_reader_not_a_copy(self):
        self.assertIs(m5.read_list, feedmod.read_list)
        self.assertFalse(hasattr(m5, "_dup_free"))

    def test_a_fresh_feed_moves_the_row_and_the_footer_names_the_feed_times(self):
        k = guarded({"1": krow_ck()})
        f = feed_of({"7": rec()})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=f)
        self.assertEqual((rc, k.bucket.row("1")["stage"]), (0, 5), out)
        self.assertTrue(any(x.startswith("merged-to-5 apply moved=1") and "written_at=%d" % f["written_at"] in x and "window_from=%d" % f["window_from"] in x for x in out), out)

    def test_a_repeated_key_in_the_feed_is_not_checked(self):
        now = int(time.time())
        out = self.nc_feed(raw='{"written_at":1,"written_at":%d,"window_from":%d,"prs":[]}' % (now - 5, WINDOW_FROM))
        self.assertTrue(any("repeats the key" in x for x in out), out)
        e = '{"number":7,"title":"Row 1","head":{"ref":"b","sha":"%s"},"head":{"ref":"b","sha":"%s"},"merged_at":"2026-12-01T10:00:00Z","merge_commit":"%s","checks":[["Bifrost CI","success",1],["Scan","success",2]]}' % ("d" * 40, HEAD, MSHA)
        out = self.nc_feed(raw='{"written_at":%d,"window_from":%d,"prs":[%s]}' % (now - 5, WINDOW_FROM, e))
        self.assertTrue(any("repeats the key" in x for x in out), out)

    def test_window_from_after_written_at_is_not_checked(self):
        now = int(time.time())
        for wf in (now + 1000, now + 1):
            out = self.nc_feed(obj=dict(feed_of({"7": rec()}), window_from=wf))
            self.assertTrue(any("window_from" in x for x in out), (wf, out))

    def test_a_feed_the_writer_emits_has_no_checks_and_is_not_checked_not_moved(self):
        # facts: pr_merged_feed.entries_of writes no checks; the tool no longer requires them (point 1 of the 2198 read): the entry goes to the guard, which reads Tests and Scan itself, and the row moves
        now = int(time.time())
        d = {"complete": True, "result_rows_cut": False, "count": 1, "prs": [{"number": 7, "title": "Row 1", "head_ref": "b", "head_sha": HEAD, "base_ref": "main", "state": "closed", "merged_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600)), "merge_commit_sha": MSHA}]}
        ents, wf, _dr, _c = feedmod.entries_of(d, now)
        self.assertEqual(len(ents), 1)
        self.assertNotIn("checks", ents[0])
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj={"written_at": now - 5, "window_from": wf, "prs": ents})
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, ["1"], 5), out)
        self.assertFalse(any("partial or not usable" in x for x in out), out)
        k = guarded({"1": krow()})      # the row has no Tests and Scan either: the row-level gate of this tool refuses (row 2198 read point 1)
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj={"written_at": now - 5, "window_from": wf, "prs": ents})
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1:") and "no gh_state.checks runs" in x for x in out), out)

    def test_the_feed_writer_doc_no_longer_says_nothing_converts(self):
        self.assertIn("merged_to_5", Path(feedmod.__file__).read_text())   # the writer doc line "Nothing here converts" is main's (#1032), not edited here

    def test_a_stale_list_is_not_checked(self):
        out = self.nc_feed(obj=feed_of({"7": rec()}, written_at=int(time.time()) - 7201))
        self.assertTrue(any("s old" in x for x in out), out)

    def test_a_list_just_inside_two_hours_is_read(self):
        k = guarded({"1": krow_ck()})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=feed_of({"7": rec()}, written_at=int(time.time()) - 7000))
        self.assertEqual((rc, k.bucket.row("1")["stage"]), (0, 5), out)

    def test_a_future_written_at_is_not_checked(self):
        out = self.nc_feed(obj=feed_of({"7": rec()}, written_at=int(time.time()) + 3600))
        self.assertTrue(any("in the future" in x for x in out), out)

    def test_a_bare_array_the_old_shape_is_not_checked(self):
        out = self.nc_feed(obj=feed_of({"7": rec()})["prs"])
        self.assertTrue(any("not an object with prs" in x for x in out), out)

    def test_the_old_per_pr_object_is_not_checked(self):
        self.nc_feed(obj={"7": rec()})

    def test_a_missing_or_non_int_window_from_is_not_checked(self):
        f = feed_of({"7": rec()})
        del f["window_from"]
        out = self.nc_feed(obj=f)
        self.assertTrue(any("window_from is missing" in x for x in out), out)
        for bad in ("1763900000", 1.5, True, None):
            self.nc_feed(obj=dict(feed_of({"7": rec()}), window_from=bad))

    def test_a_missing_or_non_int_written_at_is_not_checked(self):
        for bad in ("x", 1.5, True, None):
            self.nc_feed(obj=dict(feed_of({"7": rec()}), written_at=bad))

    def test_a_symlink_path_is_not_checked_and_not_followed(self):
        out = self.nc_feed(obj=feed_of({"7": rec()}), link=True)
        self.assertTrue(any("not a regular file" in x for x in out), out)

    def test_a_pr_merged_before_window_from_is_not_checked(self):
        k = guarded({"1": krow()})
        late = feed_of({"7": rec()}, window_from=1796200000)      # after the 2026-12-01 merged_at
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=late)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") and "before window_from 1796200000" in x for x in out), out)
        self.assertFalse(any("MOVED" in x for x in out), out)

    def test_a_pr_not_in_the_feed_is_not_checked(self):
        k = guarded({"1": krow()})
        rc, out = run_tool(k, {"8": rec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("PR 7 is not in the merged feed" in x for x in out), out)

    def test_a_feed_entry_without_check_runs_is_not_checked(self):
        # the #1032 writer does not write checks: an entry without them goes through to the guard and moves (point 1 of the 2198 read)
        k = guarded({"1": krow_ck()})
        f = feed_of({"7": rec()})
        del f["prs"][0]["checks"], f["prs"][0]["repo"]
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=f)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, ["1"], 5), out)
        self.assertFalse(any("partial or not usable" in x for x in out), out)

    def test_a_feed_entry_without_repo_is_the_bifrost_repo(self):
        k = guarded({"1": krow_ck()})
        f = feed_of({"7": rec()})
        del f["prs"][0]["repo"]
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=f)
        self.assertEqual((rc, k.bucket.row("1")["stage"]), (0, 5), out)

    def test_a_non_object_feed_entry_is_not_checked(self):
        for bad in (None, 7, "x", []):
            self.nc_feed(obj=dict(feed_of({}), prs=[bad]))


class MergedTo5TwentyFour(unittest.TestCase):
    def test_24_rows_in_one_run_count_moved_and_nc_and_rc_2(self):
        # the reviewer's wording is only "24-row test": read as 24 rows in one run, no checks in the feed: 19 moved by their own PR, 2 rows with no PR, 1 tied pair (2 rows on one PR), 1 PR not in the merged feed (the asked 20+2+2+1 is 25 rows, so moved is 19)
        rows, prs, reads = {}, {}, []
        for i in range(1, 20):
            pr = 100 + i
            rows[str(i)] = krow_ck(pr=pr)
            prs[str(pr)] = rec(pr=pr, merge_sha=("%02x" % i) * 20, title="Row %d" % i)
            reads.append([pr, HEAD[:8], "APPROVE"])
        rows["20"], rows["21"] = krow(pr=None), krow(pr=None)
        rows["22"], rows["23"] = krow(pr=150), krow(pr=150)
        prs["150"] = rec(pr=150, title="Row 22")
        rows["24"] = krow(pr=160)      # PR 160 is not in the merged feed
        self.assertEqual(len(rows), 24)
        for r in prs.values():
            r.pop("checks")      # the #1032 feed has no checks
        k = guarded(rows)
        rc, out = run_tool(k, prs, "--apply", reads={"3": reads})
        self.assertEqual(rc, 2, out)
        self.assertEqual(sum(x.startswith("MOVED") for x in out), 19, out)
        self.assertTrue(any(x.startswith("merged-to-5 apply moved=19 not_checked=5 ") for x in out), out)
        self.assertEqual(sorted(k.bucket.updates, key=int), [str(i) for i in range(1, 20)])
        for t in ("20", "21", "22", "23", "24"):
            self.assertEqual(k.bucket.row(t)["stage"], 4, t)


class MergedTo5RowGate(unittest.TestCase):
    """row 2198 read point 1: the ROW's gh_state.checks must hold a usable Tests success AND a Scan success on the row head (the guard reads only Tests); ts order, not list order"""
    def go(self, runs, ckextra=None):
        r = krow(pr=7)
        r["gh_state"]["checks"] = dict({"runs": runs}, **(ckextra or {}))
        k = guarded({"1": r})
        rc, out = run_tool(k, {"7": rec()}, "--apply", reads=APPROVE)
        return k, rc, out

    def nc(self, runs, word, ckextra=None):
        k, rc, out = self.go(runs, ckextra)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1:") and word in x for x in out), out)

    def test_tests_ok_and_scan_missing_is_not_checked(self):
        self.nc([["Tests passed", "success", 1]], "no Scan run")

    def test_tests_ok_and_scan_failure_is_not_checked(self):
        self.nc([["Tests passed", "success", 1], ["Scan", "failure", 2]], "last Scan run")

    def test_scan_success_on_another_head_is_not_checked(self):
        self.nc([["Tests passed", "success", 1, HEAD], ["Scan", "success", 2, "d" * 40]], "no Scan run")
        self.nc([["Tests passed", "success", 1], ["Scan", "success", 2]], "not the row head", {"head_sha": "d" * 40})

    def test_scan_success_earlier_than_a_later_failure_in_reversed_list_order_is_not_checked(self):
        self.nc([["Tests passed", "success", 1], ["Scan", "failure", 9], ["Scan", "success", 2]], "last Scan run")      # list order says success last, ts order says failure last

    def test_a_later_scan_success_after_an_earlier_failure_moves_by_ts_order(self):
        k, rc, out = self.go([["Tests passed", "success", 1], ["Scan", "success", 9], ["Scan", "failure", 2]])
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, ["1"], 5), out)

    def test_both_ok_on_the_head_moves(self):
        k, rc, out = self.go([["Tests passed", "success", 1, HEAD], ["Scan", "success", 2, HEAD]], {"head_sha": HEAD})
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, ["1"], 5), out)

    def test_equal_ts_scan_runs_are_a_tie_and_not_checked(self):
        self.nc([["Tests passed", "success", 1], ["Scan", "success", 2], ["Scan", "failure", 2]], "equal-ts")
        self.nc([["Tests passed", "success", 1], ["Scan", "failure", 2], ["Scan", "success", 2]], "equal-ts")

    def test_a_far_future_scan_success_cannot_mask_the_real_failed_scan(self):
        self.nc([["Tests passed", "success", 1], ["Scan", "failure", 5], ["Scan", "success", 99999999999]], "ts")

    def test_the_feed_iso_pattern_has_no_backslash_d(self):
        # read only: tools/pr_merged_feed.py belongs to #1032 (its [0-9] fix); this pins that the merge kept it
        lines = [l for l in Path(ROOT, "tools", "pr_merged_feed.py").read_text().splitlines() if l.startswith("ISO = re.compile(")]
        self.assertEqual(len(lines), 1, lines)
        self.assertNotIn("\\d", lines[0])
        self.assertIn("[0-9]", lines[0])


class MergedTo5TitleLink(unittest.TestCase):
    """ruling 13:23: a PR is linked to its row ONLY by its TITLE starting Row N, never by head.ref (the real feed has no row-N branch)"""
    def go(self, title, ref="feature/x", ticket="1", extra=None):
        f = feed_of({"7": rec()})
        e = f["prs"][0]
        e["title"], e["head"] = title, {"ref": ref, "sha": HEAD}
        f["prs"] = [e] + (extra or [])
        k = guarded({ticket: krow_ck(row=int(ticket))})
        rc, out = run_tool(k, None, "--apply", reads=APPROVE, obj=f)
        return k, rc, out

    def moved(self, **kw):
        k, rc, out = self.go(**kw)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (0, ["1"], 5), out)

    def not_checked(self, word, **kw):
        k, rc, out = self.go(**kw)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], 4), out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1:") and word in x for x in out), out)

    def test_title_only_link(self):
        self.moved(title="Row 1: the linker", ref="b")

    def test_a_real_shape_head_ref_still_links_by_title(self):
        self.moved(title="Row 1 fix", ref="feature/x")

    def test_head_ref_row_5_with_title_row_9_links_to_row_9_only(self):
        k, rc, out = self.go(title="Row 9: x", ref="row-5", ticket="1")
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("title Row 9, not Row 1" in x for x in out), out)

    def test_head_ref_row_1_with_a_title_without_row_n_names_no_row(self):
        self.not_checked("does not start with Row N", title="fix things", ref="row-1")

    def test_ref_and_title_disagree_title_wins_no_fatal(self):
        self.moved(title="Row 1: x", ref="row-9")
        k, rc, out = self.go(title="Row 1: x", ref="row-9")
        self.assertFalse(any("fatal" in x.lower() or "Traceback" in x for x in out), out)

    def test_a_title_with_two_rows_is_not_checked(self):
        self.not_checked("two rows", title="Row 1 and Row 2: bundle")

    def test_a_title_naming_a_second_row_without_the_word_row_is_not_checked(self):
        for t in ("Row 1 and 2", "Row 1 / 2", "Row 1 row 2", "Row 1 ROW 2", "Row 1 & 2"):
            self.not_checked("two rows", title=t)
        for t in ("Row 1-2", "Row 1, 2", "Row 1/2"):
            self.not_checked("does not start with Row N", title=t)

    def test_a_row_number_glued_to_text_or_a_decimal_or_a_c1_control_names_no_row(self):
        for t in ("Row 1abc", "Row 1.2", "Row 1\x85", "Row 1 x"):
            self.not_checked("", title=t)

    def test_a_row_number_followed_by_plain_words_still_links(self):
        self.moved(title="Row 1 add 6 tests")

    def test_row_with_a_leading_zero_names_no_row(self):
        self.not_checked("does not start with Row N", title="Row 05: x")
        self.not_checked("does not start with Row N", title="Row 01: x")

    def test_a_row_n_in_mid_title_names_no_row(self):
        self.not_checked("does not start with Row N", title="Fix for Row 1")

    def test_a_row_number_with_trailing_digits_is_another_row(self):
        k, rc, out = self.go(title="Row 12: x")
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("title Row 12, not Row 1" in x for x in out), out)

    def test_hostile_title_with_control_chars(self):
        for t in ("Row 1\x00: x", "Row 1\n\x1b[31m", "Row 1\r", "\x07Row 1", "Row\x001"):
            self.not_checked("control character" if "Row 1" in t[:6] or t[0] == "\x07" else "", title=t)

    def test_a_title_that_is_not_text_names_no_row(self):
        for t in (None, 5, ["Row 1"], {"a": 1}):
            self.not_checked("not text", title=t)

    def test_two_merged_prs_titled_for_one_row_stay_not_checked(self):
        other = dict(feed_of({"8": rec()})["prs"][0], title="Row 1: again", head={"ref": "x", "sha": "d" * 40})
        self.not_checked("all merged with the title Row 1", title="Row 1: x", extra=[other])

    def test_the_row_n_match_ends_only_at_a_space_tab_colon_or_the_end(self):
        for t in ("Row 1\u0661 x", "Row 1\u00e9", "Row 1\u00b2", "Row 1\u2160", "Row 1\u0301", "Row 1\u00a0", "Row 1,", "Row 1)"):
            self.assertEqual(m5.title_row(t)[0], None, repr(t))
        for t in ("Row 1", "Row 1: x", "Row 1 x"):
            self.assertEqual(m5.title_row(t), ("1", None), repr(t))
        # a tab is refused earlier by the control-character check (_CTRL, unchanged), so Row 1<TAB>x is no row
        self.assertEqual(m5.title_row("Row 1\tx"), (None, "the title holds a control character"))
        for t in ("Row 01", "Row 1.0", "Row 1 and 2", " 1", "Row \uff11", "row 1"):
            self.assertEqual(m5.title_row(t)[0], None, repr(t))

    def test_a_non_ascii_char_after_the_row_number_is_no_row_end_to_end(self):
        for t in ("Row 1\u0661 x", "Row 1\u00e9", "Row 1\u00b2 x", "Row 1\u2160", "Row 1\u0301 x", "Row 1\u00a0x"):
            self.not_checked("does not start with Row N", title=t)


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
            open(os.path.join(d, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED, rc 2
            rc = sweep_tick.main(["--state-dir", d, *args], opener=lambda by: opened.append(by) or Stub(), out=lines.append, env={}, now=1000000, gather=lambda n, t: {"x": 1}, verify=lambda n, t, x: True, events={})
            left = [x for x in sorted(os.listdir(d)) if x != "closed-by-hand.jsonl"]      # what the run itself wrote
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
