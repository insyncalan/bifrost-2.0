"""Row 2073: two facts files with an equal read_at and another head_sha give no head in the 2.0 board view (tower-patch/bifrost_feed_kv_live_gates.patch, kv_facts_head8). Run by hand: no CI run discovers tower-patch tests.
Uses the patched module and fixtures of test_bifrost_feed_kv_live_gates.py (imported, not edited)."""
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_bifrost_feed_kv_live_gates as base
NOTE_NONE = "live gates not checked: stale or other head"
HA, HB = "a" * 40, "b" * 40
class Tie(unittest.TestCase):
    setUpClass = classmethod(base.T.setUpClass.__func__)
    tearDownClass = classmethod(base.T.tearDownClass.__func__)
    setUp = base.T.setUp
    put = base.T.put
    live = base.T.live
    def two(s, name_a="101-aaaaaaaa.json", name_b="101-bbbbbbbb.json", t_a=base.NOW - 120, t_b=base.NOW - 120):
        s.put(name_a, base.facts(head=HA, read_at=t_a)); s.put(name_b, base.facts(head=HB, read_at=t_b))
    def rec_on(s, head): return base.row(live_gates=base.rec(head_sha=head))
    # AP1
    def test_a_tie_with_another_head_shows_0_gates_for_record_a(s):
        s.two(); s.assertEqual(s.live(s.rec_on(HA)), ({}, NOTE_NONE))
    # AP2
    def test_a_tie_with_another_head_shows_0_gates_for_record_b(s):
        s.two("101-bbbbbbbb.json", "101-aaaaaaaa.json"); s.assertEqual(s.live(s.rec_on(HB)), ({}, NOTE_NONE))   # head b sits in the file that sorts first
    # AP3
    def test_a_tie_with_the_same_head_still_shows_the_gates(s):
        s.put("101-aaaaaaaa.json", base.facts(head=HA)); s.put("101-bbbbbbbb.json", base.facts(head=HA))
        g, note = s.live(s.rec_on(HA))
        s.assertEqual(g, dict(ci_scan="pass", pointmap="pass", ci="pass", read="wait", merge="wait", argos=base.NC))
        s.assertEqual(sum(1 for k, v in g.items() if v != base.NC), 5)
        s.assertTrue(note.startswith("live gates from the ledger row"))
    # AP4
    def test_swapping_the_file_names_gives_the_same_result(s):
        out = []
        for na, nb in (("101-aaaaaaaa.json", "101-bbbbbbbb.json"), ("101-bbbbbbbb.json", "101-aaaaaaaa.json")):
            for f in os.listdir(s.d): os.remove(os.path.join(s.d, f))
            s.two(na, nb); out.append([s.live(s.rec_on(HA)), s.live(s.rec_on(HB))])
        s.assertEqual(out[0], out[1]); s.assertEqual(out[0], [({}, NOTE_NONE)] * 2)
    # AP5
    def test_a_strictly_newer_file_still_wins(s):
        for ta, tb, win, lose in ((base.NOW - 300, base.NOW - 30, HB, HA), (base.NOW - 30, base.NOW - 300, HA, HB)):
            s.two(t_a=ta, t_b=tb)
            g, note = s.live(s.rec_on(win)); s.assertEqual(sum(1 for v in g.values() if v != base.NC), 5, note)
            s.assertEqual(s.live(s.rec_on(lose)), ({}, NOTE_NONE))
if __name__ == "__main__": unittest.main()
