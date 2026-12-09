"""Row 2264: `ledger.setpr` is a Dum-E queue op: it sets a row's FIRST PR number, only when that PR exists on GitHub and names the row, through ledger_guard.write; the consumer reads the PR with its own GitHub call, never through dume_cli (it would wait for itself).
Base files: the pinned live tower files in tower-patch/fixtures (sha256 checked), then tower-patch/dume_ledger_remove_dispose.patch (row 2263) and tower-patch/dume_ledger_setpr.patch applied to a temp copy with `patch -p1`.
Fake KV, a stub GitHub transport, no NATS, nothing written outside a temp directory. It needs the `patch` program (a missing one is an error, never a skip)."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, time, types, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
PATCHES = [os.path.join(TP, "dume_ledger_remove_dispose.patch"), os.path.join(TP, "dume_ledger_setpr.patch")]
BASE = {  # name in the tower -> (file, sha256 prefix of the live file)
    "dume_cli.py": (os.path.join(FX, "dume_cli.live-f5514ea6.py"), "f5514ea621d81217"),
    "dume_queue.py": (os.path.join(FX, "dume_queue.live-9bdda2df.py"), "9bdda2dfc2372d84"),
    "dume_consumer.py": (os.path.join(FX, "dume_consumer.live-1ccdec33.py"), "1ccdec3348b28cc5"),
    "ledger_remove.py": (os.path.join(FX, "ledger_remove.live-f9b19e5c.py"), "f9b19e5c6849ea76"),
    "ledger_cmds.py": (os.path.join(FX, "ledger_cmds.live-5091fe8a.py"), "5091fe8a4f930559"),
    "ledger_guard.py": (os.path.join(FX, "ledger_guard.live-03-12-3c76e6df.py"), "3c76e6df16300234"),
    "ledger.py": (os.path.join(FX, "ledger.live-796f577a.py"), "796f577a4c395498"),
    "ledger_pr_read.py": (os.path.join(TP, "ledger_pr_read.py"), "d57c1124bc3f9777"),
    "state/dume-allow.json": (os.path.join(FX, "dume-allow.live-e3503089.json"), "e350308937c6e14a"),
}
MODS = ("dume_queue", "dume_consumer", "ledger_remove", "ledger_cmds", "ledger_guard", "gh_shared", "ledger", "ledger_pr_read")
NOW = 1796700000
BIF = "insyncalan/bifrost-2.0"


def rd_b(path):
    with open(path, "rb") as f: return f.read()


class Entry:
    def __init__(self, value, revision): self.value, self.revision = value, revision


class KV:
    def __init__(self, rows):
        self.rows = {str(k): (json.dumps(v).encode(), 1) for k, v in rows.items()}; self.writes = 0
    async def get(self, k):
        if k not in self.rows: raise KeyError(k)
        return Entry(*self.rows[k])
    async def update(self, k, data, last=None):
        if k not in self.rows or self.rows[k][1] != last: raise RuntimeError("wrong last sequence")
        self.rows[k] = (data if isinstance(data, bytes) else data.encode(), last + 1); self.writes += 1; return last + 1
    async def close(self): pass
    def row(self, k): return json.loads(self.rows[str(k)][0])


def ROW(n=2244, **k):
    d = dict(row=n, stage=2, release="1.6", owner="parker", pr=None, gh_state={}); d.update(k); return d


class Transport:
    """the consumer's GitHub call, stubbed: records every path; answers from a dict of path -> (status, body)"""
    def __init__(self, answers): self.answers, self.paths = answers, []
    def __call__(self, method, path, body=None):
        self.paths.append((method, path)); return self.answers.get(path, (404, {"message": "Not Found"}))


def PR(n=1105, title="Row 2244: p and rank on the KV row", state="closed", merged="2026-12-08T07:00:00Z", body=""):
    return (200, dict(number=n, title=title, body=body, state=state, merged_at=merged))


class Setpr(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in BASE.items():
            assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        for p in PATCHES:
            r = subprocess.run(["patch", "-p1", "-i", p], cwd=c.tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        for m in MODS: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds"); c.P = importlib.import_module("ledger_pr_read")
    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)
    def setUp(self): self.log = os.path.join(self.tmp, "fixes.log")
    def req(self, row, pr=1105, repo=BIF, by="jarvis", reason="first PR of the row", key=None):
        return self.Q.validate(self.Q.request("ledger.setpr", "plan", row, dict(pr=pr, repo=repo), by, reason, key))
    def go(self, kv, req, tr, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW, call=tr))

    def test_setpr_sets_the_first_pr_and_changes_nothing_else(self):
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)
        d = kv.row(2244); self.assertEqual(d["pr"], 1105)
        self.assertEqual({k: v for k, v in d.items() if k not in ("pr", "fix_log")}, {k: v for k, v in ROW().items() if k != "pr"})   # 0 other fields changed
        self.assertEqual([x["cmd"] for x in d["fix_log"]], ["setpr"])

    def test_a_row_with_a_pr_is_refused(self):
        kv = KV({2244: ROW(pr=1104)}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], kv.writes, tr.paths), ("failed", 0, []), res); self.assertIn("row 2244 has pr 1104", res["detail"]["error"])   # refused before any GitHub read

    def test_a_pr_that_does_not_name_the_row_is_refused(self):
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR(title="Row 2300: something else")}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], kv.writes), ("failed", 0), res); self.assertIn("does not name row 2244", res["detail"]["error"])
        tr = Transport({}); res = self.go(kv, self.req(2244, pr=9999), tr)   # a PR that does not exist (404): NOT CHECKED, refused
        self.assertEqual((res["status"], kv.writes), ("failed", 0), res); self.assertIn("NOT CHECKED", res["detail"]["error"])

    def test_a_repeated_key_writes_once(self):
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); req = self.req(2244, key="setpr-2244-1")
        first = self.go(kv, req, tr); second = self.go(kv, req, tr)
        self.assertEqual((first["status"], second["status"], kv.writes), ("done", "noop", 1), (first, second))
        self.assertEqual(self.Q.request("ledger.setpr", "plan", 2244, dict(pr=1105, repo=BIF), "jarvis", "r", "setpr-2244-1")["key"], "setpr-2244-1")   # the client key is the request key: the consumer skips a key it already answered

    def test_the_consumer_reads_the_pr_with_its_own_call_and_never_waits_on_itself(self):
        def boom(*a, **k): raise AssertionError("the consumer started dume_cli or a subprocess: it would wait for its own answer")
        orig_run, orig_rd = subprocess.run, self.P.run
        subprocess.run, self.P.run = boom, boom
        try:
            kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); t0 = time.time(); res = self.go(kv, self.req(2244), tr)
        finally:
            subprocess.run, self.P.run = orig_run, orig_rd
        self.assertEqual((res["status"], kv.writes, tr.paths), ("done", 1, [("GET", "repos/%s/pulls/1105" % BIF)]), res)
        self.assertLess(time.time() - t0, 10)   # far under the 60 s wait of the CLI route
        self.assertIsNone(self.L.PR_READER)   # the reader is removed again

    def test_the_payload_takes_only_pr_and_repo_and_the_allow_list_names_jarvis_and_wanda(self):
        Q = self.Q
        for bad in (dict(pr=1105, repo="plan"), dict(pr=True, repo=BIF), dict(pr=0, repo=BIF), dict(pr=1105, repo=BIF, replace_merged=True), dict(pr=1105, repo=BIF, body_verified_by="x"), dict(pr=1105)):
            with self.assertRaises(Q.Invalid, msg=str(bad)): Q.validate(Q.request("ledger.setpr", "plan", 2244, bad, "jarvis", "r"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.setpr", "plan", 2244, dict(pr=1105, repo=BIF), "jarvis", ""))
        path = os.path.join(self.tmp, "state", "dume-allow.json")
        self.assertEqual([Q.allowed("ledger.setpr", who, path) for who in ("jarvis", "wanda", "parker", "cap", "romanoff")], [True, True, False, False, False])


class Reader2281(Setpr):
    """row 2281: the four faults Hawkeye found in the setpr reader. The tree is the 2263, 2264 and 2286 (replace_merged) patches plus tower-patch/dume_ledger_setpr_reader.patch (the 6 tests above run again on it)."""
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in BASE.items():
            assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        for p in PATCHES + [os.path.join(TP, "dume_ledger_setpr_replace_merged.patch"), os.path.join(TP, "dume_ledger_setpr_reader.patch")]:
            r = subprocess.run(["patch", "-p1", "-i", p], cwd=c.tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        for m in MODS: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds"); c.P = importlib.import_module("ledger_pr_read"); c.G = importlib.import_module("ledger")

    def test_the_payload_takes_only_pr_and_repo_and_the_allow_list_names_jarvis_and_wanda(self):   # same test as in Setpr, minus replace_merged=True: the 2286 patch (applied here) accepts it
        Q = self.Q
        for bad in (dict(pr=1105, repo="plan"), dict(pr=True, repo=BIF), dict(pr=0, repo=BIF), dict(pr=1105, repo=BIF, body_verified_by="x"), dict(pr=1105)):
            with self.assertRaises(Q.Invalid, msg=str(bad)): Q.validate(Q.request("ledger.setpr", "plan", 2244, bad, "jarvis", "r"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.setpr", "plan", 2244, dict(pr=1105, repo=BIF), "jarvis", ""))
        path = os.path.join(self.tmp, "state", "dume-allow.json")
        self.assertEqual([Q.allowed("ledger.setpr", who, path) for who in ("jarvis", "wanda", "parker", "cap", "romanoff")], [True, True, False, False, False])

    def test_a_title_number_longer_than_four_digits_names_no_row(self):
        for title, want in (("Row 22441: x", set()), ("Row 2244: x", {2244}), ("rows 1353, 1285, 1347", {1353, 1285, 1347}), ("#2244", {2244}), ("2244 x", {2244}), ("Row 224: x", {224})):
            self.assertEqual(self.G.prrows(dict(title=title, body="")) | self.L.pr_names_rows(dict(title=title, body="")), want, title)
        self.assertEqual(self.G.prrows(dict(title="x", body="Row: 22441")), set())   # the body Row line, a separate hunk
        self.assertEqual(self.G.prrows(dict(title="x", body="Rows: 2244, 1353")), {2244, 1353})
        self.assertEqual(self.L.pr_names_rows(dict(title="rows 1353, 22441", body="")), {1353})   # pr_names_rows: a longer number in a title list names no row
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR(title="Row 22441: x")}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], kv.writes), ("failed", 0), res); self.assertIn("does not name row 2244", res["detail"]["error"])

    def test_a_payload_repo_that_differs_from_the_row_repo_is_refused(self):
        for gh in (dict(repo="insyncalan/clark"), dict(checks=dict(repo="insyncalan/clark"))):
            kv = KV({2244: ROW(gh_state=gh)}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
            self.assertEqual((res["status"], kv.writes, tr.paths), ("failed", 0, []), res); self.assertIn("gh_state names repo insyncalan/clark, not %s" % BIF, res["detail"]["error"])
        kv = KV({2244: ROW(gh_state=dict(repo=BIF))}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)   # the same repo, and a row with no repo (the first test above), stay as they were

    def test_a_boolean_number_is_not_a_pr_number(self):
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1" % BIF: (200, dict(number=True, title="Row 2244: x", body="", state="closed", merged_at="2026-12-08T07:00:00Z"))}); res = self.go(kv, self.req(2244, pr=1), tr)
        self.assertEqual((res["status"], kv.writes), ("failed", 0), res); self.assertIn("NOT CHECKED", res["detail"]["error"])
        tr = Transport({"repos/%s/pulls/1" % BIF: PR(n=1, title="Row 2244: x")}); res = self.go(kv, self.req(2244, pr=1), tr)
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)

    def test_the_result_counts_the_pr_read(self):
        kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
        self.assertEqual((res["status"], res["gh_calls"], len(tr.paths)), ("done", 1, 1), res)
        kv = KV({2244: ROW(pr=1104)}); tr = Transport({}); res = self.go(kv, self.req(2244), tr)   # refused before the reader
        self.assertEqual((res["status"], res["gh_calls"], tr.paths), ("failed", 0, []), res)

    def test_a_refusal_that_says_already_is_not_a_noop(self):
        for title, row in (("Row 2300: already fixed", 2244), ("Row 22441: already done", 2244)):
            kv = KV({2244: ROW()}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR(title=title)}); res = self.go(kv, self.req(row), tr)
            self.assertEqual((res["status"], kv.writes), ("failed", 0), (title, res))
        kv = KV({2244: ROW(pr=1105)}); res = self.go(kv, self.req(2244), Transport({}))   # the PR is already on the row: the one real noop of setpr
        self.assertEqual((res["status"], kv.writes), ("noop", 0), res)

    def test_a_non_dict_gh_state_is_refused(self):
        for g in ("x", ["a"], 7, {"checks": "x"}, {"checks": ["a"]}):
            kv = KV({2244: ROW(gh_state=g)}); tr = Transport({"repos/%s/pulls/1105" % BIF: PR()}); res = self.go(kv, self.req(2244), tr)
            self.assertEqual((res["status"], kv.writes, tr.paths), ("failed", 0, []), (g, res))


if __name__ == "__main__":
    unittest.main()
