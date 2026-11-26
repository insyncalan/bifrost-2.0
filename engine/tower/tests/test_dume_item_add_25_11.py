"""project.item.add via GraphQL (25-11). Stubs only: fake transport, no GitHub, no NATS."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN = Q.REPOS["plan"]
def rq(target="1627"): return Q.validate(Q.request("project.item.add", PLAN, target, {}, "jarvis"))
class Gh:
    def __init__(s, add_err=None, pid="PVT_p"): s.calls, s.add_err, s.pid = [], add_err, pid
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        if path.startswith("repos/"): return 200, dict(node_id="I_abc")
        if path.startswith("users/"): return 201, dict(id="PVTI_rest")
        q = body["query"]
        if "addProjectV2ItemById" in q:
            if s.add_err: return 200, {"errors": [{"message": s.add_err}]}
            return 200, {"data": {"addProjectV2ItemById": {"item": {"id": "PVTI_new"}}}}
        if "user(login" in q: return 200, {"data": {"user": {"projectV2": {"id": s.pid}}}}
        return 200, {"data": {"repository": {"issue": {"id": "I_abc", "projectItems": {"nodes": [dict(id="PVTI_old", isArchived=False, project=dict(id="PVT_p", number=3))]}}}}}
class T(unittest.TestCase):
    def test_three_calls_in_order_node_id_without_projectv2(self):
        g = Gh(); r = C.execute(rq(), False, g)
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"]["item_id"], "PVTI_new"); self.assertEqual(len(g.calls), 3)
        self.assertEqual(g.calls[0][:2], ("GET", "repos/%s/issues/1627" % PLAN)); self.assertNotIn("projectv2", repr(g.calls[0]).lower())
        self.assertEqual(g.calls[1][:2], ("POST", "graphql")); self.assertIn("projectV2(number", g.calls[1][2]["query"]); self.assertEqual(g.calls[1][2]["variables"], {"o": "insyncalan", "n": 3})
        self.assertEqual(g.calls[2][:2], ("POST", "graphql")); self.assertIn("addProjectV2ItemById", g.calls[2][2]["query"]); self.assertEqual(g.calls[2][2]["variables"], {"p": "PVT_p", "c": "I_abc"})
        self.assertFalse([c for c in g.calls if c[1].startswith("users/")])
    def test_already_on_board_is_noop_with_item_id(self):
        r = C.execute(rq(), False, Gh(add_err="Content already exists in this project")); self.assertEqual(r["status"], "noop"); self.assertEqual(r["detail"]["item_id"], "PVTI_old")
    def test_other_graphql_failure_falls_back_to_rest(self):
        g = Gh(pid=None); r = C.execute(rq(), False, g); self.assertEqual(g.calls[-1][:2], ("POST", "users/insyncalan/projectsV2/3/items"))
if __name__ == "__main__": unittest.main()
