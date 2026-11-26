"""project.field.set item id guard (23-11 auto-heal). Stubs only: no GitHub."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN = Q.REPOS["plan"]
def rq(item): return Q.validate(Q.request("project.field.set", PLAN, "0", dict(project=3, item_id=item, field_id=1, value="x"), "jarvis"))
class T(unittest.TestCase):
    def test_bad_ids_refused(self):
        for bad in ("", None, "$ITEM", "ITEM", "PVTI_", "PVTI_a b", "12"):
            with self.assertRaises(Q.Invalid) as e: rq(bad)
            self.assertIn("PVTI_", str(e.exception))
    def test_valid_id_passes(self):
        self.assertEqual(rq("PVTI_lADOABC-1_x")["op"], "project.field.set")
    def test_numeric_id_passes_and_pvti_maps_to_numeric(self):
        self.assertEqual(rq("285248751")["op"], "project.field.set")
        class Cl:
            def read(s, path): return [dict(id=111, node_id="PVTI_other"), dict(id=285248751, node_id="PVTI_want")]
        self.assertEqual(C.numeric_item(Cl(), "o", 3, "PVTI_want"), "285248751")
        self.assertEqual(C.numeric_item(Cl(), "o", 3, "777"), "777")
        with self.assertRaises(C.Fatal): C.numeric_item(Cl(), "o", 3, "PVTI_missing")
    def test_consumer_guard_no_gh_call(self):
        calls = []
        r = Q.request("project.field.set", PLAN, "0", dict(project=3, item_id="$ITEM", field_id=1, value="x"), "jarvis")
        res = C.execute(r, False, lambda *a, **k: calls.append(a) or (200, {}))
        self.assertEqual(res["status"], "failed"); self.assertEqual(calls, [])
if __name__ == "__main__": unittest.main()
