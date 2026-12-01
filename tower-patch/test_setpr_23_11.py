"""ledger_cmds setpr (23-11): sets pr only to a verified PR. Moved from the tower tests/ with the live-read change: KS and every case are kept; the fake source is now a fake Dum-E
(test_ledger_pr_read.FakeDume) serving KS as clark PRs, in place of a temp keeper-state file. Fake KV; NATS and GitHub never touched. Skipped without the live base (see test_ledger_pr_read.py)."""
import asyncio, json, os, tempfile, unittest
import test_ledger_pr_read as P
C, R = P.applied() if P.HAVE else None, P.R; NOW = 1_800_000_000
# FakeKV, rec and go: as in the tower tests/test_ledger_cmds.py
class WrongSeq(Exception): pass
class FakeKV:
    """in-memory KV with revisions and compare-and-set update(); counts every write. on_get(key) runs after a get (simulates a concurrent writer)."""
    def __init__(self, rows): self.d = {str(k): (json.dumps(v).encode(), 1) for k, v in rows.items()}; self.writes = 0; self.on_get = None; self.always_conflict = False
    async def keys(self): return list(self.d)
    async def get(self, k):
        if k not in self.d: raise KeyError(k)
        v, rev = self.d[k]
        class E: pass
        e = E(); e.value = v; e.revision = rev
        if self.on_get: cb, self.on_get = self.on_get, None; cb(self, k)
        return e
    async def update(self, k, value, last=None):
        if self.always_conflict or self.d[k][1] != last: raise WrongSeq("wrong last sequence")
        self.d[k] = (value, self.d[k][1] + 1); self.writes += 1
    async def put(self, k, value):
        self.d[str(k)] = (value, self.d.get(str(k), (0, 0))[1] + 1); self.writes += 1
    def row(self, k): return json.loads(self.d[str(k)][0])
    def snapshot(self): return dict(self.d)
def rec(row, stage, **kw):
    d = dict(row=row, stage=stage, release="1.3.4", title="T%d" % row, owner="", pr=None, hold="", src="open issue", by="ledger", ts=NOW - 100, last_synced=NOW - 5, dirty=None, gh_state=dict(issue_state="open", labels=[]))
    d.update(kw); return d
def go(kv, cmd, args, log=None):
    out = []; lp = log or tempfile.mktemp(suffix=".log")
    async def op():
        class Cl:
            async def close(self): pass
        return Cl(), kv
    code = asyncio.run(C.run(cmd, args.split() if isinstance(args, str) else args, op, out.append, lp, now=NOW)); return code, out, lp
KS = dict(open_prs={"2224": dict(number=2224, title="Row 1351: open follow-up"), "2247": dict(number=2247, title="Tech Debt bundle: rows 1353, 1351, 1359"), "2300": dict(number=2300, title="Row 5: x", body="Rows: 1351"), "2301": dict(number=2301, title="Other thing")},
          closed_prs={"2230": dict(number=2230, title="Row 1351: follow-up", merged_at="2026-11-23T00:00:00Z"), "2210": dict(number=2210, title="Row 1351: older", merged_at="2026-11-20T00:00:00Z"), "2231": dict(number=2231, title="Other thing", merged_at="2026-11-23T00:00:00Z"), "2221": dict(number=2221, title="Row 1351: x", merged_at=None), "2222": dict(number=2222, title="Row 1351: y", merged_at="2026-11-22T00:00:00Z"), "2223": dict(number=2223, title="Row 1351: z", merged_at=None)})
@unittest.skipUnless(P.HAVE, P.SKIP)
class T(unittest.TestCase):
    def setUp(self):
        prs = {(P.CLARK, int(k)): dict(x, state=state) for state, key in (("open", "open_prs"), ("closed", "closed_prs")) for k, x in KS[key].items()}
        self.old = R.run; R.run = P.FakeDume(prs)
    def tearDown(self): R.run = self.old
    def kv(self, **kw): return FakeKV({1351: rec(1351, 7, pr=2221, **kw), 9: rec(9, 3, pr=None)})
    A = "--by wanda --why stale --repo insyncalan/clark"
    def test_apply_sets_pr_keeps_stage_and_logs(self):
        kv = self.kv(); c, out, lp = go(kv, "setpr", "1351 2247 %s --apply" % self.A)
        self.assertEqual(c, 0, out); r = kv.row(1351); self.assertEqual((r["pr"], r["stage"]), (2247, 7)); self.assertEqual(r["fix_log"][-1]["cmd"], "setpr")
        self.assertIn("setpr", open(lp).read())
    def test_dry_run_writes_nothing(self):
        kv = self.kv(); c, out, _ = go(kv, "setpr", "1351 2247 %s" % self.A); self.assertEqual((c, kv.writes), (0, 0)); self.assertIn("DRY RUN", out[0])
    def test_body_row_line_names_row(self):
        kv = self.kv(); self.assertEqual(go(kv, "setpr", "1351 2300 %s --apply" % self.A)[0], 0)
    def test_refuses_pr_not_naming_row(self):
        kv = self.kv(); self.assertEqual(go(kv, "setpr", "1351 2301 %s --apply" % self.A)[0], 1); self.assertEqual(kv.writes, 0)
    def test_refuses_unknown_pr(self):
        kv = self.kv(); self.assertEqual(go(kv, "setpr", "1351 9999 %s --apply" % self.A)[0], 1)
    def test_refuses_closed_unmerged_new_pr(self):
        kv = self.kv(); self.assertEqual(go(kv, "setpr", "1351 2223 %s --apply" % self.A)[0], 1)
    def test_merged_new_pr_ok(self):
        kv = self.kv(); self.assertEqual(go(kv, "setpr", "1351 2222 %s --apply" % self.A)[0], 0)
    def test_refuses_when_old_pr_open_or_merged(self):
        kv = FakeKV({1351: rec(1351, 3, pr=2300)}); self.assertEqual(go(kv, "setpr", "1351 2247 %s --apply" % self.A)[0], 1)
        kv = FakeKV({1351: rec(1351, 3, pr=2222)}); self.assertEqual(go(kv, "setpr", "1351 2247 %s --apply" % self.A)[0], 1)
    def test_refuses_same_pr_pinned_and_missing_why(self):
        kv = FakeKV({1351: rec(1351, 3, pr=2247)}); self.assertEqual(go(kv, "setpr", "1351 2247 %s" % self.A)[0], 1)
        kv = FakeKV({1351: rec(1351, 3, pr=2221, pin=dict(stage=3, by="x", ts=1, reason="r"))}); self.assertEqual(go(kv, "setpr", "1351 2247 %s" % self.A)[0], 1)
        self.assertEqual(go(self.kv(), "setpr", "1351 2247 --by wanda")[0], 1)
    def test_unreadable_keeper_data_refused(self):
        R.run = lambda argv: (2, "not readable"); self.assertEqual(go(self.kv(), "setpr", "1351 2247 %s" % self.A)[0], 1)
    def test_body_verified_override_applies_and_logs(self):
        kv = self.kv(); c, out, lp = go(kv, "setpr", "1351 2301 %s --body-verified-by Jarvis --evidence bodyseen --apply" % self.A)
        self.assertEqual(c, 0, out); r = kv.row(1351); self.assertEqual(r["pr"], 2301); e = r["fix_log"][-1]
        self.assertEqual((e["body_verified_by"], e["evidence"]), ("Jarvis", "bodyseen")); self.assertIn("bodyseen", open(lp).read())
    def test_override_does_not_bypass_other_refusals(self):
        o = "--body-verified-by Jarvis --evidence e"
        self.assertEqual(go(self.kv(), "setpr", "1351 9999 %s %s --apply" % (self.A, o))[0], 1)
        self.assertEqual(go(self.kv(), "setpr", "1351 2223 %s %s --apply" % (self.A, o))[0], 1)
        self.assertEqual(go(FakeKV({1351: rec(1351, 3, pr=2300)}), "setpr", "1351 2301 %s %s --apply" % (self.A, o))[0], 1)
        self.assertEqual(go(FakeKV({1351: rec(1351, 3, pr=2221, pin=dict(stage=3, by="x", ts=1, reason="r"))}), "setpr", "1351 2301 %s %s" % (self.A, o))[0], 1)
        self.assertEqual(go(FakeKV({1351: rec(1351, 3, pr=2301)}), "setpr", "1351 2301 %s %s" % (self.A, o))[0], 1)
        self.assertEqual(go(self.kv(), "setpr", "1351 2301 %s --body-verified-by Jarvis" % self.A)[0], 1)
    def test_replace_merged_default_refuses(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222)}); self.assertEqual(go(kv, "setpr", "1351 2247 %s --apply" % self.A)[0], 1); self.assertEqual(kv.writes, 0)
    def test_replace_merged_flag_allows_and_logs(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222)}); c, out, lp = go(kv, "setpr", "1351 2247 %s --replace-merged --apply" % self.A)
        self.assertEqual(c, 0, out); r = kv.row(1351); self.assertEqual((r["pr"], r["stage"]), (2247, 7)); e = r["fix_log"][-1]
        self.assertEqual((e["old"], e["new"]), ({"pr": 2222}, {"pr": 2247})); self.assertIn("replace-merged", e["reason"]); self.assertIn("2222", e["reason"]); self.assertIn("2247", e["reason"])
        lg = open(lp).read(); self.assertIn("replace-merged", lg); self.assertIn("2222", lg); self.assertIn("2247", lg)
    def test_replace_merged_flag_same_pr_is_noop(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222)}); self.assertEqual(go(kv, "setpr", "1351 2222 %s --replace-merged --apply" % self.A)[0], 1); self.assertEqual(kv.writes, 0)
    def test_replace_merged_flag_does_not_bypass_open_old_pr(self):
        kv = FakeKV({1351: rec(1351, 3, pr=2300)}); self.assertEqual(go(kv, "setpr", "1351 2247 %s --replace-merged --apply" % self.A)[0], 1); self.assertEqual(kv.writes, 0)
    # 26-11: a MERGED old PR is replaced without the flag only by a NEWER MERGED PR that names the row; old number kept in pr_history
    def test_newer_merged_follow_up_replaces_merged_and_keeps_history(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222)}); c, out, lp = go(kv, "setpr", "1351 2230 %s --apply" % self.A)
        self.assertEqual(c, 0, out); r = kv.row(1351); self.assertEqual((r["pr"], r["stage"], r["pr_history"]), (2230, 7, [2222])); e = r["fix_log"][-1]
        self.assertEqual((e["old"], e["new"]), ({"pr": 2222}, {"pr": 2230})); self.assertIn("2222", e["reason"]); self.assertIn("2230", e["reason"])
    def test_follow_up_history_accumulates(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222, pr_history=[2210])}); self.assertEqual(go(kv, "setpr", "1351 2230 %s --apply" % self.A)[0], 0); self.assertEqual(kv.row(1351)["pr_history"], [2210, 2222])
    def test_follow_up_refuses_open_older_unrelated_closed_unmerged(self):
        for new in (2224, 2210, 2231, 2223, 2222):
            kv = FakeKV({1351: rec(1351, 7, pr=2222)}); self.assertEqual(go(kv, "setpr", "1351 %d %s --apply" % (new, self.A))[0], 1, new); self.assertEqual(kv.writes, 0)
    def test_follow_up_not_via_body_verified_override(self):
        kv = FakeKV({1351: rec(1351, 7, pr=2222)}); self.assertEqual(go(kv, "setpr", "1351 2231 %s --body-verified-by J --evidence e --apply" % self.A)[0], 1); self.assertEqual(kv.writes, 0)
    def test_follow_up_still_refused_when_old_open_or_pinned(self):
        self.assertEqual(go(FakeKV({1351: rec(1351, 3, pr=2300)}), "setpr", "1351 2230 %s --apply" % self.A)[0], 1)
        self.assertEqual(go(FakeKV({1351: rec(1351, 7, pr=2222, pin=dict(stage=7, by="x", ts=1, reason="r"))}), "setpr", "1351 2230 %s --apply" % self.A)[0], 1)
if __name__ == "__main__": unittest.main()
