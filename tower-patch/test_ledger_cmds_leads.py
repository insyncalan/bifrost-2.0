"""ledger_cmds_leads.patch: `own` accepts the QA lead (hawkeye) as a row owner (1-12). Fake KV; NATS and GitHub never touched, nothing written outside a temp directory.
Applies the patch to the live ~/wo/ledger_cmds.py (or LEDGER_CMDS_BASE=FILE, same sha256), or uses that file as it is once patched (the tower after apply).
It is SKIPPED where neither file is present: the live file is not kept in this repo."""
import asyncio, hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.append(os.path.dirname(HERE))   # the parent is ~/wo on the tower
PATCH = os.path.join(HERE, "ledger_cmds_leads.patch"); REF = os.path.join(HERE, "..", "tower-ref")
BASE = os.environ.get("LEDGER_CMDS_BASE") or os.path.expanduser("~/wo/ledger_cmds.py")
BASE_SHA = "33d528db38f2f112feb3c008bccf609e1b30cf6e0c79a09e6e5ca2e00181ee44"
PATCHED_SHA = "5091fe8a4f930559060628a9fb52257ad66ed604032ee3a230afb0f2f3219d03"
BEFORE = ("banner", "cap", "friday", "hill", "jarvis", "lang", "parker", "romanoff", "stark", "wanda")
SHA = hashlib.sha256(open(BASE, "rb").read()).hexdigest() if os.path.isfile(BASE) else None
HAVE = SHA == PATCHED_SHA or bool(SHA == BASE_SHA and shutil.which("patch"))
SKIP = "no live ledger_cmds.py (sha256 %s, or %s once patched) or no patch binary: set LEDGER_CMDS_BASE" % (BASE_SHA[:12], PATCHED_SHA[:12])
def applied(tmp):
    """the ledger_cmds module loaded from a copy of BASE, with the patch applied when BASE is not patched yet (no patch file: the copy stays as it is, so the tests fail)"""
    f = os.path.join(tmp, "ledger_cmds.py"); shutil.copy(BASE, f)
    if SHA == BASE_SHA and os.path.isfile(PATCH):
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True); assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    sys.path.append(REF)   # ledger and ledger_guard where there is no ~/wo
    sp = importlib.util.spec_from_file_location("ledger_cmds_leads_applied", f); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    assert hashlib.sha256(open(BASE, "rb").read()).hexdigest() == SHA   # the base file is never changed
    return m
class KV:
    def __init__(self, owner=""): self.row, self.writes = dict(row=1915, stage=0, owner=owner, pr=None), 0
    async def get(self, k): return type("E", (), dict(value=json.dumps(self.row).encode(), revision=1))()
    async def update(self, k, data, last=None): self.row = json.loads(data); self.writes += 1; return 2
    async def close(self): pass
@unittest.skipUnless(HAVE, SKIP)
class Own(unittest.TestCase):
    @classmethod
    def setUpClass(c): c.tmp = tempfile.mkdtemp(); c.m = applied(c.tmp)
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)
    def go(self, name, owner="", apply=True):
        kv, out = KV(owner), []
        async def opener(): return kv, kv
        args = ["1915", name, "--by", "wanda"] + (["--apply"] if apply else [])
        rc = asyncio.run(self.m.run("own", args, opener=opener, out=out.append, log_path=os.path.join(self.tmp, "log"), now=1))
        return rc, " ".join(out), kv
    def test_qa_lead_is_set_as_owner(self):
        rc, out, kv = self.go("hawkeye"); self.assertEqual((rc, kv.writes, kv.row["owner"], kv.row["stage"]), (0, 1, "hawkeye", 0), out)
        self.assertEqual(kv.row["fix_log"][-1]["cmd"], "own")
    def test_qa_lead_dry_run_writes_nothing(self):
        rc, out, kv = self.go("hawkeye", apply=False); self.assertEqual((rc, kv.writes), (0, 0), out); self.assertIn("DRY RUN", out)
    def test_qa_lead_any_case_is_stored_lower(self):
        rc, out, kv = self.go("Hawkeye"); self.assertEqual((rc, kv.row["owner"]), (0, "hawkeye"), out)
    def test_row_already_owned_by_the_qa_lead_says_so(self):
        rc, out, kv = self.go("hawkeye", owner="hawkeye"); self.assertEqual((rc, kv.writes), (1, 0), out); self.assertIn("already owned by hawkeye", out)
    def test_row_owned_by_the_qa_lead_can_move_to_another_lead(self):
        rc, out, kv = self.go("cap", owner="hawkeye"); self.assertEqual((rc, kv.row["owner"]), (0, "cap"), out)
    def test_earlier_names_still_accepted(self):
        for name in BEFORE:
            rc, out, kv = self.go(name); self.assertEqual((rc, kv.row["owner"]), (0, name), out)
    def test_unknown_name_still_refused(self):
        for name in ("nobody", "hawk", "hawkeye2"):
            rc, out, kv = self.go(name); self.assertEqual((rc, kv.writes), (1, 0), out); self.assertIn("owner must be one of", out)
    def test_list_is_the_earlier_names_plus_one(self):
        self.assertEqual(self.m.LEADS, set(BEFORE) | {"hawkeye"})
if __name__ == "__main__": unittest.main()
