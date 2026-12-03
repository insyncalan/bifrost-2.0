"""hawkeye_known_lead.patch: the QA lead (hawkeye) is a known name in dume_queue (ledger.own owner), ledger_verify (I15, I16, I15 fix line) and web/stage_hist (display) (1-12).
No requester allow list changes. NATS and GitHub never touched, nothing written outside a temp directory.
Applies the patch to copies of the live ~/wo files (or those under WO_BASE=DIR, same sha256), or uses them as they are once patched (the tower after apply).
It is SKIPPED where the files are not present: they are not kept in this repo."""
import hashlib, importlib.util, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "hawkeye_known_lead.patch")
BASE = os.environ.get("WO_BASE") or os.path.expanduser("~/wo")
SHAS = {   # file: (live before, patched)
    "dume_queue.py": ("cb8ed2c59456f4660161e1d5f223abeafca11c3922bdb0ffb62666a9d86b68c6", "be6b4e4cf6b5d123b2c7d3c66e33239e79f0ce170d3a75034f44bd5e5512a346"),
    "ledger_verify.py": ("8f5964a670c9ea86b4c56bd12f55e167c973dc253b50abfef6208e088726f6b9", "b62c97e98d540d473bc65ac8dc631fadfaa0dc84510a6db7220d29f5c7e04e89"),
    "web/stage_hist.py": ("54b6382628163fccee49e94e72ecd58c471e5d03c1ec9477cedaf2e1ab1aad4e", "1a7cd4983460ae2cccbe0110e03e8ef5382dbb28e504853509106d2d6d477feb")}
def sha(f): return hashlib.sha256(open(f, "rb").read()).hexdigest() if os.path.isfile(f) else None
FOUND = {n: sha(os.path.join(BASE, n)) for n in SHAS}
PATCHED = all(FOUND[n] == SHAS[n][1] for n in SHAS)
HAVE = PATCHED or bool(all(FOUND[n] == SHAS[n][0] for n in SHAS) and shutil.which("patch"))
SKIP = "the live files under %s are not all at the expected sha256 (all before, or all patched), or no patch binary: set WO_BASE" % BASE
TEAM = ("cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "tower")
LEADS = set(TEAM) - {"tower"}
def applied(tmp):
    """the three modules loaded from copies of BASE, with the patch applied when BASE is not patched yet (no patch file: the copies stay as they are, so the tests fail)"""
    for n in SHAS:
        os.makedirs(os.path.dirname(os.path.join(tmp, n)), exist_ok=True); shutil.copy(os.path.join(BASE, n), os.path.join(tmp, n))
    if not PATCHED and os.path.isfile(PATCH):
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True); assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    out, path = [], list(sys.path)
    for n in SHAS:
        sp = importlib.util.spec_from_file_location(os.path.basename(n)[:-3] + "_hawkeye_applied", os.path.join(tmp, n)); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); out.append(m)
    sys.path[:] = path
    assert {n: sha(os.path.join(BASE, n)) for n in SHAS} == FOUND   # the base files are never changed
    return out
def row(n, **kw):
    d = dict(row=n, stage=2, release="1.3.4", title="Title %d" % n, owner="", pr=None, hold="", gh_state=dict(issue_state="open", labels=[])); d.update(kw); return d
@unittest.skipUnless(HAVE, SKIP)
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.Q, c.V, c.H = applied(c.tmp); c.Q.ST = os.path.join(c.tmp, "no-state")   # no dume-allow.json: the defaults decide
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)
class DumeOwn(Base):
    def own(self, owner, by="wanda"): return self.Q.validate(self.Q.request("ledger.own", self.Q.REPOS["plan"], "1915", dict(owner=owner), by, "t", None))
    def test_qa_lead_is_accepted_as_owner(self):
        for name in ("hawkeye", "Hawkeye"): self.assertEqual(self.own(name)["payload"]["owner"], name)
    def test_earlier_owners_still_accepted(self):
        for name in sorted(LEADS): self.own(name)
    def test_other_names_still_refused_and_the_message_lists_the_qa_lead(self):
        for name in ("nobody", "tower", "hawk", "hawkeye2", ""):
            with self.assertRaises(self.Q.Invalid) as e: self.own(name)
            self.assertIn("ledger.own needs payload.owner:", str(e.exception)); self.assertIn("hawkeye", str(e.exception).split("payload.owner:")[1].split("|"))
    def test_no_default_requester_list_gains_the_qa_lead(self):
        self.assertEqual(self.Q.TEAM, TEAM)
        for op, who in self.Q.ALLOW_DEFAULT.items(): self.assertNotIn("hawkeye", who, op)
    def test_qa_lead_as_requester_still_refused(self):
        with self.assertRaises(self.Q.Invalid) as e: self.own("cap", by="hawkeye")
        self.assertIn("not on the allow list", str(e.exception))
class Verify(Base):
    def bad(self, inv, **kw): return self.V.check({"2": row(2, **kw)}, {}, 1_800_000_000, "all")["viol"][inv]
    def test_hold_by_the_qa_lead_is_a_lead_name(self):
        for name in ("hawkeye", "Hawkeye"): self.assertEqual(self.bad("I16", hold=name, hold_reason="r"), [])
    def test_hold_by_an_unknown_name_or_without_reason_still_fails(self):
        self.assertTrue(self.bad("I16", hold="nobody", hold_reason="r")); self.assertTrue(self.bad("I16", hold="hawkeye", hold_reason=" "))
    def test_list_is_the_earlier_names_plus_one(self):
        self.assertEqual(self.V.LEADS, LEADS | {"hawkeye"})
    def has(self, ref): return self.V.has_owner(2, row(2, gh_state=dict(head_ref=ref)), {})
    def test_qa_lead_branch_names_the_owner(self):
        for ref in ("team-hawkeye-2-fix-thing", "team-hawkeye-7-2"): self.assertTrue(self.has(ref), ref)
    def test_earlier_branches_still_count(self):
        for name in ("cap", "banner", "stark"): self.assertTrue(self.has("team-%s-2-x" % name), name)
    def test_other_row_or_name_is_not_an_owner(self):
        for ref in ("team-hawkeye-99-x", "team-hawkeye-x", "team-hawk-2-x", "team-hawkeye2-2-x", "team-bob-2-x"): self.assertFalse(self.has(ref), ref)
    def test_owner_fix_line_offers_the_qa_lead(self):
        self.assertEqual(self.V.fix_lines("I15", 2, row(2)), ["ledger.py own 2 <cap|banner|stark|hawkeye> --by Jarvis --apply"])
class History(Base):
    def move(self, by, reason=""): return self.H.build([dict(by=by, reason=reason, ts=1795377672, old=dict(stage=1), new=dict(stage=2))])[0]
    def test_qa_lead_is_a_named_actor(self):
        self.assertEqual(self.move("hawkeye")["by"], "Hawkeye")
    def test_qa_lead_is_named_as_orderer_and_relay(self):
        h = self.move("jarvis", "Hawkeye 21:30: QA pass"); self.assertEqual((h["by"], h["ordered_by"]), ("Jarvis", "Hawkeye"))
        self.assertEqual(self.move("jarvis", "Alan 23:00 via Hawkeye: go")["via"], "Hawkeye")
    def test_unknown_actor_still_not_recorded(self):
        self.assertEqual(self.move("nobody")["by"], self.H.NOT_REC)
if __name__ == "__main__": unittest.main()
