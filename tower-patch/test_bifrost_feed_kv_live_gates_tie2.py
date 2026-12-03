"""Row 2074: two or more facts files with an equal read_at that differ in head_sha, pr or pr_state give no head in the 2.0 board view (tower-patch/bifrost_feed_kv_live_gates.patch, kv_facts_head8). Run by hand: no CI run discovers tower-patch tests.
Uses the patched module and fixtures of test_bifrost_feed_kv_live_gates.py and the class Tie of test_bifrost_feed_kv_live_gates_tie.py (imported, not edited)."""
import itertools, json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_bifrost_feed_kv_live_gates as base
import test_bifrost_feed_kv_live_gates_tie as tie
NOTE_NONE = tie.NOTE_NONE
NAMES = ("101-aaaaaaaa.json", "101-bbbbbbbb.json", "101-cccccccc.json")
class TieKey(unittest.TestCase):
    setUpClass = classmethod(base.T.setUpClass.__func__)
    tearDownClass = classmethod(base.T.tearDownClass.__func__)
    setUp = base.T.setUp
    put = base.T.put
    live = base.T.live
    def clear(s):
        for f in os.listdir(s.d): os.remove(os.path.join(s.d, f))
    def head8(s): return s.ns["kv_facts_head8"]("101", 12, s.d)   # the inner function, no swallowing wrapper
    def five(s, g): return sum(1 for v in g.values() if v != base.NC)
    def both_orders(s, kw_a, kw_b):
        out = []
        for na, nb in ((NAMES[0], NAMES[1]), (NAMES[1], NAMES[0])):
            s.clear(); s.put(na, base.facts(**kw_a)); s.put(nb, base.facts(**kw_b))
            out.append(s.live(base.row()))
        return out
    # AP1
    def test_same_head_merged_and_open_gives_0_gates_in_both_name_orders(s):
        out = s.both_orders(dict(state="open"), dict(state="merged")); s.assertEqual(out[0], out[1]); s.assertEqual(out[0], ({}, NOTE_NONE))
        out = s.both_orders(dict(state="merged"), dict(state="open")); s.assertEqual(out[0], out[1]); s.assertEqual(out[0], ({}, NOTE_NONE))
    # AP2
    def test_same_head_and_another_pr_gives_0_gates_in_both_name_orders(s):
        for ka, kb in ((dict(pr=12), dict(pr=13)), (dict(pr=13), dict(pr=12))):
            out = s.both_orders(ka, kb); s.assertEqual(out[0], out[1]); s.assertEqual(out[0], ({}, NOTE_NONE))
    # AP3
    def test_three_files_two_same_head_and_one_other_gives_no_exception_and_0_gates(s):
        for other in range(3):
            s.clear()
            for i, nm in enumerate(NAMES): s.put(nm, base.facts(head=tie.HB if i == other else tie.HA))
            s.assertIsNone(s.head8()); s.assertEqual(s.live(base.row()), ({}, NOTE_NONE)); s.assertEqual(s.live(base.row(live_gates=base.rec(head_sha=tie.HB))), ({}, NOTE_NONE))
    # AP4
    def test_a_true_duplicate_still_shows_the_gates(s):
        s.put(NAMES[0], base.facts()); s.put(NAMES[1], base.facts())
        g, note = s.live(base.row()); s.assertEqual(s.five(g), 5); s.assertTrue(note.startswith("live gates from the ledger row"))
        s.assertEqual(s.head8(), base.H[:8])
    # 3-file tie: two same, one differing in head_sha, pr or pr_state, in every file order
    def test_three_files_one_differing_key_gives_no_head_in_every_order(s):
        for key, val in (("head", tie.HB), ("pr", 13), ("state", "merged")):
            for perm in itertools.permutations(range(3)):   # perm[i] = which file role sits at name i; role 2 is the odd one
                s.clear()
                for nm, role in zip(NAMES, perm): s.put(nm, base.facts(**({key: val} if role == 2 else {})))
                s.assertIsNone(s.head8(), (key, perm)); s.assertEqual(s.live(base.row()), ({}, NOTE_NONE), (key, perm))
    def test_three_files_all_same_still_the_head(s):
        for nm in NAMES: s.put(nm, base.facts())
        s.assertEqual(s.head8(), base.H[:8])
    def test_a_newer_file_after_a_conflicting_tie_still_wins(s):
        s.put(NAMES[0], base.facts(state="open", read_at=base.NOW - 300)); s.put(NAMES[1], base.facts(state="merged", read_at=base.NOW - 300)); s.put(NAMES[2], base.facts(read_at=base.NOW - 30))
        s.assertEqual(s.head8(), base.H[:8])
    # Row 2074 hostile read: str/int pr and pr_state case on a tie are different values, no head
    def test_a_tie_of_pr_int_and_pr_str_gives_no_head_in_both_name_orders(s):
        for ka, kb in ((dict(pr=12), dict(pr="12")), (dict(pr="12"), dict(pr=12))):
            out = s.both_orders(ka, kb); s.assertEqual(out[0], out[1]); s.assertEqual(out[0], ({}, NOTE_NONE))
            s.assertIsNone(s.head8())
    def test_a_tie_of_pr_state_Open_and_open_gives_no_head_in_both_name_orders(s):
        for ka, kb in ((dict(state="Open"), dict(state="open")), (dict(state="open"), dict(state="Open"))):
            out = s.both_orders(ka, kb); s.assertEqual(out[0], out[1]); s.assertEqual(out[0], ({}, NOTE_NONE))
            s.assertIsNone(s.head8())
    def test_four_files_2_and_2_or_3_and_1_give_no_head_in_every_order(s):
        for split in (2, 3):
            for perm in itertools.permutations(range(4)):   # perm[i] = role at name i; roles below split are "A", the rest "B"
                s.clear()
                for i, role in enumerate(perm): s.put("101-%08x.json" % (0xaaaaaaaa + i), base.facts(head=tie.HA if role < split else tie.HB))
                s.assertIsNone(s.head8(), (split, perm))
    def test_a_conflicting_tie_followed_or_preceded_by_an_older_file_gives_no_head(s):
        for pos in range(3):
            s.clear()
            roles = [dict(state="open"), dict(state="merged")]; roles.insert(pos, None)
            for i, kw in enumerate(roles):
                if kw is None: s.put("101-%08x.json" % (0xaaaaaaaa + i), base.facts(read_at=base.NOW - 900))
                else: s.put("101-%08x.json" % (0xaaaaaaaa + i), base.facts(read_at=base.NOW - 300, **kw))
            s.assertIsNone(s.head8(), pos); s.assertEqual(s.live(base.row()), ({}, NOTE_NONE), pos)
if __name__ == "__main__": unittest.main()
