"""Row 1907: the delta patch tower-patch/bifrost_feed_kv_live_gates_tie.patch on the live tower feed file fc8dd720 (fixtures/bifrost_feed.live-fc8dd720.py). Run by hand: no CI run discovers tower-patch tests.
The live file already holds an older form of the 1907 patch (kv_disp(row) as the stage, no tie rule of rows 2073 and 2074). The delta adds the tie rule only: 1 hunk, 2 lines added, 1 removed. It starts no tower, KV or GitHub call.
Reuses the cases of test_bifrost_feed_kv_live_gates.py (imported, not edited) on the patched fc8dd720 bytes, and adds the tie cases and the checks of the delta itself."""
import ast, hashlib, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_bifrost_feed_kv_live_gates as base
FIXTURE = os.path.join(HERE, "fixtures", "bifrost_feed.live-fc8dd720.py")
DELTA = os.path.join(HERE, "bifrost_feed_kv_live_gates_tie.patch")
NOTE_NONE = "live gates not checked: stale or other head"
HA, HB = "a" * 40, "b" * 40
WANT = {"open_gates_of", "iso", "kv_disp", "kv_open_stage", "kv_facts_head8", "kv_live_gates"}


def build(path):
    src = open(path).read()
    tree = ast.parse(src)
    code = "\n".join(ast.get_source_segment(src, n) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in WANT)
    return src, code


class Delta(base.T):
    """The 1907 cases of base.T and the tie cases, on fc8dd720 + the delta."""

    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        c.f = os.path.join(c.tmp, "bifrost_feed.py")
        shutil.copy(FIXTURE, c.f)
        c.base = open(c.f).read()
        c.base_sha = hashlib.sha256(c.base.encode()).hexdigest()
        c.rc = subprocess.run(["patch", "-s", c.f, DELTA]).returncode
        c.src, c.code = build(c.f)
        c.base_src, c.base_code = build(FIXTURE)

    def setUp(s):
        s.d = tempfile.mkdtemp()
        s.addCleanup(shutil.rmtree, s.d, True)
        s.ns = dict(NC=base.NC, NOW=base.NOW, re=re, os=os, json=base.json, datetime=base.datetime, KV_MAP={0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}, KVG_DIR=s.d)
        exec(compile(s.code, "feed", "exec"), s.ns)

    test_applies_to_the_live_bytes_and_adds_no_write = None      # the 697a154a chain test: not this base

    def two(s, name_a="101-aaaaaaaa.json", name_b="101-bbbbbbbb.json", t_a=base.NOW - 120, t_b=base.NOW - 120):
        s.put(name_a, base.facts(head=HA, read_at=t_a))
        s.put(name_b, base.facts(head=HB, read_at=t_b))

    def rec_on(s, head): return base.row(live_gates=base.rec(head_sha=head))

    # AP1 of the delta: the base is the live file and the delta applies
    def test_the_delta_applies_to_the_live_bytes_fc8dd720(s):
        s.assertTrue(s.base_sha.startswith("fc8dd72059945c53"), s.base_sha)
        s.assertEqual(s.rc, 0)
        compile(s.src, "feed", "exec")

    # AP2: size and no write
    def test_the_delta_is_one_hunk_of_two_added_lines_and_adds_no_write(s):
        text = open(DELTA).read()
        s.assertEqual(len(re.findall(r"(?m)^@@ ", text)), 1)
        added = [l[1:] for l in text.splitlines() if l.startswith("+") and not l.startswith("+++")]
        removed = [l[1:] for l in text.splitlines() if l.startswith("-") and not l.startswith("---")]
        s.assertEqual((len(added), len(removed)), (2, 1))
        s.assertEqual(removed, ['    if best is None or pr in (None, "") or isinstance(pr, bool): return None'])
        s.assertEqual(s.src.count("\n") - s.base.count("\n"), 1)
        for line in added: s.assertIsNone(re.search(r"\.(put|create|update|delete|publish)\(|subprocess|requests|urllib", line), line)

    # AP3: the stage the delta keeps is kv_disp(row), not KV_MAP[row["stage"]]
    def test_the_stage_stays_kv_disp(s):
        seg = re.search(r"def kv_live_gates\(.*?\n(?=\S)", s.src, re.S).group(0)
        s.assertIn("open_gates_of(row, pr, kv_disp(row), kv_facts_head8(", seg)
        s.assertNotIn('KV_MAP[row["stage"]]', seg)

    # AP4: the tie rule, red on the live bytes without the delta
    def test_a_tie_with_another_head_shows_0_gates_both_orders(s):
        for names in (("101-aaaaaaaa.json", "101-bbbbbbbb.json"), ("101-bbbbbbbb.json", "101-aaaaaaaa.json")):
            for f in os.listdir(s.d): os.remove(os.path.join(s.d, f))
            s.two(*names)
            s.assertEqual(s.live(s.rec_on(HA)), ({}, NOTE_NONE))
            s.assertEqual(s.live(s.rec_on(HB)), ({}, NOTE_NONE))

    def test_the_live_bytes_without_the_delta_give_a_head_on_a_tie(s):
        ns = dict(s.ns)
        exec(compile(s.base_code, "feed", "exec"), ns)
        s.two()
        g, note = ns["kv_live_gates"](s.rec_on(HA), "101")
        s.assertNotEqual(g, {})      # the gap the delta closes: one of two different heads is used

    # AP5: same head twice and a strictly newer file still show
    def test_a_tie_with_the_same_head_and_a_newer_file_still_show_the_gates(s):
        s.put("101-aaaaaaaa.json", base.facts(head=HA))
        s.put("101-bbbbbbbb.json", base.facts(head=HA))
        g, note = s.live(s.rec_on(HA))
        s.assertEqual(sum(1 for v in g.values() if v != base.NC), 5)
        for f in os.listdir(s.d): os.remove(os.path.join(s.d, f))
        s.two(t_a=base.NOW - 300, t_b=base.NOW - 30)
        g, note = s.live(s.rec_on(HB))
        s.assertEqual(sum(1 for v in g.values() if v != base.NC), 5, note)
        s.assertEqual(s.live(s.rec_on(HA)), ({}, NOTE_NONE))

    # AP6: a numbering-2 row is read by its own stage (kv_disp), here stage 4 with a ready_to_merge sub_state
    def test_a_numbering_2_row_shows_its_gates_by_kv_disp(s):
        s.put("101-aaaaaaaa.json", base.facts(head=HA))
        r = base.row(stage=4, stage_numbering=2, sub_state="ready_to_merge")
        g, note = s.live(r)
        s.assertEqual(sum(1 for v in g.values() if v != base.NC), 5, (g, note))


if __name__ == "__main__":
    unittest.main()
