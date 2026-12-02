"""Row 1980: the live feed item stage and name follow stage_numbering (tower-patch/bifrost_feed_stage_by_numbering.patch).
The patch is applied to a temp copy of the live feed file (fixtures/bifrost_feed.live-697a154a.py + bifrost_feed_kv_live_gates.patch + bifrost_feed_engine_numbering.patch); the pure functions of the patched copy are checked. No KV, no GitHub, no tower file is touched."""
import ast, os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", "..")); TP = os.path.join(ROOT, "tower-patch")
NC = "not checked"
NAMES = ["Backlog", "Ready for Build", "Build", "QA", "Ready to Merge/Rework", "Merged", "Released"]
OLD = {0: "Backlog", 1: "Ready for Build", 2: "Build", 3: "QA", 4: "QA", 5: "QA", 6: "Ready to Merge/Rework", 7: "Merged", 8: "Released"}


def patched():
    tmp = tempfile.mkdtemp(); f = os.path.join(tmp, "bifrost_feed.py"); shutil.copy(os.path.join(TP, "fixtures", "bifrost_feed.live-697a154a.py"), f)
    for p in ("bifrost_feed_kv_live_gates.patch", "bifrost_feed_engine_numbering.patch", "bifrost_feed_stage_by_numbering.patch"):
        if os.path.exists(os.path.join(TP, p)): subprocess.run(["patch", "-s", f, os.path.join(TP, p)], check=True)
    src = open(f).read(); shutil.rmtree(tmp)
    want = {"stage_numbering_of", "disp", "kv_basis", "log_disp", "log_moves_from", "moves_from"}
    code = "\n".join(ast.get_source_segment(src, n) for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in want)
    lines = [l for l in src.splitlines() if re.match(r"(KV_MAP|KV_PROV|NEW_NUM_CUT) = ", l)]
    b2 = re.search(r"(?s)B2_STAGES = \[.*?\]\n", src).group(0)
    import datetime
    ns = dict(NC=NC, json=__import__("json"), datetime=datetime, DUBAI=datetime.timezone(datetime.timedelta(hours=4)))
    exec(b2 + "\n".join(lines) + "\n" + code, ns)
    return src, ns


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(c): c.src, c.ns = patched()
    def disp(s, **row): return s.ns["disp"](row)


class Stage(Base):
    def test_numbering_2_rows_5_and_6_are_merged_and_released(s):
        for st, name in ((5, "Merged"), (6, "Released")):
            d = s.disp(stage=st, stage_numbering=2); s.assertEqual(d, (st, None))
            s.assertEqual(s.ns["B2_STAGES"][d[0]][1], name)
        s.assertIn("_s, _pv = disp(_r)", s.src); s.assertIn("stage=_s, ledger_stage=_k", s.src)      # the items loop names the row by disp

    def test_numbering_1_names_are_unchanged(s):
        for st in range(9):
            for row in (dict(stage=st), dict(stage=st, stage_numbering=1), dict(stage=st, stage_numbering=1, sub_state="rework")):
                d = s.disp(**row)
                s.assertEqual((d[0], d[1]), (s.ns["KV_MAP"][st], s.ns["KV_PROV"].get(st)), row)
            s.assertEqual(s.ns["B2_STAGES"][s.ns["KV_MAP"][st]][1], OLD[st])
        s.assertEqual(s.ns["KV_MAP"], {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6})

    def test_the_basis_line_names_the_engine_stage(s):
        k = s.ns["kv_basis"]
        s.assertEqual(k(5, 5, None, 2), "NATS KV ITEMS ledger stage 5 Merged (stage_numbering 2)")
        s.assertEqual(k(6, 6, None, 2), "NATS KV ITEMS ledger stage 6 Released (stage_numbering 2)")
        s.assertEqual(k(5, 3, "KV 3 4 5 shown as QA", 1), "NATS KV ITEMS stage 5, shown as 3 QA (PROVISIONAL mapping: KV 3 4 5 shown as QA)")      # numbering 1 as before
        s.assertIn("basis=kv_basis(_k, _s, _pv, stage_numbering_of(_r))", s.src)

    def test_an_unknown_numbering_is_not_checked(s):
        for bad in (3, 0, -1, "2", None, True, 2.0, [], 99):
            s.assertEqual(s.disp(stage=5, stage_numbering=bad), (None, None), bad)
        for st in (7, 8, -1, 9, None, "5", True): s.assertEqual(s.disp(stage=st, stage_numbering=2), (None, None), st)
        s.assertEqual(s.ns["disp"](None), (None, None))
        s.assertIn("_ncrows[_t] =", s.src); s.assertIn("stage not checked, row left out", s.src)

    def test_honesty_check_passes_on_the_branch(s):
        # the two things the honesty gate looks at, for this row's test file, by reading the source (no git: the engine job checkout is depth 1, there is no origin/main)
        src = open(__file__).read()
        body = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        s.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body))
        s.assertEqual(len(re.findall(r"(?m)^    def test_", src)), 6)      # the 6 tests of this file are all still there


class Counts(Base):
    def test_counts_follow_the_numbering(s):
        rows = [dict(stage=5, stage_numbering=2)] * 3 + [dict(stage=6, stage_numbering=2)]
        items = [dict(stage=s.ns["disp"](r)[0]) for r in rows]
        counts = {s.ns["B2_STAGES"][n][1]: sum(1 for i in items if i["stage"] == n) for n in range(7)}      # the counts expression of the feed
        s.assertEqual((counts["Merged"], counts["Released"], counts["QA"]), (3, 1, 0))
        s.assertIn('feed["counts"] = {B2_STAGES[n][1]: sum(1 for i in _items if i["stage"] == n) for n in range(7)}', s.src)


if __name__ == "__main__": unittest.main()
