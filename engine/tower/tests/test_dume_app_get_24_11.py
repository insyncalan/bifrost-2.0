"""tests for the Dum-E app.get op (24-11): fake gh transport only, no GitHub, no NATS."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
APP = dict(id=10562, slug="mergify", name="Mergify", node_id="X", client_id="Iv1", description="secret-ish", owner=dict(login="Mergifyio", id=1, email="a@b"), permissions=dict(contents="write"), events=["push"], html_url="u")
class Fake:
    def __init__(self): self.calls = []
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body)); return 200, dict(APP)
def rq(payload, who="wanda"):
    return Q.validate(Q.request("app.get", CODE, "", payload, who, "read app", None))
class T(unittest.TestCase):
    def test_listed_and_allow(self):
        self.assertIn("app.get", Q.OPS)
        for who in ("jarvis", "wanda"): rq(dict(slug="mergify"), who)
        for who in ("cap", "banner", "romanoff", "tower", "friday"):
            with self.assertRaises(Q.Invalid): rq(dict(slug="mergify"), who)
    def test_slug_validation(self):
        for bad in ({}, dict(slug=""), dict(slug="Mergify"), dict(slug="a/b"), dict(slug="../x"), dict(slug="a"*41), dict(slug=5), dict(slug="x", y=1), dict(slug="a b")):
            with self.assertRaises(Q.Invalid): rq(bad)
        rq(dict(slug="a"*40)); rq(dict(slug="my-app-1"))
    def test_get_only_and_filter(self):
        f = Fake(); r = C.execute(rq(dict(slug="mergify")), False, f); self.assertEqual(r["status"], "done")
        self.assertEqual(r["detail"], dict(id=10562, slug="mergify", name="Mergify", owner="Mergifyio"))
        self.assertEqual(f.calls, [("GET", "apps/mergify", None)])
    def test_dry_no_calls(self):
        f = Fake(); r = C.execute(rq(dict(slug="mergify")), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
if __name__ == "__main__": unittest.main()
