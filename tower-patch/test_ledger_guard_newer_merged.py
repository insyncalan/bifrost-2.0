"""ledger_guard_newer_merged.patch (row 1910): the newer-merged-PR check of stage7_check reads the PRs live through Dum-E, not the stale Keeper file.
The base is fixtures/ledger_guard.live-01-12.py (the stage7_check lines equal the live file of 01-12 21:05, sha256 41a07ef8...: the live file differs from the fixture only from line 225 on). Where a copy of the live file is
at LEDGER_GUARD_BASE (or ~/wo/ledger_guard.py) with that sha256 the patch is also applied and reversed on it. A fake Dum-E (test_ledger_pr_read.FakeDume plus the `pr list` answer in the real layout); no NATS, no GitHub, nothing written to the tower.
Without the patch file the tests run against the unpatched fixture and fail."""
import hashlib, importlib.util, inspect, json, os, py_compile, shutil, subprocess, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ledger_pr_read as R
import test_ledger_pr_read as P
FIX = os.path.join(HERE, "fixtures", "ledger_guard.live-01-12.py"); PATCH = os.path.join(HERE, "ledger_guard_newer_merged.patch")
LIVE = os.environ.get("LEDGER_GUARD_BASE") or os.path.expanduser("~/wo/ledger_guard.py"); LIVE_SHA = "41a07ef80c549273cee84bb6a86318aa07dbf323cbe253cd489f15710918379b"
HAVE_PATCH = shutil.which("patch") is not None; BF, CLARK = P.BF, P.CLARK
HEAD = "a" * 40; H8 = "a" * 8; MINE = "2026-11-20T10:00:00Z"; LATER = "2026-11-25T10:00:00Z"; OLDER = "2026-11-10T10:00:00Z"
KS = lambda: {"reads": {"by_cid": {}}, "closed_prs": {}}
class Fake(P.FakeDume):
    """pr get and body as FakeDume; `pr list --state closed` in the real layout of a complete list of the closed PRs of the repo. edit_list changes the whole answer before it is printed."""
    def __init__(self, prs, edit_list=None, **kw): P.FakeDume.__init__(self, prs, **kw); self.edit_list = edit_list
    def __call__(self, argv):
        if argv[:2] != ["pr", "list"]: return P.FakeDume.__call__(self, argv)
        self.calls.append(argv); repo = argv[argv.index("--repo") + 1]
        prs = [dict(number=n, title=p["title"], state="closed", head_sha="a" * 40, merged_at=p.get("merged_at"), body_len=len(p.get("body", ""))) for (r, n), p in sorted(self.prs.items()) if r == repo and p.get("state", "closed") == "closed"]
        res = dict(key="k", op="pr.list", repo=repo, requester="x", status="done", detail=dict(state="closed", count=len(prs), pages=1, complete=True, store="prs.%s.closed" % repo.partition("/")[2], truncated_bodies=False, fields_trimmed=False, rows_shown=len(prs), result_rows_cut=False, prs=prs))
        if self.edit_list: self.edit_list(res)
        return (0 if res["status"] == "done" else 1), json.dumps(res)
def prs(**more):
    d = {(BF, 6): dict(title="Row 7: the first PR", merged_at=MINE), (CLARK, 6): dict(title="Row 7: the first PR", merged_at=MINE)}
    d.update(more); return d
def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(sp); sys.modules.pop(name, None); sp.loader.exec_module(m); return m
def apply_to(d, src, extra=()):
    f = os.path.join(d, "ledger_guard.py"); shutil.copy(src, f)
    return f, subprocess.run(["patch", "-p1", *extra], cwd=d, stdin=open(PATCH), capture_output=True, text=True)
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Apply(unittest.TestCase):
    def test_applies_with_plain_patch_p1_no_fuzz_no_offset_and_compiles(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_to(d, FIX); out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        for w in ("fuzz", "offset", "FAILED", ".rej"): self.assertNotIn(w, out)
        py_compile.compile(f, cfile=os.path.join(d, "x.pyc"), doraise=True); t = open(f).read()
        for s in ("def newer_merged_pr(", "def newer_rows(", "newer_merged_pr(pr, drow, g, ck, by)"): self.assertIn(s, t, s)
        self.assertNotIn("import ledger_cmds", t)
    def test_reverse_apply_gives_back_the_base_bytes(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_to(d, FIX); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run(["patch", "-R", "-p1"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out); self.assertNotIn("fuzz", out); self.assertNotIn("offset", out); self.assertEqual(open(f, "rb").read(), open(FIX, "rb").read())
    def test_only_the_newer_check_lines_change(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_to(d, FIX); self.assertEqual(r.returncode, 0)
        old = open(FIX).read().splitlines(); new = open(f).read().splitlines(); gone = [l for l in old if l not in new]
        self.assertEqual(len(gone), 7, gone)   # the drow line, try, import ledger_cmds, the mine line, the newer line, the except line, the donecheck line
        self.assertTrue(all(("ledger_cmds" in l or "newer" in l or "drow" in l or "donecheck_approve" in l or "mine" in l or l.strip() == "try:") for l in gone), gone)
    def test_applies_also_with_the_other_guard_patches_in_either_order(self):
        others = ["stage7_read_record.patch", "ledger_guard_bifrost_ci.patch", "ledger_guard_stage_numbering.patch", "ledger_guard_stage_events.patch", "ledger_guard_test_cleanup.patch"]
        ref = os.path.join(HERE, "..", "tower-ref", "ledger_guard.py")
        for o in others:
            for base in (FIX,):
                d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(base, f)
                r1 = subprocess.run(["patch", "-p1", "--dry-run"], cwd=d, stdin=open(PATCH), capture_output=True, text=True)
                if subprocess.run(["patch", "-p1", "--dry-run"], cwd=d, stdin=open(os.path.join(HERE, o)), capture_output=True).returncode != 0: continue   # that patch is not for this base
                self.assertEqual(r1.returncode, 0, r1.stdout); subprocess.run(["patch", "-s", "-p1"], cwd=d, stdin=open(os.path.join(HERE, o)), check=True)
                r2 = subprocess.run(["patch", "-p1", "--dry-run"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); self.assertEqual(r2.returncode, 0, (o, r2.stdout)); self.assertNotIn("fuzz", r2.stdout, o)
    @unittest.skipUnless(os.path.isfile(LIVE) and hashlib.sha256(open(LIVE, "rb").read()).hexdigest() == LIVE_SHA, "no copy of the live file with sha256 %s (set LEDGER_GUARD_BASE)" % LIVE_SHA[:12])
    def test_applies_and_reverses_on_the_live_base(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_to(d, LIVE); out = r.stdout + r.stderr; self.assertEqual(r.returncode, 0, out); self.assertNotIn("fuzz", out); self.assertNotIn("offset", out)
        r = subprocess.run(["patch", "-R", "-p1"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); self.assertEqual(r.returncode, 0); self.assertEqual(open(f, "rb").read(), open(LIVE, "rb").read())
class NewerMerged(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(FIX, c.f)
        if os.path.exists(PATCH): subprocess.run(["patch", "-s", "-p1"], cwd=c.tmp, stdin=open(PATCH), check=True)   # no patch file: the unpatched fixture, the tests fail
        c.m = load("ledger_guard_newer_merged_applied", c.f); c.signer = c.m.donecheck_names(None, 7)[0]
        c.marks = os.path.join(c.tmp, "marks"); os.mkdir(c.marks)
        with open(os.path.join(c.marks, "7.md"), "w") as fh: fh.write("APPROVE-DONECHECK %s by %s\n" % (H8, c.signer))
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)
    def row(self, repo=None, merged_at=MINE):
        """repo: None = a clark row, 'gh_state' or 'checks' = the bifrost row names its repo there"""
        g = dict(pr=6, pr_state="merged", merged_at=merged_at, head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1], ["Bifrost CI", "success", 1], ["Scan", "success", 2]]})
        if repo == "gh_state": g["repo"] = BF
        if repo == "checks": g["checks"]["repo"] = BF
        return dict(row=7, stage=6, pr=6, owner="owner-x", gh_state=g)
    def go(self, fake, old=None, ks=None):
        old = old or self.row('gh_state'); old_run = R.run; R.run = fake
        try:
            with mock.patch.object(self.m, "DONECHECK_DIR", self.marks): return self.m.stage7_check(old, {"stage": 7}, ks=ks or KS(), by="x", now=1_800_000_000, wo=[], commits={})
        finally: R.run = old_run
    def not_checked(self, miss): return any("newer merged PR check is not checked" in m for m in miss)
    def test_a_newer_merged_pr_from_the_live_read_refuses_the_marker(self):
        f = Fake({**prs(), (BF, 9): dict(title="Row 7: the later PR", merged_at=LATER)})
        rec, miss = self.go(f); self.assertIsNone(rec)
        self.assertEqual([m for m in miss if "newer merged PR" in m], ["done-check: a newer merged PR 9 names row 7, the marker must be for the LAST merged PR (its row pr/gh_state must be that PR first)"], miss)
        self.assertEqual(len([m for m in miss if "newer merged PR 9 names row 7" in m]), 1)
        self.assertEqual([c[:2] for c in f.calls if c[0] == "pr"][0], ["pr", "list"]); self.assertEqual(len(f.calls) > 0, True)
        # the PR is found by its body too: a title that does not name the row, a body line that does
        f = Fake({**prs(), (BF, 9): dict(title="the later PR", body="Built by: x\nRow: 7\n", merged_at=LATER)}); rec, miss = self.go(f); self.assertIsNone(rec); self.assertTrue(any("newer merged PR 9 names row 7" in m for m in miss), miss)
    def test_the_keeper_file_does_not_decide_the_newer_pr(self):
        ks = KS(); ks["closed_prs"] = {"9": dict(title="Row 7: only in the file", merged_at=LATER, merge_sha="c" * 40), "6": dict(merged_at=MINE, merge_sha="b" * 40)}
        f = Fake(prs()); rec, miss = self.go(f, ks=ks); self.assertEqual(miss, [], miss); self.assertEqual(rec["read"], "APPROVE")
        src = inspect.getsource(self.m.newer_merged_pr)
        for w in ("closed_prs", "KEEPER_STATE", "ks.get", "json.load"): self.assertNotIn(w, src, w)
    def test_a_read_that_is_not_complete_refuses_as_not_checked(self):
        ok = prs(); many = {**ok, **{(BF, 100 + i): dict(title="Row %d: x" % (200 + i), merged_at=LATER) for i in range(31)}}
        def boom(argv): raise subprocess.TimeoutExpired(argv, 1)
        def listing(**kw): return lambda r: r["detail"].update(kw)
        cases = {
            "failed": Fake(ok, edit_list=lambda r: r.update(status="failed", detail=dict(error="HTTP 502"))), "queued": Fake(ok, edit_list=lambda r: r.update(status="queued")),
            "not complete": Fake(ok, edit_list=listing(complete=False)), "complete missing": Fake(ok, edit_list=lambda r: r["detail"].pop("complete")), "rows cut": Fake(ok, edit_list=listing(result_rows_cut=True)), "rows cut missing": Fake(ok, edit_list=lambda r: r["detail"].pop("result_rows_cut")),
            "count differs": Fake(ok, edit_list=listing(count=99)), "open list": Fake(ok, edit_list=listing(state="open")), "no prs": Fake(ok, edit_list=lambda r: r["detail"].pop("prs")), "prs not a list": Fake(ok, edit_list=listing(prs="x")),
            "other repo": Fake(ok, edit_list=lambda r: r.update(repo=CLARK)), "other store": Fake(ok, edit_list=listing(store="prs.clark.closed")), "other op": Fake(ok, edit_list=lambda r: r.update(op="pr.search")),
            "entry without number": Fake(ok, edit_list=lambda r: r["detail"]["prs"].append(dict(title="x"))), "entry bad merged_at": Fake(ok, edit_list=lambda r: r["detail"]["prs"][0].update(merged_at="yesterday")), "detail not an object": Fake(ok, edit_list=lambda r: r.update(detail=[])),
            "too many to read": Fake(many)}
        runs = {"dume did not run": boom, "empty output": lambda a: (0, ""), "exit 1": lambda a: (1, "INVALID: not allowed"), "half a json": lambda a: (0, '{"status": "done", "detail": {')}
        for name, f in cases.items():
            with self.subTest(name): rec, miss = self.go(f); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
        for name, run in runs.items():
            with self.subTest(name): rec, miss = self.go(run); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
        later = {**ok, (BF, 9): dict(title="Row 7: later", body="y" * 800, merged_at=LATER)}   # the list is complete, but the later PR cannot be read in full
        for name, f in {"body not read": Fake(later, edit_doc=lambda d: d.update(truncated=True)), "pr not read": Fake(later, edit=lambda r: r["detail"]["pr"].update(number=5) if r["target"] == "9" else None)}.items():
            with self.subTest(name): rec, miss = self.go(f); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
        for name, old in {"no merge time": self.row(merged_at=None), "text merge time": self.row(merged_at="t")}.items():   # the row's own merge time must be known to say what is newer
            with self.subTest(name): rec, miss = self.go(Fake(ok), old=old); self.assertIsNone(rec); self.assertTrue(miss, miss)
        with self.subTest("an error inside the check"):
            with mock.patch.object(self.m, "newer_rows", side_effect=KeyError("x")):
                rec, miss = self.go(Fake({**ok, (BF, 9): dict(title="Row 7: later", merged_at=LATER)})); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
    def test_older_or_unrelated_merged_prs_do_not_block_the_marker(self):
        f = Fake({**prs(), (BF, 5): dict(title="Row 7: an older PR", merged_at=OLDER), (BF, 8): dict(title="Row 3: unrelated", body="Row: 3", merged_at=LATER), (BF, 9): dict(title="Row 70: another row", merged_at=LATER),
                  (BF, 10): dict(title="Row 7: closed, never merged", merged_at=None), (BF, 11): dict(title="Row 7: merged at the same second", merged_at=MINE)})
        rec, miss = self.go(f); self.assertEqual(miss, [], miss); self.assertEqual(rec["read"], "APPROVE"); self.assertEqual(rec["donecheck"]["by"], self.signer)
        self.assertEqual(sorted(c[2] for c in f.calls if c[:2] == ["pr", "get"]), ["8", "9"])   # only the PRs merged after this one are read in full
    def test_the_read_uses_the_repo_of_the_row(self):
        other = {(CLARK, 9): dict(title="Row 7: a clark PR", merged_at=LATER), (BF, 8): dict(title="Row 3: x", merged_at=LATER)}
        for label, old in (("gh_state.repo", self.row("gh_state")), ("checks.repo", self.row("checks"))):
            f = Fake({**prs(), **other}); rec, miss = self.go(f, old=old); self.assertEqual(miss, [], (label, miss))   # PR 9 exists in the clark repo only
            self.assertEqual({c[c.index("--repo") + 1] for c in f.calls if "--repo" in c}, {BF}, label); self.assertEqual(len([c for c in f.calls if c[:2] == ["pr", "list"]]), 1)
        other = {(BF, 9): dict(title="Row 7: a bifrost PR", merged_at=LATER), (CLARK, 8): dict(title="Row 3: x", merged_at=LATER)}
        f = Fake({**prs(), **other}); rec, miss = self.go(f, old=self.row()); self.assertEqual(miss, [], miss)   # a clark row: PR 9 exists in the bifrost repo only
        self.assertEqual({c[c.index("--repo") + 1] for c in f.calls if "--repo" in c}, {CLARK}); self.assertEqual([c[2] for c in f.calls if c[:2] == ["pr", "get"]], ["8"])
        f = Fake({**prs(), (CLARK, 9): dict(title="Row 7: a clark PR", merged_at=LATER)}); rec, miss = self.go(f, old=self.row()); self.assertTrue(any("newer merged PR 9 names row 7" in m for m in miss), miss)
if __name__ == "__main__": unittest.main()
