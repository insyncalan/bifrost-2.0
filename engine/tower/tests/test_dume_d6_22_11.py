"""D6 request model gaps (22-11): failure kind + call in the result, pr_min shrink step, invalid request answered under its own key, client retry with the same key."""
import asyncio, json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C, dume_client as K
PLAN = Q.REPOS["plan"]
def rq(op, target="5", payload=None): return Q.validate(Q.request(op, PLAN, target, payload or {}, "wanda"))
class Fake:
    def __init__(s, exc): s.exc = exc
    def __call__(s, m, p, b=None): raise s.exc
class T(unittest.TestCase):
    def test_classify(self):
        c = C.classify
        self.assertEqual(c("HTTP 403 Commenting is disabled on issues with more than 2500 comments", 403), "target_locked")
        self.assertEqual(c("HTTP 404 Not Found", 404), "not_found")
        self.assertEqual(c("payload.body missing", 400), "bad_payload")
        self.assertEqual(c("result too big for the store even without bodies (1000 rows)", 500), "too_big")
        self.assertEqual(c("HTTP 403 Resource not accessible", 403), "permission")
        self.assertEqual(c("boom"), "other")
    def test_failed_result_has_kind_and_call(self):
        r = C.execute(rq("issue.comment", payload=dict(body="x")), False, Fake(C.Fatal(404, "HTTP 404 Not Found", "POST repos/a/b/issues/5/comments")))
        self.assertEqual((r["status"], r["detail"]["kind"], r["detail"]["call"]), ("failed", "not_found", "POST repos/a/b/issues/5/comments"))
        self.assertIn("404", r["detail"]["error"])
    def test_fatal_without_where_still_works(self):
        r = C.execute(rq("issue.comment", payload=dict(body="x")), False, Fake(C.Fatal(422, "HTTP 422 bad")))
        self.assertEqual(r["detail"]["kind"], "bad_payload"); self.assertNotIn("call", r["detail"])
    def test_gh_call_where_has_no_query_or_body(self):
        t = dict(status=404, headers={}, body_text='{"message":"Not Found"}', stderr="")
        with mock.patch.object(C.gh_shared, "gh_raw", return_value=t):
            with self.assertRaises(C.Fatal) as cm: C.gh_call("PATCH", "users/o/projectsV2/3/items/X?secret=1", {"fields": []})
        self.assertEqual(cm.exception.where, "PATCH users/o/projectsV2/3/items/X")
    def test_audit_carries_kind_and_call(self):
        with tempfile.TemporaryDirectory() as d:
            C.AUDIT = d + "/a.jsonl"
            C.audit(dict(key="k", op="issue.comment", status="failed", detail=dict(error="HTTP 404 Not Found", kind="not_found", call="POST x")))
            a = json.loads(open(C.AUDIT).read()); self.assertEqual((a["kind"], a["call"]), ("not_found", "POST x"))
            C.audit(dict(key="k", op="issue.comment", status="done", detail={})); self.assertNotIn("kind", json.loads(open(C.AUDIT).read().splitlines()[1]))
    def test_pr_min_fits_when_slim_does_not(self):
        rows = [dict(number=i, title="t" * 300, state="open", head_ref="h" * 200, merged_at=None, created_at="x" * 50, labels=["l" * 90] * 9, head_sha="a" * 40, base_ref="main" * 40, merge_commit_sha=None, updated_at="u", closed_at=None, draft=False, body="b" * 10) for i in range(1000)]
        with self.assertRaises(C.Fatal): C.fit_text(rows, [C.pr_slim])
        t, tr = C.fit_text(rows, [C.pr_slim, C.pr_min]); self.assertTrue(tr); self.assertEqual(len(json.loads(t)), 1000); self.assertEqual(json.loads(t)[0]["number"], 0)
    def test_invalid_request_answered_under_own_key(self):
        class M:
            data = json.dumps(dict(v=1, key="mykey-1", op="nope.op", repo=PLAN, requester="jarvis", payload={})).encode(); termed = False
            async def term(s): s.termed = True
        puts = []
        async def get_result(js, k): return None
        async def put_result(js, r): puts.append(r)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(Q, "get_result", get_result), mock.patch.object(Q, "put_result", put_result):
            C.AUDIT = d + "/a.jsonl"; C.LOGF = d + "/l"; m = M(); asyncio.run(C.handle(None, m, dict(attempts={}, hold_until=0)))
            a = json.loads(open(C.AUDIT).read())
        self.assertTrue(m.termed); self.assertEqual((puts[0]["key"], puts[0]["status"], puts[0]["requester"], puts[0]["op"]), ("mykey-1", "failed", "jarvis", "nope.op"))
        self.assertEqual((a["op"], a["requester"], a["kind"]), ("nope.op", "jarvis", "bad_payload"))
    def test_invalid_garbage_keeps_old_behaviour(self):
        class M:
            data = b"not json"; termed = False
            async def term(s): s.termed = True
        puts = []
        async def put_result(js, r): puts.append(r)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(Q, "put_result", put_result):
            C.AUDIT = d + "/a.jsonl"; C.LOGF = d + "/l"; m = M(); asyncio.run(C.handle(None, m, {})); a = json.loads(open(C.AUDIT).read())
        self.assertTrue(m.termed); self.assertEqual(puts, []); self.assertTrue(a["key"].startswith("invalid-"))
    def test_client_retries_error_once_with_same_key(self):
        seen = []
        def once(op, repo, target, payload, requester, key, reason, wait): seen.append(key); return dict(status="error" if len(seen) == 1 else "done", key=key)
        with mock.patch.object(K, "_send_once", once): r = K.send("issue.comment", "plan", 5, {"body": "x"}, "wanda", "k1", retry_sleep=0)
        self.assertEqual((r["status"], seen), ("done", ["k1", "k1"]))
    def test_client_does_not_retry_queued_or_done_or_second_error(self):
        for first, n in (("queued", 1), ("done", 1), ("failed", 1), ("error", 2)):
            seen = []
            def once(*a): seen.append(1); return dict(status=first)
            with mock.patch.object(K, "_send_once", once): K.send("issue.comment", "plan", 5, {}, "w", "k", retry_sleep=0)
            self.assertEqual(len(seen), n, first)
if __name__ == "__main__": unittest.main()
