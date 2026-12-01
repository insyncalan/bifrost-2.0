import ast, os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
NOW = 1_800_000_000.0
LG = lambda **k: dict(dict(pr=12, head_sha="a" * 40, at=NOW - 60, gates=dict(ci_scan="pass", pointmap="pass", ci="pass", read="wait", merge="wait", argos="not checked")), **k)
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "bifrost_feed.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), c.f)
        subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "bifrost_feed_live_gates.patch")], check=True)
        c.src = open(c.f).read(); tree = ast.parse(c.src)
        c.fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "open_gates_of"][0]
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp)
    def call(s, rec, pr=12, stage=4, head8="aaaaaaaa", now=NOW):
        ns = dict(NC="not checked", NOW=now); exec(compile(ast.Module([s.fn], []), "k", "exec"), ns)
        return ns["open_gates_of"](rec, pr, stage, head8)
    def test_used_when_pr_head_and_age_match(s):
        g, note = s.call(dict(live_gates=LG()))
        s.assertEqual(g, dict(ci_scan="pass", pointmap="pass", ci="pass", read="wait", merge="wait", argos="not checked")); s.assertIn("live gates from the ledger row", note)
    def test_other_pr_other_head_or_old_keeps_display_values(s):
        for rec, kw in ((dict(live_gates=LG(pr=13)), {}), (dict(live_gates=LG()), dict(head8="bbbbbbbb")), (dict(live_gates=LG()), dict(head8=None)), (dict(live_gates=LG(at=NOW - 1800)), {}), (dict(live_gates=LG(at=NOW - 5000)), {}), (dict(live_gates=LG(at=NOW + 10)), {}), (dict(live_gates=LG(at="x")), {}), (dict(live_gates=LG(at=None)), {}), (dict(live_gates=LG()), dict(pr=None))):
            g, note = s.call(rec, **kw); s.assertEqual(g, {}, (rec, kw)); s.assertEqual(note, "live gates not checked: stale or other head")
    def test_just_under_the_limit_is_used(s):
        s.assertNotEqual(s.call(dict(live_gates=LG(at=NOW - 1799)))[0], {})
    def test_no_record_or_bad_record_keeps_display_values(s):
        for rec in (None, {}, dict(live_gates=None), dict(live_gates="x"), dict(live_gates=[])):
            s.assertEqual(s.call(rec)[0], {}, rec)
    def test_values_outside_the_four_words_read_as_not_checked_and_missing_gates_too(s):
        g, _ = s.call(dict(live_gates=LG(gates=dict(ci="green", read="pass"))))
        s.assertEqual(g, dict(ci_scan="not checked", pointmap="not checked", ci="not checked", read="pass", merge="not checked", argos="not checked"))
    def test_called_for_stages_2_to_6_only_next_to_the_stage_7_8_call(s):
        i = s.src.index("if stage in (7, 8): gates.update(merged_gates"); j = s.src.index("if 2 <= stage <= 6:")
        s.assertGreater(j, i); s.assertEqual(len(re.findall(r"open_gates_of\(", s.src)), 2)   # the def and the one call
        s.assertLess(s.src.index("def merged_gates"), s.src.index("def open_gates_of")); s.assertLess(s.src.index("def open_gates_of"), s.src.index("def nc_merged"))
    def test_the_call_uses_the_open_prs_own_head_for_stage_2_rows_too(s):
        s.assertIn('head8 or ((ops[0].get("headRefOid") or "")[:8] if ops else None)', s.src)
    def test_rest_identical(s):
        old = open(os.path.join(REF, "bifrost_feed.py")).read().splitlines(); new = s.src.splitlines()
        s.assertEqual(len(new) - len(old), 14); s.assertEqual([l for l in old if l not in new], [])   # only added lines
    def test_applies_after_the_kv_patch_too(s):
        f = os.path.join(s.tmp, "kv.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), f)
        subprocess.run(["patch", "-s", f, os.path.join(HERE, "bifrost_feed_kv.patch")], check=True)
        subprocess.run(["patch", "-s", "--dry-run", f, os.path.join(HERE, "bifrost_feed_live_gates.patch")], check=True)
if __name__ == "__main__": unittest.main()
