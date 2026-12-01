"""ledger_pr_read.py + ledger_cmds_setpr_live.patch: setpr reads the PR live through Dum-E. A fake Dum-E runner with the output shapes read on the tower 01-12; no NATS, no GitHub, nothing written.
The Setpr class (and test_setpr_23_11.py) applies the patch to the live ~/wo/ledger_cmds.py (or LEDGER_CMDS_BASE=FILE, same sha256), or uses that file as it is once patched (the tower
after apply). It is SKIPPED where neither file is present: the live file is not kept in this repo."""
import asyncio, hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.append(os.path.dirname(HERE))   # the parent is ~/wo on the tower
import ledger_pr_read as R
PATCH = os.path.join(HERE, "ledger_cmds_setpr_live.patch"); REF = os.path.join(HERE, "..", "tower-ref")
BASE = os.environ.get("LEDGER_CMDS_BASE") or os.path.expanduser("~/wo/ledger_cmds.py")
BASE_SHA = "3c33a2db74b40d7b99476c2d6977aebaa915e1797a20315135c94e1477940570"
PATCHED_SHA = "33d528db38f2f112feb3c008bccf609e1b30cf6e0c79a09e6e5ca2e00181ee44"
LEADS_SHA = "5091fe8a4f930559060628a9fb52257ad66ed604032ee3a230afb0f2f3219d03"   # the patched file with ledger_cmds_leads.patch on top
BF, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"; MERGED = "2026-12-01T16:07:14Z"
class FakeDume:
    """prs {(repo, n): dict(title, body, merged_at, state)}; `edit` changes a result before it is printed, `edit_doc` a stored body"""
    def __init__(self, prs, edit=None, edit_doc=None): self.prs, self.edit, self.edit_doc, self.calls, self.store = prs, edit, edit_doc, [], {}
    def __call__(self, argv):
        self.calls.append(argv)
        if argv[0] == "body":
            doc = self.store.get(argv[1])
            if doc and self.edit_doc: self.edit_doc(doc)
            return (0, json.dumps(doc)) if doc else (1, "null")
        n, repo = int(argv[2]), argv[argv.index("--repo") + 1]; p = self.prs.get((repo, n))
        res = dict(key="k", op="pr.get", repo=repo, target=str(n), requester="wanda", mode="live", status="done")
        if p is None:
            res.update(status="failed", detail=dict(error="HTTP 404 Not Found", kind="not_found"))
        else:
            key = "pr.%s.%d" % (repo.split("/")[1], n); body, sha = p.get("body", ""), "a" * 40
            pr = dict(number=n, title=p["title"], state=p.get("state", "closed"), head_sha=sha, merged_at=p.get("merged_at"), merged=bool(p.get("merged_at")), html_url="https://github.com/%s/pull/%d" % (repo, n), body_len=len(body), body_head=body[:300], store=key)
            res["detail"] = dict(pr=pr, store=key); self.store[key] = dict(row=n, repo=repo, title=p["title"], body=body, head_sha=sha)
        if self.edit: self.edit(res)
        return (0 if res["status"] == "done" else 1), json.dumps(res)
def dume(**kw):
    return FakeDume({(BF, 682): dict(title="Row 1765: x", body="y" * 800, merged_at=MERGED), (CLARK, 682): dict(title="README (#698)", merged_at=MERGED), (CLARK, 5): dict(title="Row 1765: z", state="open")}, **kw)
class Read(unittest.TestCase):
    def refused(self, d, repo=BF, n=682, row=None):
        with self.assertRaises(R.NotRead) as c: R.pr_data(repo, n, row or dict(row=1765, pr=None), "wanda", d)
        return str(c.exception)
    def test_ok_merged_pr_with_the_full_body_and_the_repo_passed_on(self):
        d = dume(); op, cl = R.pr_data(BF, 682, dict(row=1765, pr=None), "wanda", d)
        self.assertEqual((op, cl[682]["merged_at"], len(cl[682]["body"])), ({}, MERGED, 800))
        self.assertEqual(d.calls[0][:5], ["pr", "get", "682", "--repo", BF]); self.assertEqual(d.calls[1], ["body", "pr.bifrost-2.0.682"])
    def test_wrong_or_missing_repo_refused(self):
        for repo in (None, "", "bifrost", "insyncalan/clark-plan"):
            d = dume(); self.assertIn("--repo is required", self.refused(d, repo)); self.assertEqual(d.calls, [])
        self.assertIn("404", self.refused(dume(), BF, 5))   # PR 5 exists in the other repo only
        for g in (dict(repo=CLARK), dict(checks=dict(repo=CLARK))): self.assertIn("names repo", self.refused(dume(), row=dict(row=1765, gh_state=g)))
    def test_not_found_refused_new_and_old_pr(self):
        self.assertIn("HTTP 404", self.refused(dume(), n=99999))
        self.assertIn("PR 99999 of", self.refused(dume(), row=dict(row=1765, pr=99999)))
    def test_failed_or_queued_read_refused(self):
        for st in ("failed", "queued", "running", "conflict", "dry_run"):
            self.assertIn("NOT CHECKED", self.refused(dume(edit=lambda r: r.update(status=st))), st)
        def boom(argv): raise subprocess.TimeoutExpired(argv, 1)
        for run in (boom, lambda a: (3, "QUEUED key=abc: no final result"), lambda a: (1, "INVALID: requester not on the allow list"), lambda a: (0, ""), lambda a: (0, '{"status": "done", "detail": {')): self.assertIn("NOT CHECKED", self.refused(run))
    def test_unknown_shape_refused(self):
        for k, v in (("number", 5), ("number", "682"), ("title", None), ("state", "merged"), ("state", "open"), ("merged", "yes"), ("merged", False), ("merged_at", None), ("merged_at", "yesterday"), ("head_sha", "abc"), ("html_url", "https://github.com/%s/pull/682" % CLARK), ("store", "pr.clark.682"), ("body_len", None)):
            self.assertIn("unknown shape", self.refused(dume(edit=lambda r: r["detail"]["pr"].update({k: v}))), (k, v))
        for k, v in (("repo", CLARK), ("target", "5"), ("op", "pr.list"), ("mode", "dry"), ("detail", {})):
            self.assertIn("unknown shape", self.refused(dume(edit=lambda r: r.update({k: v}))), k)
        self.assertIn("unknown shape", self.refused(dume(edit=lambda r: r["detail"]["pr"].pop("merged_at"))))
    def test_truncated_stale_or_missing_body_refused(self):
        for k, v in (("body", "y" * 500), ("body", "z" * 800), ("body", None), ("truncated", True), ("repo", CLARK), ("row", 5), ("head_sha", "b" * 40), ("title", "other")):
            self.assertIn("truncated or is not", self.refused(dume(edit_doc=lambda d: d.update({k: v}))), k)
        d = dume(); self.assertIn("not read", self.refused(lambda a: (1, "null") if a[0] == "body" else d(a)))
class KV:
    def __init__(self, row): self.row, self.writes = row, 0
    async def get(self, k): return type("E", (), dict(value=json.dumps(self.row).encode(), revision=1))()
    async def update(self, k, data, last=None): self.row = json.loads(data); self.writes += 1; return 2
    async def close(self): pass
SHA = hashlib.sha256(open(BASE, "rb").read()).hexdigest() if os.path.isfile(BASE) else None
HAVE = SHA in (PATCHED_SHA, LEADS_SHA) or bool(SHA == BASE_SHA and shutil.which("patch"))
SKIP = "no live ledger_cmds.py (sha256 %s, or %s once patched) or no patch binary: set LEDGER_CMDS_BASE" % (BASE_SHA[:12], PATCHED_SHA[:12])
def applied():
    """the patched ledger_cmds module, loaded from a copy: BASE patched, or BASE as it is when already patched"""
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "ledger_cmds.py"); shutil.copy(BASE, f)
        if SHA == BASE_SHA:
            r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True); assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        sys.path.append(REF)   # ledger and ledger_guard where there is no ~/wo
        sp = importlib.util.spec_from_file_location("ledger_cmds_setpr_applied", f); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    assert hashlib.sha256(open(BASE, "rb").read()).hexdigest() == SHA   # the base file is never changed
    return m
@unittest.skipUnless(HAVE, SKIP)
class Setpr(unittest.TestCase):
    @classmethod
    def setUpClass(c): c.tmp = tempfile.mkdtemp(); c.m = applied()
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)
    def go(self, args, d=None):
        kv, out, old = KV(dict(row=1765, stage=2, pr=None)), [], R.run; R.run = d or dume()
        async def opener(): return kv, kv
        try: rc = asyncio.run(self.m.run("setpr", args.split(), opener=opener, out=out.append, log_path=os.path.join(self.tmp, "log"), now=1))
        finally: R.run = old
        return rc, " ".join(out), kv
    A = "--by wanda --why live --apply"
    def test_ok_merged_pr_writes_pr_only(self):
        rc, out, kv = self.go("1765 682 --repo %s %s" % (BF, self.A)); self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(kv.row), ["fix_log", "pr", "row", "stage"]); self.assertEqual((kv.row["pr"], kv.row["stage"]), (682, 2))
    def test_refusals_write_nothing(self):
        for args, word in (("1765 682", "--repo is required"), ("1765 682 --repo %s" % CLARK, "does not name row"), ("1765 99999 --repo %s" % BF, "HTTP 404")):
            rc, out, kv = self.go("%s %s" % (args, self.A)); self.assertEqual((rc, kv.writes), (1, 0), out); self.assertIn(word, out)
        rc, out, kv = self.go("1765 682 --repo %s %s" % (BF, self.A), dume(edit=lambda r: r.update(status="failed"))); self.assertEqual((rc, kv.writes), (1, 0), out); self.assertIn("NOT CHECKED", out)
if __name__ == "__main__": unittest.main()
