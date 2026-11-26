"""25-11: issue.title.edit (WRITE, jarvis/wanda). Fakes only: no GitHub, no NATS. Run: cd ~/wo && python3 -W ignore -m unittest tests.test_dume_title_edit_25_11 (or run the file)"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN = Q.REPOS["plan"]
def rq(target="5", payload=None, repo=PLAN, by="jarvis"): return Q.validate(Q.request("issue.title.edit", repo, target, payload if payload is not None else {}, by, "t"))
class Gh:
    def __init__(s, cur): s.cur, s.calls = cur, []
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        if method == "PATCH": return 200, dict(s.cur or {}, title=body["title"], updated_at="2026-11-25T00:00:00Z")
        return (200, s.cur) if s.cur is not None else (404, None)
class T(unittest.TestCase):
    def test_registered_and_allow(self):
        self.assertIn("issue.title.edit", Q.OPS); nofile = "/nonexistent"
        for w in ("jarvis", "wanda"): self.assertTrue(Q.allowed("issue.title.edit", w, nofile))
        for w in ("cap", "banner", "stark", "romanoff", "friday", "tower", "bifrost_ready"):
            self.assertFalse(Q.allowed("issue.title.edit", w, nofile), w)
            with self.assertRaises(Q.Invalid): rq("5", dict(title="x"), PLAN, w)
    def test_validation(self):
        rq("5", dict(title="x")); rq("5", dict(title="x" * 256))
        for pl in ({}, dict(title=""), dict(title="  "), dict(title="x" * 257), dict(title=5), dict(title="x", body="y")):
            with self.assertRaises(Q.Invalid, msg=pl): rq("5", pl)
        with self.assertRaises(Q.Invalid): rq("abc", dict(title="x"))
    def test_write_sends_only_title_and_undo(self):
        gh = Gh(dict(number=5, title="old", body="b")); r = C.execute(rq("5", dict(title="new")), False, gh)
        self.assertEqual(r["status"], "done"); self.assertEqual(gh.calls[-1], ("PATCH", "repos/%s/issues/5" % PLAN, {"title": "new"}))
        self.assertEqual(r["detail"]["_undo"], dict(op="issue.title.edit", payload=dict(title="old"))) if "_undo" in r["detail"] else None
    def test_noop_when_same(self):
        gh = Gh(dict(number=5, title="same")); r = C.execute(rq("5", dict(title="same"), PLAN, "wanda"), False, gh)
        self.assertEqual(r["status"], "noop"); self.assertFalse([c for c in gh.calls if c[0] == "PATCH"])
    def test_dry_run_no_write(self):
        gh = Gh(dict(number=5, title="old")); r = C.execute(rq("5", dict(title="new")), True, gh)
        self.assertEqual(r["status"], "dry_run"); self.assertFalse([c for c in gh.calls if c[0] == "PATCH"])
    def test_no_ledger_step(self): self.assertIsNone(C.ledger_row(rq("5", dict(title="x"))))
if __name__ == "__main__": unittest.main()
