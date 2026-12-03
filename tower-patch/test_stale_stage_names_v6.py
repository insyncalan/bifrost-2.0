"""Row 2076 (V6): the stage names and numbers of four tower patches are read by the row's stage_numbering (1 = old: 7 Merged, 8 Released; 2 = new: 5 Merged, 6 Released).
Each old patch stays and a NEW patch is layered after it (the old patch has its stage lines in context, which must keep matching the tower file):
  ledger_cmds_leads_numbering.patch        after ledger_cmds_leads.patch        on the tower ledger_cmds.py (base fixtures/ledger_cmds.live-5091fe8a.py)
  ledger_release_json_numbering.patch      after ledger_release_json.patch      on tower-ref/ledger.py
  ledger_kv_fields_numbering.patch         after ledger_kv_fields.patch         on tower-ref/ledger.py
  bifrost_feed_live_gates_numbering.patch  after bifrost_feed_live_gates.patch  on tower-ref/bifrost_feed.py
Nothing here connects to NATS, GitHub or the tower; every patch is applied to a temp copy (dry run first, then for real)."""
import ast, importlib, importlib.util, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); FIX = os.path.join(HERE, "fixtures")
CMDS_BASE = os.path.join(FIX, "ledger_cmds.live-5091fe8a.py")
OLD8 = '["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]'   # the old 8-name list as one literal
OLD = ["Ticket review", "Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]   # numbering 1, stage 0..8
NEW = ["Ticket review", "Not started", "Building", "QA", "Ready to Merge/Rework", "Merged", "Released"]   # numbering 2, stage 0..6 (names already in B2_STAGES of the feed)
def want(numbering, s):
    t = OLD if numbering == 1 else NEW
    return t[s] if isinstance(s, int) and 0 <= s < len(t) else None
def rowof(n):   # "absent" = the field is not there
    return {"stage": 1} if n == "absent" else {"stage": 1, "stage_numbering": n}
NUMBERINGS = ("absent", 1, 2)
BAD_NUMBERINGS = (0, 3, True, False, "2", None, 1.5, [2])
class Stale(unittest.TestCase):
    def setUp(s):
        s.tmp = tempfile.mkdtemp(); s.addCleanup(shutil.rmtree, s.tmp, True); s.mods = []
        s.addCleanup(lambda: [sys.modules.pop(m, None) for m in s.mods])
    def patched(s, name, base, patches):
        """copy base to tmp/name, apply each patch (dry run, then for real; no fuzz, no offset), return the file path"""
        f = os.path.join(s.tmp, name); shutil.copy(base, f)
        for p in patches:
            path = os.path.join(HERE, p); s.assertTrue(os.path.isfile(path), "missing patch file " + p)
            fl = ["-p1"] if name == "ledger_cmds.py" else []
            r = subprocess.run(["patch", "--dry-run", *fl, f, path], capture_output=True, text=True); s.assertEqual(r.returncode, 0, p + r.stdout + r.stderr)
            r = subprocess.run(["patch", *fl, f, path], capture_output=True, text=True); s.assertEqual(r.returncode, 0, p + r.stdout + r.stderr)
            s.assertNotIn("fuzz", r.stdout, p); s.assertNotIn("offset", r.stdout, p)
        return f
    def load(s, f, name):
        sys.path.insert(0, REF); sys.path.insert(0, os.path.dirname(f)); s.addCleanup(lambda: [sys.path.remove(x) for x in (REF, os.path.dirname(f))])
        for m in ("ledger", "ledger_guard"): sys.modules.pop(m, None); s.mods.append(m)
        sp = importlib.util.spec_from_file_location(name, f); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
    def test_old_patches_are_marked_superseded_in_line_1(s):
        for old, new in (("ledger_cmds_leads", "ledger_cmds_leads_numbering"), ("ledger_release_json", "ledger_release_json_numbering"), ("ledger_kv_fields", "ledger_kv_fields_numbering"), ("bifrost_feed_live_gates", "bifrost_feed_live_gates_numbering")):
            first = open(os.path.join(HERE, old + ".patch")).readline()
            s.assertTrue(first.startswith("SUPERSEDED"), old); s.assertIn(new + ".patch", first, old)
    def test_cmds_leads_stage_names_follow_numbering(s):
        s.assertEqual(__import__("hashlib").sha256(open(CMDS_BASE, "rb").read()).hexdigest(), "5091fe8a4f930559060628a9fb52257ad66ed604032ee3a230afb0f2f3219d03")
        f = s.patched("ledger_cmds.py", CMDS_BASE, ["ledger_cmds_leads_numbering.patch"]); src = open(f).read()
        s.assertEqual([l for l in src.splitlines() if OLD8 in l], [])   # 0 old-only stage lists left in the patched file
        m = s.load(f, "cmds_v6")
        for n in NUMBERINGS:
            for st in range(9): s.assertEqual(m.stage_name(rowof(n), st), want(1 if n == "absent" else n, st), (n, st))
        s.assertIsNone(m.stage_name(rowof(2), 7)); s.assertIsNone(m.stage_name(rowof(2), 8))   # stage 7 on a numbering-2 row is refused
        for n in BAD_NUMBERINGS: s.assertIsNone(m.stage_name(rowof(n), 5), n)
        for bad in (None, "x", [], 5): s.assertIsNone(m.stage_name(bad, 5))
        for st in (-1, 9, True, "5", None, 5.0): s.assertIsNone(m.stage_name(rowof(1), st), st)
        s.assertEqual(m.LEADS, {"cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "hawkeye"})   # the leads line is unchanged
    def test_release_json_names_follow_numbering(s):
        f = s.patched("ledger.py", os.path.join(REF, "ledger.py"), ["ledger_release_json.patch", "ledger_release_json_numbering.patch"]); m = s.load(f, "ledger")
        n = 0
        for num in (1, 2):
            for st in range(9):
                n += 1; s.assertEqual(m.nm_for(rowof(num), st), want(num, st), (num, st))   # 2 numberings x 9 stages = 18 names checked
        s.assertEqual(n, 18); s.assertEqual(m.nm_for(rowof("absent"), 7), "Merged"); s.assertEqual(m.nm_for(rowof("absent"), 8), "Released")
        s.assertEqual((m.nm_for(rowof(2), 5), m.nm_for(rowof(2), 6)), ("Merged", "Released")); s.assertIsNone(m.nm_for(rowof(2), 7)); s.assertIsNone(m.nm_for(rowof(2), 8))
        for b in BAD_NUMBERINGS: s.assertIsNone(m.nm_for(rowof(b), 5), b)
        s.assertEqual([m.nm(i) for i in range(9)], OLD)   # the old nm() and NAMES (1-based) read as before
        s.assertEqual(m.NAMES, OLD[1:]); s.assertEqual(m.STAGE0, "Ticket review")
        s.assertEqual([l for l in open(f).read().splitlines() if OLD8 in l], [])
    def test_kv_fields_stage_names_follow_numbering(s):
        f = s.patched("ledger.py", os.path.join(REF, "ledger.py"), ["ledger_kv_fields.patch", "ledger_kv_fields_numbering.patch"]); m = s.load(f, "ledger")
        s.assertEqual(m.STAGE_NAMES_KV_BY[1], dict(enumerate(OLD))); s.assertEqual(m.STAGE_NAMES_KV_BY[2], dict(enumerate(NEW)))
        s.assertEqual((len(m.STAGE_NAMES_KV_BY[1]), len(m.STAGE_NAMES_KV_BY[2])), (9, 7))   # 2 maps, 9 + 7 keys
        s.assertEqual(sorted(m.STAGE_NAMES_KV_BY), [1, 2]); s.assertEqual(m.STAGE_NAMES_KV, m.STAGE_NAMES_KV_BY[1])   # the old name stays the old numbering
        for num in NUMBERINGS:
            for st in range(9): s.assertEqual(m.kv_stage_name(rowof(num), st), want(1 if num == "absent" else num, st), (num, st))
        s.assertIsNone(m.kv_stage_name(rowof(2), 7)); s.assertIsNone(m.kv_stage_name(rowof(2), 8))   # refused: reads as old, NOT CHECKED
        for b in BAD_NUMBERINGS: s.assertIsNone(m.kv_stage_name(rowof(b), 5), b)
        s.assertEqual((m.engine_view(dict(stage=7)), m.engine_view(dict(stage=8)), m.engine_view(dict(stage=3))), ((5, False), (6, False), (3, True)))   # engine_view of the old patch still works
    def feed(s):
        f = s.patched("bifrost_feed.py", os.path.join(REF, "bifrost_feed.py"), ["bifrost_feed_live_gates.patch", "bifrost_feed_live_gates_numbering.patch"])
        src = open(f).read(); tree = ast.parse(src); ns = dict(NC="not checked")
        for n in tree.body:
            if isinstance(n, ast.FunctionDef) and n.name in ("merged_released_of", "is_merged_row", "merged_gates"): exec(compile(ast.Module([n], []), "k", "exec"), ns)
        return src, ns
    def test_feed_live_gates_merged_stage_follows_numbering(s):
        src, ns = s.feed(); mg, isr = ns["merged_gates"], ns["is_merged_row"]
        rec = lambda **k: dict(dict(gate7=dict(pr=12, head_sha="a" * 40, tests="success"), gh_state=dict(pr=12, head_sha="a" * 40)), **k)
        tag = lambda r, st: (mg(r, 12, st).get("tag"), mg(r, 12, st).get("donecheck"))
        DUE = ("due before release", "due before close")
        for r in (rec(), rec(stage_numbering=1)):   # old row: Merged 7, Released 8
            s.assertEqual(tag(r, 7), DUE)
            for st in (0, 1, 2, 3, 4, 5, 6, 8): s.assertEqual(tag(r, st), (None, None), st)
        r2 = rec(stage_numbering=2)   # new row: Merged 5, Released 6; never at 7 or 8
        s.assertEqual(tag(r2, 5), DUE)
        for st in (0, 1, 2, 3, 4, 6, 7, 8): s.assertEqual(tag(r2, st), (None, None), st)
        for b in BAD_NUMBERINGS:
            for st in (5, 7): s.assertEqual(tag(rec(stage_numbering=b), st), (None, None), (b, st))
        for st in range(9):
            s.assertEqual([isr(r, st) for r in (None, {}, dict(stage_numbering=1))], [st in (7, 8)] * 3, st)
            s.assertEqual(isr(dict(stage_numbering=2), st), st in (5, 6), st)
            s.assertFalse(isr(dict(stage_numbering=3), st)); s.assertFalse(isr("x", st))
        s.assertEqual(ns["merged_released_of"](None), (7, 8)); s.assertEqual(ns["merged_released_of"](dict(stage_numbering=2)), (5, 6)); s.assertIsNone(ns["merged_released_of"](dict(stage_numbering=True)))
        calls = [l.strip() for l in src.splitlines() if "gates.update(merged_gates(" in l]; s.assertEqual(len(calls), 1); s.assertTrue(calls[0].startswith("if is_merged_row("), calls[0])   # the call site is guarded by numbering
        body = ast.get_source_segment(src, [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "merged_gates"][0])
        s.assertNotIn("stage == 7", body); s.assertNotIn("(7, 8)", body)   # 0 stage-number literals 7 or 8 left unguarded
if __name__ == "__main__": unittest.main()
