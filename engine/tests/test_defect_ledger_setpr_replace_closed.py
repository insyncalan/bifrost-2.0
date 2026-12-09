"""Row 2296 (Alan 09-12 ~20:11): `ledger setpr --replace-closed` replaces the PR of a row whose current PR is CLOSED and NOT merged, only when the new PR is merged, names the row (no body override) and the done-check file ~/wo/state/donechecks-23-11/<ROW>.md has an APPROVE-DONECHECK line.
Tree: pinned fixtures + the 2263, 2264, 2286 and reader patches + tower-patch/dume_ledger_setpr_replace_closed.patch, applied with `patch -p1` (no fuzz, no offset) to a temp copy. Fake KV, stub GitHub transport, a temp done-check directory; nothing outside a temp directory. A missing `patch` program is an error, never a skip."""
import hashlib, os, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ledger_setpr as T
TP, FX, BIF, ROW, KV, PR, Transport = T.TP, T.FX, T.BIF, T.ROW, T.KV, T.PR, T.Transport
PATCH = os.path.join(TP, "dume_ledger_setpr_replace_closed.patch")
ROWN, OLD, NEW = 2296, 1237, 1242
OLD_PATH, NEW_PATH = "repos/%s/pulls/%d" % (BIF, OLD), "repos/%s/pulls/%d" % (BIF, NEW)


class ReplaceClosed(T.Reader2281):
    """the Reader2281 tree (inherited tests run again on it) plus the 2296 patch"""
    @classmethod
    def setUpClass(c):
        assert os.path.isfile(PATCH), "%s is missing" % PATCH
        c.tmp = tempfile.mkdtemp(); c.saved = {m: T.sys.modules.get(m) for m in T.MODS}; c.path = list(T.sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in T.BASE.items():
            assert hashlib.sha256(T.rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        for p in T.PATCHES + [os.path.join(TP, "dume_ledger_setpr_replace_merged.patch"), os.path.join(TP, "dume_ledger_setpr_reader.patch"), PATCH]:
            r = subprocess.run(["patch", "-p1", "-i", p], cwd=c.tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        for m in T.MODS: T.sys.modules.pop(m, None)
        T.sys.path.insert(0, c.tmp); T.sys.modules["gh_shared"] = T.types.ModuleType("gh_shared")
        c.Q = T.importlib.import_module("dume_queue"); c.C = T.importlib.import_module("dume_consumer"); c.L = T.importlib.import_module("ledger_cmds"); c.P = T.importlib.import_module("ledger_pr_read"); c.G = T.importlib.import_module("ledger")
    def setUp(self):
        super().setUp(); self.dc = os.path.join(self.tmp, "donechecks"); shutil.rmtree(self.dc, ignore_errors=True); os.makedirs(self.dc)
        self.orig_dir, self.L.DONECHECK_DIR = self.L.DONECHECK_DIR, self.dc
    def tearDown(self): self.L.DONECHECK_DIR = self.orig_dir
    def check(self, text, row=ROWN):
        with open(os.path.join(self.dc, "%d.md" % row), "w") as f: f.write(text)
    def rq(self, row=ROWN, pr=NEW, **flags):
        return self.Q.validate(self.Q.request("ledger.setpr", "plan", row, dict(pr=pr, repo=BIF, **flags), "jarvis", "closed old PR replaced by the merged one", None))
    def world(self, new=None, old=None, cur=OLD):
        kv = KV({ROWN: ROW(ROWN, pr=cur, stage=4)})
        tr = Transport({NEW_PATH: new or PR(NEW, "Row 2296: the real PR"), OLD_PATH: old or PR(OLD, "Row 2296: first try", merged=None)})
        return kv, tr
    def refused(self, kv, res, *words):
        self.assertEqual((res["status"], kv.writes), ("failed", 0), res)
        for w in words: self.assertIn(w, res["detail"]["error"])
    OK = "APPROVE-DONECHECK 2296 by Romanoff\nreason: PR 1237 closed unmerged, PR 1242 merged\n"

    def test_success_new_merged_names_row_marker_old_closed_unmerged(self):
        self.check(self.OK); kv, tr = self.world(); res = self.go(kv, self.rq(replace_closed=True), tr)
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)
        d = kv.row(ROWN); self.assertEqual((d["pr"], d.get("pr_history")), (NEW, [OLD]))
        self.assertEqual({k: v for k, v in d.items() if k not in ("pr", "pr_history", "fix_log")}, {k: v for k, v in ROW(ROWN, pr=OLD, stage=4).items() if k != "pr"})
        self.assertEqual([x["cmd"] for x in d["fix_log"]], ["setpr"])

    def test_the_fix_log_line_says_replace_closed_with_both_pr_numbers_and_the_reason(self):
        self.check(self.OK); kv, tr = self.world(); self.go(kv, self.rq(replace_closed=True), tr)
        self.assertTrue(kv.row(ROWN)["fix_log"][-1]["reason"].startswith("replace-closed: old PR 1237 (closed, not merged) -> new PR 1242 | closed old PR replaced by the merged one"), kv.row(ROWN)["fix_log"][-1])
        with open(self.log) as f: self.assertIn("replace-closed: old PR 1237 (closed, not merged) -> new PR 1242", f.read())

    def test_new_pr_not_merged_is_refused(self):
        self.check(self.OK)
        for new in (PR(NEW, "Row 2296: x", state="closed", merged=None), PR(NEW, "Row 2296: x", state="open", merged=None)):
            kv, tr = self.world(new=new); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "not merged")

    def test_title_without_the_row_is_refused(self):
        self.check(self.OK); kv, tr = self.world(new=PR(NEW, "Row 2300: someone else")); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "does not name row 2296")

    def test_marker_not_complete_is_refused(self):
        self.check("NOT-COMPLETE-DONECHECK 2296 by Romanoff\nno merged PR\n"); kv, tr = self.world(); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "NOT-COMPLETE-DONECHECK")
        self.check("some text without a marker\n"); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "no APPROVE-DONECHECK")

    def test_marker_file_missing_is_refused_not_checked(self):
        kv, tr = self.world(); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "2296.md", "NOT CHECKED")
        self.check(self.OK, row=2300); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "NOT CHECKED")   # another row's file does not count

    def test_old_pr_still_open_is_refused(self):
        self.check(self.OK); kv, tr = self.world(old=PR(OLD, "Row 2296: first try", state="open", merged=None)); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "old PR 1237 is still open")

    def test_old_pr_merged_the_option_does_not_apply(self):
        self.check(self.OK); kv, tr = self.world(old=PR(OLD, "Row 2296: first try")); self.refused(kv, self.go(kv, self.rq(replace_closed=True), tr), "old PR 1237 is merged", "--replace-merged")
        res = self.go(kv, self.rq(replace_merged=True), tr); self.assertEqual((res["status"], kv.row(ROWN)["pr"]), ("done", NEW), res)   # the sibling path still works

    def test_both_flags_together_are_refused(self):
        with self.assertRaises(self.Q.Invalid): self.rq(replace_closed=True, replace_merged=True)
        self.check(self.OK); kv, tr = self.world(); res = self.go(kv, self.rq(replace_closed=True), tr); self.assertEqual(res["status"], "done")   # one alone is fine
        rc, out = self._direct(["2296", "1242", "--repo", BIF, "--by", "jarvis", "--why", "x", "--replace-closed", "--replace-merged"])   # ledger_cmds itself refuses the pair too
        self.assertNotEqual(rc, 0); self.assertIn("cannot be used together", out)

    def _direct(self, a):
        self.L.PR_READER = lambda repo, n, d, by: ({}, {NEW: dict(number=NEW, title="Row 2296: x", body="", state="closed", merged_at="2026-12-08T07:00:00Z"), OLD: dict(number=OLD, title="x", body="", state="closed", merged_at=None)})
        msgs = []
        try:
            kv = KV({ROWN: ROW(ROWN, pr=OLD, stage=4)})
            async def opener(): return kv, kv
            rc = T.asyncio.run(self.L.run("setpr", a, opener=opener, out=lambda *x: msgs.append(" ".join(map(str, x))), log_path=self.log, now=T.NOW))
        finally: self.L.PR_READER = None
        return rc, " ".join(msgs)

    def test_payload_type_check(self):
        for bad in ("yes", 1, None, "true"):
            with self.assertRaises(self.Q.Invalid, msg=repr(bad)): self.Q.validate(self.Q.request("ledger.setpr", "plan", ROWN, dict(pr=NEW, repo=BIF, replace_closed=bad), "jarvis", "r"))
        with self.assertRaises(self.Q.Invalid): self.Q.validate(self.Q.request("ledger.setpr", "plan", ROWN, dict(pr=NEW, repo=BIF, replace_closed=True, other=1), "jarvis", "r"))
        self.rq(replace_closed=True); self.rq(replace_closed=False)

    def test_plain_setpr_and_replace_merged_are_unchanged(self):
        self.assertEqual(self.C.execute_ledger.__name__, "execute_ledger")
        kv = KV({ROWN: ROW(ROWN, pr=OLD, stage=4)}); tr = Transport({NEW_PATH: PR(NEW, "Row 2296: x"), OLD_PATH: PR(OLD, "Row 2296: first try", merged=None)})
        res = self.go(kv, self.rq(), tr); self.refused(kv, res, "sets the first PR only")   # plain: the row has a PR, refused as before
        kv = KV({ROWN: ROW(ROWN, pr=OLD, stage=4)}); tr = Transport({NEW_PATH: PR(NEW, "Row 2296: x"), OLD_PATH: PR(OLD, "Row 2296: first try", merged=None)})
        res = self.go(kv, self.rq(replace_merged=True), tr); self.refused(kv, res, "is not merged")   # replace-merged still refuses a closed-unmerged old PR
        kv = KV({2244: ROW()}); res = self.go(kv, self.req(2244), Transport({"repos/%s/pulls/1105" % BIF: PR()})); self.assertEqual((res["status"], kv.writes), ("done", 1), res)

    def test_the_consumer_builds_the_replace_closed_args(self):
        import re
        src = open(os.path.join(self.tmp, "dume_consumer.py")).read()
        self.assertIn('elif cmd == "setpr" and p.get("replace_closed") is True: a += [str(p["pr"]), "--repo", str(p["repo"]), "--replace-closed", "--merged-only"]', src)
        self.assertIn("--replace-closed", open(os.path.join(self.tmp, "dume_cli.py")).read())


if __name__ == "__main__":
    unittest.main()
