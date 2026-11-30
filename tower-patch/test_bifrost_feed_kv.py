import ast, asyncio, datetime, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
sys.path.insert(0, REF); from fake_kv import FakeKV
class _Created:
    def __init__(s, t): s.t = t
    def timestamp(s): return s.t
def run(c): return asyncio.run(c)
def row(stage, title="t", **k): return json.dumps(dict(stage=stage, release="2.0", title=title, owner="o", pr=None, hold=None, src="x", by="b", ts=1000 + stage, **k)).encode()
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "bifrost_feed.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), c.f)
        subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "bifrost_feed_kv.patch")], check=True)
        c.src = open(c.f).read(); tree = ast.parse(c.src); keep = []
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (n.name.startswith("_kv") or n.name in ("kv_rows", "kv_moves", "source_label")): keep.append(n)
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("KV_MAP", "KV_PROV", "B2_STAGES"): keep.append(n)
            if isinstance(n, ast.Try) and "Bifrost 2.0 ledger read failed" in ast.get_source_segment(c.src, n): c.tr = n
        c.keep = ast.Module(keep, [])
        c.sections = "\n".join(ast.get_source_segment(c.src, n) for n in keep + [c.tr])
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp)
    def ns(s):
        ns = dict(asyncio=asyncio, json=json, os=os, datetime=datetime, H="/nonexistent", NC="not checked", DUBAI=datetime.timezone(datetime.timedelta(hours=4)))
        exec(compile(s.keep, "k", "exec"), ns); return ns
    def kv(s):
        b = FakeKV()
        for k, st in enumerate([0, 1, 2, 3, 6, 7, 8]): run(b.put(str(100 + k), row(st, "title %d" % st)))
        run(b.put("_keeper_prs", b'{"open":[]}')); return b
    def test_rows_and_mapping(s):
        n = s.ns(); r = n["kv_rows"](s.kv())
        s.assertEqual(sorted(r), ["100", "101", "102", "103", "104", "105", "106"]); s.assertNotIn("_keeper_prs", r)
        s.assertEqual([n["KV_MAP"][r[k]["stage"]] for k in sorted(r)], [0, 1, 2, 3, 4, 5, 6])
        s.assertEqual([x[1] for x in n["B2_STAGES"]], ["Backlog", "Ready for Build", "Build", "QA", "Ready to Merge/Rework", "Merged", "Released"])
        s.assertEqual([n["KV_MAP"][k] for k in (3, 4, 5)], [3, 3, 3]); s.assertEqual(r["103"]["title"], "title 3")
    def test_provisional_note(s):
        n = s.ns(); s.assertEqual(sorted(n["KV_PROV"]), [3, 4, 5, 6])
        s.assertIn("PROVISIONAL", s.src); s.assertIn("PROVISIONAL mapping", s.src)
        s.assertNotIn(0, n["KV_PROV"]); s.assertNotIn(7, n["KV_PROV"])
    def test_moves_time(s):
        n = s.ns(); b = FakeKV(); run(b.put("7", row(2, "x"))); run(b.put("7", row(3, "x"))); run(b.put("7", row(4, "x"))); run(b.put("7", row(6, "x")))
        e = run(b.history("7")); e[-1].created = _Created(1700000000)
        b.history = lambda k: _co(e)
        m = n["kv_moves"]({"7": {"title": "x"}}, b)
        s.assertEqual([(x["from"], x["to"]) for x in m], [(2, 3), (3, 4)])   # KV 3 to 4 is the same display stage: no move
        s.assertEqual(m[0]["dt"], "not checked"); s.assertEqual(m[0]["t"], 0); s.assertNotEqual(m[1]["dt"], "not checked")
        s.assertIn("last 10 revisions per key", s.src)
    def test_history_cap(s):
        b = FakeKV()
        for i in range(15): run(b.put("1", row(i % 2)))
        s.assertEqual(len(s.ns()["kv_moves"]({"1": {}}, b)), 9)
    def test_kv_error_keeps_old_feed(s):
        class Bad:
            async def keys(self): raise RuntimeError("down")
        n = s.ns()
        with s.assertRaises(RuntimeError): n["kv_rows"](Bad())
        def boom(*a): raise RuntimeError("down")
        g = dict(feed=dict(items=[], not_checked=["old"]), kv_rows=boom, H="/x"); exec(compile(ast.Module([s.tr], []), "t", "exec"), g)
        s.assertEqual(g["feed"]["items"], []); s.assertIn("Bifrost 2.0 ledger read failed", g["feed"]["not_checked"][-1]); s.assertEqual(g["feed"]["not_checked"][0], "old")
    def test_empty_bucket_ok(s): s.assertEqual(s.ns()["kv_rows"](FakeKV()), {})
    def test_no_sqlite_and_label(s):
        s.assertNotIn("sqlite3", s.sections); s.assertNotIn("ledger.sqlite", s.sections); s.assertNotIn("import sqlite3", s.src)
        s.assertEqual(s.ns()["source_label"](), "NATS KV ITEMS (read-only)"); s.assertIn("source_label():", s.src)
    def test_rest_identical(s):
        old = open(os.path.join(REF, "bifrost_feed.py")).read().splitlines(); new = s.src.splitlines()
        old[10] = old[10].replace('import json', 'import asyncio, json'); s.assertEqual(old[:312], new[:312])   # before the 2.0 section only the import line differs
    def test_no_writes(s):
        import re
        s.assertIsNone(re.search(r"\b(b|nc|js)\.(put|create|update|delete|purge|publish)\(", s.sections))
async def _co(e): return e
if __name__ == "__main__": unittest.main()
