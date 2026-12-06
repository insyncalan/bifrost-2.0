"""ledger_verify_numbering2.patch (row 2056 G): the tower ledger_verify.py reads a row with stage_numbering 2 by the new numbers. I2 needs only the new fields, I4 only for stage 3-4. A row without stage_numbering 2 is read as before.
Applies the patch to the live ~/wo/ledger_verify.py (or LEDGER_VERIFY_BASE=FILE, same sha256), else to fixtures/ledger_verify.live-b6dfbd5c.py (the same bytes), or uses a file as it is once patched. Runs everywhere with a patch binary.
Pure: check() over dict rows; no NATS, no GitHub, nothing written outside a temp directory."""
import hashlib, importlib.util, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "ledger_verify_numbering2.patch")
FIXTURE = os.path.join(HERE, "fixtures", "ledger_verify.live-b6dfbd5c.py")      # the live tower file of 05-12 17:31 (Jarvis), kept here so the tests run in CI too
BASE_SHA = "b6dfbd5c715348318a0ad9dd1797acec8102f791cd34e4945a48b9aa1e7fcd88"
PATCHED_SHA = "89e3935b99c2e196edb5f2e7dc258e7ef5a76fac3e61b0fe5533703b4bf4fd84"


def _sha(f):
    return hashlib.sha256(open(f, "rb").read()).hexdigest() if f and os.path.isfile(f) else None


# the first of: LEDGER_VERIFY_BASE, the live ~/wo file, the fixture, that is the base or the patched file (a different live file is skipped over, never patched)
BASE = next((f for f in (os.environ.get("LEDGER_VERIFY_BASE"), os.path.expanduser("~/wo/ledger_verify.py"), FIXTURE) if _sha(f) in (BASE_SHA, PATCHED_SHA)), None)
SHA = _sha(BASE)
HAVE = bool(BASE) and (SHA == PATCHED_SHA or bool(shutil.which("patch")))
SKIP = "no ledger_verify.py of sha256 %s (or %s once patched) or no patch binary" % (BASE_SHA[:12], PATCHED_SHA[:12])
NOW = 1796450000
NEW = ["row", "stage", "release", "title", "owner", "pr", "hold", "src", "by", "ts", "stage_numbering"]


def load(tmp, patched=True):
    f = os.path.join(tmp, "ledger_verify.py")
    shutil.copy(BASE, f)
    if SHA == BASE_SHA and patched:
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("ledger_verify_n2_" + str(patched), f)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    assert hashlib.sha256(open(BASE, "rb").read()).hexdigest() == SHA      # the base file is never changed
    return m


def new_row(n, stage, **kw):
    d = dict(row=n, stage=stage, release="1.4", title="T%d" % n, owner="cap", pr=None, hold="", src="x", by="cap", ts=NOW - 5, stage_numbering=2)
    d.update(kw)
    return d


def old_row(n, stage, **kw):
    d = new_row(n, stage, signed_by="a", order_source="o", via_script=None, script_owner=None, gh_state={}, last_synced=NOW - 5, dirty=None, **kw)
    del d["stage_numbering"]
    return d


KEYS = {"_keeper_prs": {"open": []}, "_keeper_rel": {"releases": []}, "_keeper_meta": {"last_ok": NOW}}


@unittest.skipUnless(HAVE, SKIP)
class Numbering2(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        c.m = load(c.tmp)
        c.tmp0 = tempfile.mkdtemp()
        c.m0 = load(c.tmp0, patched=False) if SHA == BASE_SHA else None

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)
        shutil.rmtree(c.tmp0, ignore_errors=True)

    def viol(self, rows, mod=None):
        m = mod or self.m
        res = m.check({str(r["row"]): r for r in rows}, KEYS, NOW, scope="all")
        return {k: v for k, v in res["viol"].items() if v}

    def test_a_new_numbers_row_with_only_the_new_fields_has_no_i2(self):
        for st in range(0, 7):
            self.assertNotIn("I2", self.viol([new_row(1, st)]), st)

    def test_the_old_reading_flags_the_same_row_red_first(self):
        if self.m0 is None:
            self.skipTest("live file already patched: no unpatched copy to compare")
        self.assertIn("I2", self.viol([new_row(1, 1)], self.m0))

    def test_a_new_numbers_row_missing_a_new_field_still_has_i2(self):
        for f in NEW:
            if f == "row":
                continue
            r = new_row(1, 1)
            del r[f]
            self.assertIn("I2", self.viol([r]), f)

    def test_the_marker_must_be_the_int_2(self):
        for bad in (1, 3, True, "2", 2.0, None):
            self.assertIn("I2", self.viol([new_row(1, 1, stage_numbering=bad)]), repr(bad))

    def test_new_numbers_title_ts_and_stage_checks_stay(self):
        self.assertIn("I2", self.viol([new_row(1, 1, title=" ")]))
        self.assertIn("I2", self.viol([new_row(1, 1, ts="x")]))
        self.assertIn("I2", self.viol([new_row(1, 1, last_synced="x")]))

    def test_i4_only_for_stage_3_and_4_on_new_numbers(self):
        for st in (0, 1, 2, 5, 6):
            self.assertNotIn("I4", self.viol([new_row(1, st)]), st)
        for st in (3, 4):
            self.assertIn("I4", self.viol([new_row(1, st)]), st)
            self.assertNotIn("I4", self.viol([new_row(1, st, gh_state={"pr_state": "open", "pr": 7}, pr=7)]), st)

    def test_old_numbers_rows_are_read_exactly_as_before(self):
        for st in range(0, 9):
            full = old_row(1, st)
            self.assertNotIn("I2", self.viol([full]), st)
            self.assertEqual(("I4" in self.viol([full])), 3 <= st <= 6, st)
        for f in ("signed_by", "order_source", "via_script", "script_owner", "gh_state", "last_synced", "dirty"):
            r = old_row(1, 1)
            del r[f]
            self.assertIn("I2", self.viol([r]), f)
        self.assertIn("I2", self.viol([new_row(1, 1, stage_numbering=1)]))      # marker 1 = old numbers: the old fields are required

    def test_old_and_new_rows_side_by_side_and_the_old_checker_agrees_on_the_old_row(self):
        rows = [old_row(1, 4), new_row(2, 4), new_row(3, 1)]
        v = self.viol(rows)
        self.assertEqual((sorted(v.get("I4", [])), v.get("I2")), ([1, 2], None))
        if self.m0 is not None:
            self.assertEqual(self.viol([old_row(1, 4)], self.m0), self.viol([old_row(1, 4)]))

    def test_a_row_written_by_kv_intake_has_no_i1_and_no_i2(self):      # clark-plan #2115: the intake row carries row (int), release, owner, pr, hold and an int ts
        sys.path.insert(0, os.path.join(HERE, "..", "engine"))
        from bifrost import kv_intake
        r = kv_intake.new_row({"ticket": "7", "time": "2026-12-01T04:00:00Z", "evidence": "https://github.com/insyncalan/clark-plan/issues/7"}, "A new ticket")
        r["ts"] = min(r["ts"], NOW - 5)      # the check reads ts against the fixed test clock only for I3 and I8; keep it in the past
        v = self.viol([r])
        self.assertNotIn("I1", v)
        self.assertNotIn("I2", v)
        old = dict(r)      # the row as it was written before this fix: no row, text ts, no release, owner, pr, hold
        for k in ("row", "release", "owner", "pr", "hold"):
            del old[k]
        old["ts"] = "2026-12-01T04:00:00Z"
        res = self.m.check({"7": old}, KEYS, NOW, scope="all")
        self.assertEqual(res["viol"]["I1"], [7])      # without row the record is dropped at I1 (the check then never reaches I2)


if __name__ == "__main__":
    unittest.main()
