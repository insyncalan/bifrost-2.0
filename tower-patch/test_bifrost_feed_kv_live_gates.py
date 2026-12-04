"""Row 1907: the 2.0 board view (KV items) shows the stored live gates of an open PR (tower-patch/bifrost_feed_kv_live_gates.patch). Run by hand: no CI run discovers tower-patch tests.
Base = fixtures/bifrost_feed.live-697a154a.py, the live tower feed file (sha256 697a154a...: it already holds the live_gates and stage_events patches; rebased 01-12 22:5x on the diff in clark-plan #1907, comment 7321298016). Nothing here starts the tower, the KV or GitHub."""
import ast, datetime, hashlib, itertools, json, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
NOW = 1_800_000_000.0
NC = "not checked"
SIX = ("ci_scan", "pointmap", "ci", "read", "merge", "argos")
H = "a" * 40
def stamp(t): return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def rec(**k): return dict(dict(pr=12, head_sha=H, at=NOW - 60, gates=dict(ci_scan="pass", pointmap="pass", ci="pass", read="wait", merge="wait", argos=NC)), **k)
def row(stage=3, **k): return dict(dict(stage=stage, pr=12, title="t", live_gates=rec()), **k)
def facts(head=H, pr=12, state="open", read_at=NOW - 120): return {"101": dict(pr=pr, head_sha=head, pr_state=state, read_at=stamp(read_at) if isinstance(read_at, (int, float)) and not isinstance(read_at, bool) and read_at > 1000 else read_at)}
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "bifrost_feed.py")
        shutil.copy(os.path.join(HERE, "fixtures", "bifrost_feed.live-697a154a.py"), c.f)
        c.base = open(c.f).read(); open(os.path.join(c.tmp, "base.py"), "w").write(c.base); c.base_sha = hashlib.sha256(c.base.encode()).hexdigest()
        r = subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "bifrost_feed_kv_live_gates.patch")]); c.rc = r.returncode
        c.src = open(c.f).read(); tree = ast.parse(c.src)
        want = {"open_gates_of", "iso", "kv_open_stage", "kv_facts_head8", "kv_live_gates"}
        c.code = "\n".join(ast.get_source_segment(c.src, n) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want)
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp)
    def setUp(s):
        s.d = tempfile.mkdtemp(); s.addCleanup(shutil.rmtree, s.d, True)
        s.ns = dict(NC=NC, NOW=NOW, re=re, os=os, json=json, datetime=datetime, KV_MAP={0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}, KVG_DIR=s.d)
        exec(compile(s.code, "feed", "exec"), s.ns)
    def put(s, name, obj):
        with open(os.path.join(s.d, name), "w") as f: f.write(obj if isinstance(obj, str) else json.dumps(obj))
    def case_file(s, **k): s.put("101-aaaaaaaa.json", facts(**k))
    def live(s, r): return s.ns["kv_live_gates"](r, "101")
    def not_checked(s, g): s.assertEqual(g, {} if not g else dict.fromkeys(SIX, NC))
    # AP1
    def test_stored_gates_show_on_the_kv_item(s):
        s.case_file(); g, note = s.live(row())
        s.assertEqual(g, dict(ci_scan="pass", pointmap="pass", ci="pass", read="wait", merge="wait", argos=NC))
        s.assertEqual(note, "live gates from the ledger row (open PR #12, head aaaaaaaa, 60 s old)")
        snip = re.search(r"( *_lg, _lgn = kv_live_gates.*\n.*_it\[\"basis\"\] \+= \"; \" \+ _lgn\n)", s.src).group(1)
        it = dict(gates=dict(lint="ok", ci_scan=NC, pointmap=NC, ci=NC, read=NC, merge=NC, argos=NC, donecheck=NC, tag=NC), basis="NATS KV ITEMS stage 3")
        ns = dict(s.ns, _r=row(), _t="101", _it=it); exec(re.sub(r"(?m)^ {8}", "", snip), ns)
        s.assertEqual((it["gates"]["lint"], it["gates"]["ci"], it["gates"]["donecheck"], it["gates"]["tag"]), ("ok", "pass", NC, NC))
        s.assertTrue(it["basis"].endswith("; live gates from the ledger row (open PR #12, head aaaaaaaa, 60 s old)"))
    # AP2
    def test_pr_head_and_age_rules_hold_in_the_kv_view(s):
        s.case_file()
        for r in (row(live_gates=rec(pr=13)), row(live_gates=rec(head_sha="b" * 40)), row(live_gates=rec(at=NOW - 1800)), row(live_gates=rec(at=NOW + 10))):
            g, note = s.live(r); s.assertEqual(g, {}, r); s.assertEqual(note, "live gates not checked: stale or other head")
        r = row(); del r["live_gates"]
        s.assertEqual(s.live(r), ({}, "live gates not checked: no live_gates on the ledger row"))
        s.assertNotEqual(s.live(row(live_gates=rec(at=NOW - 1799)))[0], {})
    # AP3
    def test_the_head_comes_from_the_newest_facts_file_only(s):
        bad = {"nofolder": None, "old": dict(read_at=NOW - 1800), "merged": dict(state="merged"), "pr13": dict(pr=13), "abc": dict(head="abc")}
        shutil.rmtree(s.d); s.assertEqual(s.live(row()), ({}, "live gates not checked: stale or other head"))
        os.makedirs(s.d); s.assertEqual(s.live(row())[0], {})
        for k, kw in bad.items():
            if kw is None: continue
            s.case_file(**kw); g, note = s.live(row()); s.assertEqual((g, note), ({}, "live gates not checked: stale or other head"), k)
        s.case_file(); s.assertNotEqual(s.live(row())[0], {})
        s.put("101-bbbbbbbb.json", {"101": facts(head="b" * 40, read_at=NOW - 30)["101"]})      # a newer file of another head
        s.assertEqual(s.live(row()), ({}, "live gates not checked: stale or other head"))
        s.assertEqual(s.ns["kv_facts_head8"].__code__.co_varnames[:3], ("ticket", "pr", "d"))      # it is handed no ledger record
    # AP4
    def test_open_rows_are_the_engines_open_rows(s):
        from bifrost import live_gates
        n = 0
        for st, num, sub in itertools.product(range(9), (None, 1, 2, 3), (None, "qa", "ready_to_merge", "rework", "x")):
            r = dict(row(st)); 
            if num is not None: r["stage_numbering"] = num
            if sub is not None: r["sub_state"] = sub
            s.case_file(); g, note = s.live(r); n += 1
            eng = live_gates.open_stage(r)
            s.assertEqual(s.ns["kv_open_stage"](r), eng, r)
            s.assertEqual(bool(g), eng is not None, r)
            if eng is None: s.assertIsNone(note, r)
        s.assertEqual(n, 180)
        for bad in (None, "x", [], dict(stage=True), dict(stage="3"), dict(stage=3, stage_numbering=True)): s.assertEqual(s.ns["kv_open_stage"](bad), live_gates.open_stage(bad) if isinstance(bad, dict) else None, bad)
    # AP5
    def test_bad_input_keeps_the_kv_view(s):
        s.case_file()
        for r in (row(live_gates="x"), row(live_gates=rec(gates=[])), row(live_gates=[]), row(live_gates=rec(at="x"))):
            g, note = s.live(r); s.assertTrue(set(g) <= set(SIX) and all(v == NC for v in g.values()) and bool(note), r)
        for body in ("not json", "[1]", json.dumps({"101": dict(pr=12, head_sha=H, pr_state="open", read_at=5)})):
            s.put("101-aaaaaaaa.json", body); g, note = s.live(row()); s.assertEqual((g, note), ({}, "live gates not checked: stale or other head"), body)
        os.remove(os.path.join(s.d, "101-aaaaaaaa.json")); os.makedirs(os.path.join(s.d, "101-aaaaaaaa.json"))
        s.assertEqual(s.live(row()), ({}, "live gates not checked: stale or other head"))
        s.assertEqual(s.ns["kv_live_gates"](row(), "101", d=None)[1][:10], "live gates")
        s.assertEqual(s.ns["kv_live_gates"]("x", "101"), ({}, None))
    # AP6
    def test_the_board_note_names_the_gates_shown(s):
        line = [l for l in s.src.splitlines() if 'feed["baseline"] = False; feed["not_checked"] = [' in l][0]
        items = ast.literal_eval("[" + line.split('feed["not_checked"] = [', 1)[1].split("]", 1)[0] + "]")
        s.assertEqual(items[0], "ci_scan, point-map, CI, READ, merge and Argos gates show only for an open PR with live gates under 30 minutes old; done-check and tag gates, and these gates on merged and released rows, are shown as not checked")
        s.assertEqual(len(items), 3); s.assertNotIn("gates (not in the ledger yet", s.src)
    # AP7
    def test_applies_to_the_live_bytes_and_adds_no_write(s):
        s.assertTrue(s.base_sha.startswith("697a154a"), s.base_sha); s.assertEqual(s.rc, 0)
        diff = subprocess.run(["diff", os.path.join(s.tmp, "x"), "/dev/null"], capture_output=True) if False else None
        old, new = s.base.splitlines(), s.src.splitlines()
        s.assertEqual(len([l for l in old if l not in new]), 1)
        added = [l for l in new if l not in old]
        s.assertEqual([m for l in added for m in re.findall(r"\.(put|create|update|delete|publish)\(", l)], [])
        r = subprocess.run(["patch", "--dry-run", "-s", s.f, os.path.join(HERE, "bifrost_feed_engine_numbering.patch")], capture_output=True); s.assertEqual(r.returncode, 0, r.stdout)   # not in the live file yet
        r = subprocess.run(["patch", "-R", "--dry-run", "-s", "-o", os.devnull, os.path.join(s.tmp, "base.py"), os.path.join(HERE, "bifrost_feed_live_gates.patch")], capture_output=True); s.assertEqual(r.returncode, 0, r.stdout)      # already in the live bytes: reverse-applying it to the BASE works
        r = subprocess.run(["patch", "-R", "--dry-run", "-o", os.devnull, os.path.join(s.tmp, "base.py"), os.path.join(HERE, "bifrost_feed_stage_events.patch")], capture_output=True, text=True)      # the live bytes hold its hunks 1, 2 and 4 and the first two lines of the last one, not its row 1879 AP10 line `stage_events.cut_mark`: exactly that last hunk fails
        s.assertEqual((r.returncode, "2 out of 5 hunks FAILED" in r.stdout, "Hunk #3 FAILED" in r.stdout and "Hunk #5 FAILED" in r.stdout), (1, True, True), r.stdout)
        s.assertIn("cut_mark", open(os.path.join(HERE, "bifrost_feed_stage_events.patch")).read().split("\n@@ ")[-1]); s.assertNotIn("cut_mark", s.base)
if __name__ == "__main__": unittest.main()
