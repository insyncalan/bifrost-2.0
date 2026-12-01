"""ledger_guard_bifrost_ci.patch applied to a temp copy of tower-ref/ledger_guard.py: for a bifrost-2.0 row 'Bifrost CI' counts as the Tests input only, 'Scan' stays required; a clark row is unchanged."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "ledger_guard_bifrost_ci.patch")
HEAD = "a" * 40; H8 = "a" * 8; BF = "insyncalan/bifrost-2.0"
KS = lambda: {"reads": {"by_cid": {}}, "closed_prs": {}}
def row(runs, repo=None, ck_extra=None):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks=dict({"runs": runs}, **(ck_extra or {})))
    if repo: g["repo"] = repo
    return dict(row=1, stage=6, pr=7, owner="Owner-x", gh_state=g)
class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), c.f)
        subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp)
        import importlib; c.m = importlib.import_module("ledger_guard")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger_guard", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def checks_miss(self, r):
        """the gate's missing items about the checks input (the read APPROVE items are outside this test)"""
        _, miss = self.m.stage7_check(dict(r, stage=6), {"stage": 7}, ks=KS(), by="x", wo=[(5, H8, "APPROVE", "Reader")], commits={})
        return miss
    def test_patch_applies_cleanly_dry_run(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), f)
        self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0)
        subprocess.run(["patch", "-s", f, os.path.join(HERE, "stage7_read_record.patch")], check=True)
        self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0)
    def test_bifrost_ci_counts_for_tests_only_and_scan_stays_required(self):
        # 1: a bifrost row with Bifrost CI + Scan success passes the checks input (also the writer's own form: 'Tests passed' with checks.repo)
        self.assertEqual(self.checks_miss(row([["Bifrost CI", "success", 1], ["Scan", "success", 2]], repo=BF)), [])
        self.assertEqual(self.checks_miss(row([["Tests passed", "success", 1], ["Scan", "success", 2]], ck_extra={"repo": BF, "source": "Bifrost CI"})), [])
        # 2: Bifrost CI only: fails on Scan, not on Tests; a red Bifrost CI fails on Tests
        miss = self.checks_miss(row([["Bifrost CI", "success", 1]], repo=BF))
        self.assertEqual([("Scan" in m, "Tests" in m) for m in miss], [(True, False)], miss)
        miss = self.checks_miss(row([["Bifrost CI", "failure", 1], ["Scan", "success", 2]], repo=BF))
        self.assertEqual([("Tests" in m) for m in miss], [True], miss)
        # 3: a clark row is unchanged: Bifrost CI is not Tests, Scan is not looked at by this check
        miss = self.checks_miss(row([["Bifrost CI", "success", 1], ["Scan", "success", 2]]))
        self.assertTrue(len(miss) == 1 and "no 'Tests passed' run" in miss[0], miss)
        self.assertEqual(self.checks_miss(row([["Tests passed", "success", 1]])), [])
if __name__ == "__main__": unittest.main()
