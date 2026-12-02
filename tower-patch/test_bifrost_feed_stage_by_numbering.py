"""Row 1980 (tower-patch/bifrost_feed_stage_by_numbering.patch): extra tests on the pure functions of the patched live feed file. Run by hand: no CI run discovers tower-patch tests.
Base = fixtures/bifrost_feed.live-697a154a.py + bifrost_feed_kv_live_gates.patch + bifrost_feed_engine_numbering.patch (the order of the tower). Nothing here starts the tower, the KV or GitHub."""
import datetime, itertools, json, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
import importlib.util
_sp = importlib.util.spec_from_file_location("engine_stage_by_numbering", os.path.join(HERE, "..", "engine", "tests", "test_bifrost_feed_stage_by_numbering.py")); E = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(E)      # the harness (patched() and Base) of the engine test
CUT = 1796230086
OLDMAP = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}
def ev(row, frm, to, t): return dict(t=t, hm="x", dt="x", row=row, title="t", release="2.0", **{"from": frm, "to": to}, basis="log", pr=None)
class T(E.Base):
    def test_the_patch_applies_to_the_live_bytes_after_the_two_patches_and_states_its_constant(s):
        tmp = tempfile.mkdtemp(); s.addCleanup(shutil.rmtree, tmp, True); f = os.path.join(tmp, "bifrost_feed.py"); shutil.copy(os.path.join(HERE, "fixtures", "bifrost_feed.live-697a154a.py"), f)
        for p in ("bifrost_feed_kv_live_gates.patch", "bifrost_feed_engine_numbering.patch"): subprocess.run(["patch", "-s", f, os.path.join(HERE, p)], check=True)
        r = subprocess.run(["patch", "--dry-run", f, os.path.join(HERE, "bifrost_feed_stage_by_numbering.patch")], capture_output=True, text=True); s.assertEqual(r.returncode, 0, r.stdout)
        head = open(os.path.join(HERE, "bifrost_feed_stage_by_numbering.patch")).read().split("--- a/")[0]
        s.assertIn("1796230086", head); s.assertIn("20:48:06 Dubai", head); s.assertIn("Jarvis", head)
        s.assertEqual(s.ns["NEW_NUM_CUT"], CUT); s.assertEqual(s.ns["KV_MAP"], OLDMAP)
        added = [l for l in open(os.path.join(HERE, "bifrost_feed_stage_by_numbering.patch")).read().splitlines() if l.startswith("+") and not l.startswith("+++")]
        s.assertEqual([m for l in added for m in re.findall(r"\.(put|create|update|delete|publish)\(", l)], [])      # adds no write
    def test_disp_table_over_stage_substate_numbering(s):
        n = 0
        for st, sub, num in itertools.product(range(9), (None, "qa", "ready_to_merge", "rework"), ("absent", 1, 2, 3)):
            row = dict(stage=st); 
            if sub: row["sub_state"] = sub
            if num != "absent": row["stage_numbering"] = num
            d = s.ns["disp"](row); n += 1
            if num in ("absent", 1): want = (OLDMAP[st], s.ns["KV_PROV"].get(st))
            elif num == 2: want = (st, None) if st <= 6 else (None, None)
            else: want = (None, None)
            s.assertEqual(d, want, row)
        s.assertEqual(n, 144)
    def test_numbering_1_rows_are_byte_identical_over_stages_0_to_8(s):
        for st in range(9):
            for row in (dict(stage=st), dict(stage=st, stage_numbering=1)):
                s.assertEqual(s.ns["disp"](row), (OLDMAP[st], s.ns["KV_PROV"].get(st)))
                s.assertEqual(s.ns["kv_basis"](st, OLDMAP[st], s.ns["KV_PROV"].get(st), 1), "NATS KV ITEMS stage %d, shown as %d %s%s" % (st, OLDMAP[st], s.ns["B2_STAGES"][OLDMAP[st]][1], (" (PROVISIONAL mapping: " + s.ns["KV_PROV"][st] + ")") if st in s.ns["KV_PROV"] else ""))
    def hist(s, *rows): return {"1": [(json.dumps(r).encode(), i + 1, 1796000000 + i) for i, r in enumerate(rows)]}
    def test_history_old_7_then_new_5_is_no_move(s):
        mv = s.ns["moves_from"]({"1": dict(title="t")}, s.hist(dict(stage=7), dict(stage=5, stage_numbering=2))); s.assertEqual(mv, [])
    def test_history_new_3_then_new_4_ready_to_merge_is_one_move_3_to_4(s):
        mv = s.ns["moves_from"]({"1": dict(title="t")}, s.hist(dict(stage=3, stage_numbering=2), dict(stage=4, stage_numbering=2, sub_state="ready_to_merge")))
        s.assertEqual([(m["from"], m["to"]) for m in mv], [(3, 4)])
        mv = s.ns["moves_from"]({"1": dict(title="t")}, s.hist(dict(stage=3, stage_numbering=2), dict(stage=4, stage_numbering=2, sub_state="rework"))); s.assertEqual([(m["from"], m["to"]) for m in mv], [(3, 4)])      # rework at stage 4 stays Ready to Merge/Rework, never QA (Stark READ 21:18)
    def test_log_moves_use_new_numbers_only_after_the_cutoff_for_a_numbering_2_row(s):
        f = s.ns["log_moves_from"]; r2 = {"1": dict(stage=5, stage_numbering=2)}
        s.assertEqual(f([ev(1, 7, 5, CUT)], r2), [])      # old 7 to new 5: display 5 to 5
        m = f([ev(1, 7, 5, CUT - 1)], r2); s.assertEqual([(x["from"], x["to"]) for x in m], [(5, 3)])      # before the cutoff the log holds OLD numbers: KV_MAP 7 to 5 is Merged to QA
    def test_log_move_before_cutoff_reads_by_kv_map(s):
        f = s.ns["log_moves_from"]; r2 = {"1": dict(stage=5, stage_numbering=2)}
        m = f([ev(1, 6, 7, CUT - 1)], r2); s.assertEqual([(x["from"], x["to"]) for x in m], [(4, 5)])
        m = f([ev(1, 6, 7, 1796229000), ev(1, 7, 5, CUT)], r2); s.assertEqual([(x["from"], x["to"]) for x in m], [(4, 5)])      # the old move shows, the renumbering shows nothing
        m = f([ev(1, 4, 5, CUT + 5)], r2); s.assertEqual([(x["from"], x["to"]) for x in m], [(4, 5)])      # new numbers: 4 to 5
    def test_a_numbering_1_row_uses_the_kv_map_even_after_the_cutoff(s):
        f = s.ns["log_moves_from"]
        for rows in ({"1": dict(stage=7)}, {"1": dict(stage=7, stage_numbering=1)}, {}):
            m = f([ev(1, 6, 7, CUT + 100)], rows); s.assertEqual([(x["from"], x["to"]) for x in m], [(4, 5)], rows)
        s.assertEqual(f([ev(1, 3, 4, CUT + 100)], {"1": dict(stage=3)}), [])      # KV 3 to 4 is inside QA
    def test_a_row_with_an_unknown_numbering_has_no_moves_and_an_unknown_stage_is_left_out(s):
        f = s.ns["log_moves_from"]
        s.assertEqual(f([ev(1, 6, 7, CUT + 1)], {"1": dict(stage=7, stage_numbering=3)}), [])
        s.assertEqual(f([ev(1, 6, 9, CUT + 1)], {"1": dict(stage=5, stage_numbering=2)}), [])
        s.assertEqual([(x["from"], x["to"]) for x in f([ev(1, None, 5, CUT + 1)], {"1": dict(stage=5, stage_numbering=2)})], [(None, 5)])
if __name__ == "__main__": unittest.main()
