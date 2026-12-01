"""bifrost_feed_engine_numbering.patch applied to a temp copy of tower-ref/bifrost_feed.py: the Merged/Released counts (nc_merged) and the open counts of a release line decide by the ENGINE stage and the row's stage_numbering (row 1878); old rows count exactly as before; a numbering 2 Merged or Released row is not counted as open."""
import ast, os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "bifrost_feed_engine_numbering.patch")
NC = "not checked"
GATES = ("ci_scan", "pointmap", "ci", "read", "merge", "argos", "donecheck", "tag")
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "bifrost_feed.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), c.f)
        subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        c.src = open(c.f).read(); tree = ast.parse(c.src)
        c.fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("stage_numbering_of", "eng_of", "is_released", "nc_merged")]
        c.old_fns = [n for n in ast.parse(open(os.path.join(REF, "bifrost_feed.py")).read()).body if isinstance(n, ast.FunctionDef) and n.name == "nc_merged"]
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp)
    def ns(s, ledrows=None, fns=None):
        ns = dict(NC=NC, LEDROWS={1: {}} if ledrows is None else ledrows, ENG_MERGE={}, ENG_REL={}); exec(compile(ast.Module(fns or s.fns, []), "k", "exec"), ns); return ns
    def item(s, n, stage, **kw):
        return dict(dict(row=n, stage=stage, pr=None, gates={g: NC for g in GATES}), **kw)
    def test_patch_applies_cleanly_dry_run_also_after_the_other_feed_patches(s):
        for pre in ([], ["bifrost_feed_kv.patch"], ["bifrost_feed_live_gates.patch"], ["bifrost_feed_kv.patch", "bifrost_feed_live_gates.patch"]):
            d = tempfile.mkdtemp(); s.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "bifrost_feed.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), f)
            for p in pre: subprocess.run(["patch", "-s", f, os.path.join(HERE, p)], check=True)
            s.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0, pre)
    def test_old_rows_table_every_stage_value_counts_as_before(s):
        n = s.ns()
        for st in range(-1, 12):
            for row in (dict(stage=st), dict(stage=st, stage_numbering=1), dict(stage=st, sub_state="qa"), dict(stage=st, sub_state="x")):
                m, rel = n["eng_of"](row)
                s.assertEqual(m, {7: 5, 8: 6}.get(st), row); s.assertEqual(rel, st >= 8, row)   # the old tests: stage == 7, stage == 8, stage < 8 is open
    def test_numbering_2_table(s):
        n = s.ns()
        for st in range(0, 9):
            m, rel = n["eng_of"](dict(stage=st, stage_numbering=2))
            s.assertEqual((m, rel), ({5: 5, 6: 6}.get(st), st == 6), st)
    def test_a_numbering_that_is_not_1_or_2_is_not_checked_and_counts_nowhere(s):
        n = s.ns()
        for bad in (3, 0, -1, "2", None, True, 2.0, [], 99):
            for st in (0, 5, 6, 7, 8): s.assertEqual(n["eng_of"](dict(stage=st, stage_numbering=bad)), (None, False), (bad, st))
        s.assertIsNone(n["stage_numbering_of"](None)); s.assertEqual(n["stage_numbering_of"]({}), 1)
    def test_nc_merged_counts_merged_and_released_by_engine_stage_in_both_numberings(s):
        n = s.ns(ledrows={1: {}, 2: {}, 3: {}, 4: {}, 5: {}, 6: {}})
        rows = [dict(row=1, stage=7), dict(row=2, stage=8), dict(row=3, stage=5, stage_numbering=2), dict(row=4, stage=6, stage_numbering=2), dict(row=5, stage=5), dict(row=6, stage=6)]   # 5 and 6 here: Reads passed and Merge ready (numbering 1)
        for r in rows: n["ENG_MERGE"][r["row"]], n["ENG_REL"][r["row"]] = n["eng_of"](r)
        out = n["nc_merged"]([s.item(r["row"], r["stage"]) for r in rows])
        s.assertIn("rows without a gate7 record matching the row's PR (no merge evidence used): stage 7 2 of 2, stage 8 2 of 2", out)
    def test_nc_merged_old_rows_give_the_same_lines_as_the_unpatched_function(s):
        rows = [dict(row=k, stage=st) for k, st in enumerate((0, 1, 2, 3, 4, 5, 6, 7, 7, 8, 8, 9), 1)]
        items = [s.item(r["row"], r["stage"], pr=(r["row"] if r["row"] % 2 else None)) for r in rows]
        items[7]["gates"]["ci"] = "due before close"; items[9]["gates"]["tag"] = "pass"
        led = {r["row"]: dict(gate7=dict(pr=r["row"])) for r in rows}
        n = s.ns(ledrows=led)
        for r in rows: n["ENG_MERGE"][r["row"]], n["ENG_REL"][r["row"]] = n["eng_of"](r)
        o = s.ns(ledrows=led, fns=s.old_fns)
        a = o["nc_merged"](items); b = n["nc_merged"](items)
        s.assertEqual(a, b); s.assertTrue(len(b) > 3)
    def test_a_numbering_2_merged_or_released_row_is_not_counted_as_open_and_old_rows_are_as_before(s):
        n = s.ns(); rows = {1: dict(stage=7), 2: dict(stage=8), 3: dict(stage=5, stage_numbering=2), 4: dict(stage=6, stage_numbering=2), 5: dict(stage=5), 6: dict(stage=6), 7: dict(stage=4, stage_numbering=2), 8: dict(stage=9)}
        for k, r in rows.items(): n["ENG_MERGE"][k], n["ENG_REL"][k] = n["eng_of"](r)
        open_ = {k: not n["is_released"](dict(row=k, stage=r["stage"])) for k, r in rows.items()}
        s.assertEqual(open_, {1: True, 2: False, 3: True, 4: False, 5: True, 6: True, 7: True, 8: False})   # numbering 2 Merged (3) is still open like old 7 (stage < 8 before); Released (4) is not
        s.assertTrue(n["is_released"](dict(row=99, stage=8))); s.assertFalse(n["is_released"](dict(row=99, stage=7)))   # a row the loop did not see: the raw rule as before
    def test_the_three_readers_use_the_engine_functions_and_no_raw_test_is_left(s):
        s.assertIn('ENG_MERGE.get(i["row"]) == e', s.src); s.assertIn('x["open"] += 0 if is_released(i) else 1', s.src); s.assertIn('sum(1 for i in _rows if not is_released(i))', s.src)
        s.assertEqual(len(re.findall(r'ENG_MERGE\[n\], ENG_REL\[n\] = eng_of\(d\)', s.src)), 1)
        for raw in ('i["stage"] == s) for s in (7, 8)', 'x["open"] += 1 if i["stage"] < 8', 'sum(1 for i in _rows if i["stage"] < 8)'): s.assertNotIn(raw, s.src)
    def test_rest_identical(s):
        old = open(os.path.join(REF, "bifrost_feed.py")).read().splitlines(); new = s.src.splitlines()
        s.assertEqual([l for l in old if l not in new], [
            '    by = {s: [i for i in items if i["stage"] == s] for s in (7, 8)}',
            '    L = line_of(i["release"]); x = lines.setdefault(L, {"id": L, "total": 0, "open": 0}); x["total"] += 1; x["open"] += 1 if i["stage"] < 8 else 0',
            '        REL_SHOW.append({"id": g, "total": len(_rows), "open": sum(1 for i in _rows if i["stage"] < 8), "published": [], "board": True})'])   # only the three reader lines changed
if __name__ == "__main__": unittest.main()
