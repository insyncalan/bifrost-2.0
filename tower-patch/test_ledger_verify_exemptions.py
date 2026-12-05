"""ledger_verify_exemptions.patch (row 2056 E): applied after ledger_verify_numbering2.patch to the live ledger_verify.py (fixtures/ledger_verify.live-b6dfbd5c.py).
I10 skips a record row (disposition kind shipped, no row pr, no gh_state pr); I13 skips a row marked tech_debt true. Everything else is read as before. Pure: check() over dict rows; nothing opened outside a temp directory."""
import hashlib, importlib.util, os, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "ledger_verify.live-b6dfbd5c.py")
P1, P2 = os.path.join(HERE, "ledger_verify_numbering2.patch"), os.path.join(HERE, "ledger_verify_exemptions.patch")
BASE_SHA = "b6dfbd5c715348318a0ad9dd1797acec8102f791cd34e4945a48b9aa1e7fcd88"
HAVE = hashlib.sha256(open(FIXTURE, "rb").read()).hexdigest() == BASE_SHA and bool(shutil.which("patch"))
NOW = 1796450000
KEYS = {"_rows_owner": {}}


def load(tmp, patches):
    f = os.path.join(tmp, "ledger_verify.py")
    shutil.copy(FIXTURE, f)
    for p in patches:
        r = subprocess.run(["patch", "-p1", "-i", p], cwd=tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("lv_" + str(len(patches)), f)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def row(n, stage, **kw):
    d = dict(row=n, stage=stage, release="1.4", title="T%d" % n, owner="cap", pr=None, hold="", src="x", by="cap", ts=NOW - 5, stage_numbering=2, gh_state=None)
    d.update(kw)
    return d


@unittest.skipUnless(HAVE, "fixture or patch binary missing")
class Exemptions(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.t1, c.t2 = tempfile.mkdtemp(), tempfile.mkdtemp()
        c.before, c.after = load(c.t1, [P1]), load(c.t2, [P1, P2])

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.t1, ignore_errors=True)
        shutil.rmtree(c.t2, ignore_errors=True)

    def viol(self, rows, m):
        res = m.check({str(r["row"]): r for r in rows}, KEYS, NOW, scope="all")
        return {k: v for k, v in res["viol"].items() if v}

    SHIPPED = dict(kind="shipped", ref="r", reason="record row", by="jarvis", ts=1)

    def test_a_shipped_record_row_without_a_pr_has_no_i10_red_first(self):
        r = row(1, 5, disposition=dict(self.SHIPPED))
        self.assertIn("I10", self.viol([r], self.before))
        self.assertNotIn("I10", self.viol([r], self.after))

    def test_the_exemption_is_only_for_shipped_and_no_pr_anywhere(self):
        for name, r in (("no disposition", row(1, 5)), ("superseded", row(1, 5, disposition=dict(self.SHIPPED, kind="superseded"))),
                        ("not a dict", row(1, 5, disposition="shipped")), ("row pr set to another than gh", row(1, 5, pr=7, gh_state={"pr": 8, "pr_state": "merged"})),
                        ("gh pr but no row pr", row(1, 5, gh_state={"pr": 8, "pr_state": "merged"}, disposition=dict(self.SHIPPED)))):
            self.assertIn("I10", self.viol([r], self.after), name)

    def test_a_row_below_stage_3_and_a_row_with_its_pr_are_unchanged(self):
        self.assertEqual(self.viol([row(1, 2)], self.after).get("I10"), None)
        ok = row(1, 5, pr=7, gh_state={"pr": 7, "pr_state": "merged"})
        self.assertEqual(self.viol([ok], self.after).get("I10"), None)

    def test_a_tech_debt_row_with_release_none_has_no_i13_red_first(self):
        for rel in ("", None, "none"):
            r = row(1, 5, release=rel, tech_debt=True)
            self.assertIn("I13", self.viol([r], self.before), repr(rel))
            self.assertNotIn("I13", self.viol([r], self.after), repr(rel))

    def test_the_marker_must_be_true_and_other_rows_still_have_i13(self):
        for bad in (False, None, 1, "true", "yes"):
            self.assertIn("I13", self.viol([row(1, 5, release="", tech_debt=bad)], self.after), repr(bad))
        self.assertIn("I13", self.viol([row(1, 5, release="")], self.after))
        self.assertIn("I13", self.viol([row(1, 3, release="none")], self.after))

    def test_a_tech_debt_row_with_a_v_label_and_no_release_still_has_i13(self):
        for st in (1, 5):
            r = row(1, st, release="", tech_debt=True, gh_state={"labels": ["v1.4"]})
            self.assertIn("I13", self.viol([r], self.before), st)
            self.assertIn("I13", self.viol([r], self.after), st)
        r = row(1, 1, release="", tech_debt=True, gh_state={"labels": ["bug"]})
        self.assertNotIn("I13", self.viol([r], self.after))

    def test_every_other_result_is_the_same_before_and_after(self):
        rows = [row(1, 1), row(2, 4, pr=9, gh_state={"pr": 9, "pr_state": "open"}), row(3, 2, release=""), row(4, 6, pr=5, gh_state={"pr": 5, "pr_state": "merged"})]
        self.assertEqual(self.viol(rows, self.before), self.viol(rows, self.after))


if __name__ == "__main__":
    unittest.main()
