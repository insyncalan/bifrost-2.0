"""Row 2263: `ledger.remove` and `ledger.dispose` are Dum-E queue ops. The CLI no longer writes the KV for remove; the consumer runs ledger_remove.run (remove) and ledger_cmds.run (dispose); the allow list names jarvis and wanda.
Base files: the pinned live tower files in tower-patch/fixtures (sha256 checked); tower-patch/dume_ledger_remove_dispose.patch is applied to a temp copy with `patch -p1` (or the copy is used as it is when it already carries the patch).
Fake KV, no NATS, no GitHub, nothing written outside a temp directory. It is SKIPPED where the patch binary is missing."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, types, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
PATCH = os.path.join(TP, "dume_ledger_remove_dispose.patch")
BASE = {  # name in the tower -> (fixture file, sha256 of the live file)
    "dume_cli.py": ("dume_cli.live-f5514ea6.py", "f5514ea621d81217"),
    "dume_queue.py": ("dume_queue.live-9bdda2df.py", "9bdda2dfc2372d84"),
    "dume_consumer.py": ("dume_consumer.live-1ccdec33.py", "1ccdec3348b28cc5"),
    "ledger_remove.py": ("ledger_remove.live-f9b19e5c.py", "f9b19e5c6849ea76"),
    "ledger_cmds.py": ("ledger_cmds.live-5091fe8a.py", "5091fe8a4f930559"),
    "ledger_guard.py": ("ledger_guard.live-03-12-3c76e6df.py", "3c76e6df16300234"),
    "state/dume-allow.json": ("dume-allow.live-e3503089.json", "e350308937c6e14a"),
}
MODS = ("dume_queue", "dume_consumer", "ledger_remove", "ledger_cmds", "ledger_guard", "gh_shared", "ledger", "ledger_pr_read")
HAVE = bool(shutil.which("patch")) and os.path.isfile(PATCH)
NOW = 1796700000


class Entry:
    def __init__(self, value, revision): self.value, self.revision = value, revision


class KV:
    """one bucket: get, update (compare-and-set on the revision), delete (compare-and-set); counts every write"""
    def __init__(self, rows):
        self.rows = {str(k): (json.dumps(v).encode(), 1) for k, v in rows.items()}; self.writes = 0; self.deleted = []
    async def get(self, k):
        if k not in self.rows: raise KeyError(k)
        return Entry(*self.rows[k])
    async def update(self, k, data, last=None):
        if k not in self.rows or self.rows[k][1] != last: raise RuntimeError("wrong last sequence")
        self.rows[k] = (data if isinstance(data, bytes) else data.encode(), last + 1); self.writes += 1; return last + 1
    async def delete(self, k, last=None):
        if k not in self.rows or (last is not None and self.rows[k][1] != last): raise RuntimeError("wrong last sequence")
        del self.rows[k]; self.writes += 1; self.deleted.append(k)
    async def close(self): pass
    def row(self, k): return json.loads(self.rows[str(k)][0])


def rd_b(path):
    with open(path, "rb") as f: return f.read()


def rd(path):
    with open(path) as f: return f.read()


def ROW(n=2240, **k):
    d = dict(row=n, stage=0, release="", owner="", pr=None, gh_state={"issue_state": "closed"}); d.update(k); return d


@unittest.skipUnless(HAVE, "no patch binary or no tower-patch/dume_ledger_remove_dispose.patch")
class Ops(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (fx, sha) in BASE.items():
            src = os.path.join(FX, fx); assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "fixture %s is not the pinned file" % fx
            shutil.copy(src, os.path.join(c.tmp, name))
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=c.tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        for m in MODS: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.R = importlib.import_module("ledger_remove"); c.L = importlib.import_module("ledger_cmds")
    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)
    def setUp(self):
        self.arch = os.path.join(self.tmp, "archive"); self.off = os.path.join(self.tmp, "offboard.txt"); self.log = os.path.join(self.tmp, "fixes.log")
        for f in (self.off, self.log):
            if os.path.exists(f): os.remove(f)
        shutil.rmtree(self.arch, ignore_errors=True)
        self.R.ARCHIVE_DIR, self.R.OFFBOARD = self.arch, self.off
    def req(self, op, row, payload=None, by="jarvis", reason="probe issue", key=None):
        return self.Q.validate(self.Q.request(op, "plan", row, payload or {}, by, reason, key))
    def go(self, kv, req, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW))
    def archives(self): return sorted(os.listdir(self.arch)) if os.path.isdir(self.arch) else []

    def test_remove_retires_a_closed_issue_row_with_archive_and_log(self):
        kv = KV({2240: ROW()}); res = self.go(kv, self.req("ledger.remove", 2240))
        self.assertEqual((res["status"], kv.writes, kv.deleted, len(self.archives())), ("done", 1, ["2240"], 1), res)
        self.assertEqual(rd(self.off).split(), ["2240"]); self.assertEqual(len(rd(self.log).strip().splitlines()), 1)
        self.assertEqual(json.loads(rd(os.path.join(self.arch, self.archives()[0])))["row"]["gh_state"]["issue_state"], "closed")
        # the CLI sends the queue op and has no direct KV write left for remove
        cli = rd(os.path.join(self.tmp, "dume_cli.py"))
        self.assertNotIn('ledger_remove.run("remove"', cli); self.assertNotIn("import ledger_remove; return", cli)
        self.assertIn('cmd = "ledger"; a.insert(0, "remove")', cli)

    def test_open_and_unknown_issue_state_are_refused_and_a_disposition_row_is_retired(self):
        for state in ("open", None):
            kv = KV({2240: ROW(gh_state={"issue_state": state} if state else {})}); res = self.go(kv, self.req("ledger.remove", 2240))
            self.assertEqual((res["status"], kv.writes, self.archives()), ("failed", 0, []), res); self.assertIn("issue is not closed", res["detail"]["error"])
        kv = KV({2240: ROW(gh_state={}, disposition=dict(kind="not-planned", ref="2240", reason="probe issue", by="jarvis", ts=1))})
        res = self.go(kv, self.req("ledger.remove", 2240))
        self.assertEqual((res["status"], kv.writes, kv.deleted), ("done", 1, ["2240"]), res)

    def test_a_repeated_key_and_a_missing_row_write_nothing(self):
        kv = KV({2240: ROW()}); req = self.req("ledger.remove", 2240, key="remove-2240-1")
        self.assertEqual(self.go(kv, req)["status"], "done")
        missing = self.go(kv, req)   # the same request again: the row is gone, nothing is written
        self.assertEqual((missing["status"], kv.writes, len(self.archives())), ("failed", 1, 1), missing); self.assertIn("not in the ledger", missing["detail"]["error"])
        self.assertEqual(self.Q.request("ledger.remove", "plan", 2240, {}, "jarvis", "r", "remove-2240-1")["key"], "remove-2240-1")   # the client key is the request key: the consumer skips a key it already answered (handle(): 'skip ... already')
        kv2 = KV({}); res = self.go(kv2, self.req("ledger.remove", 99999))
        self.assertEqual((res["status"], kv2.writes), ("failed", 0), res)

    def test_dispose_is_carried_by_the_queue_and_refuses_a_bad_kind(self):
        kv = KV({2240: ROW(gh_state={})}); res = self.go(kv, self.req("ledger.dispose", 2240, dict(kind="not-planned", ref="2240")))
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)
        d = kv.row(2240); self.assertEqual((d["disposition"]["kind"], d["disposition"]["ref"], d["disposition"]["by"], d["disposition"]["reason"][:11]), ("not-planned", "2240", "jarvis", "probe issue"))
        self.assertEqual({k: v for k, v in d.items() if k not in ("disposition", "fix_log")}, ROW(gh_state={}))   # no other field changed
        with self.assertRaises(self.Q.Invalid): self.req("ledger.dispose", 2240, dict(kind="bogus", ref="2240"))
        with self.assertRaises(self.Q.Invalid): self.req("ledger.dispose", 2240, dict(kind="shipped"))
        with self.assertRaises(self.Q.Invalid): self.req("ledger.remove", 2240, reason="")
        self.assertEqual(kv.writes, 1)

    def test_a_dry_run_writes_nothing_and_the_allow_list_names_jarvis_and_wanda(self):
        kv = KV({2240: ROW()}); res = self.go(kv, self.req("ledger.remove", 2240), dry=True)
        self.assertEqual((res["status"], kv.writes, self.archives()), ("dry_run", 0, []), res)
        path = os.path.join(self.tmp, "state", "dume-allow.json")
        for op in ("ledger.remove", "ledger.dispose"):
            self.assertEqual([self.Q.allowed(op, who, path) for who in ("jarvis", "wanda", "parker", "cap", "romanoff")], [True, True, False, False, False], op)
        self.assertIn("ledger.remove", self.Q.LEDGER_OPS); self.assertIn("ledger.dispose", self.Q.LEDGER_OPS)


if __name__ == "__main__":
    unittest.main()
