"""D7 (22-11, Alan: one door): project.items.list READ op, git.fetch of release tags, project.field.set clear, project_items_reader, and the migrated callers (board_sync, jarvis_watch, livedata tag_history).
Stubs only: fake gh transport (with a Link header attribute), fake git, fake reader/queue functions. No GitHub call, no NATS, no real state file."""
import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo")); sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo", "web"))
import dume_queue as Q, dume_consumer as C, project_items_reader as PR
PLAN, CODE = Q.REPOS["plan"], Q.REPOS["code"]
def rq(op, target="", payload=None, repo=PLAN, by="tower", **kw): return Q.validate(Q.request(op, repo, target, payload if payload is not None else {}, by, **kw))
FIELDS = [dict(id=11, name="Status", data_type="single_select", options=[dict(id="aa", name=dict(raw="7 Merged")), dict(id="bb", name=dict(raw="8 Released"))]),
          dict(id=22, name="Release", data_type="single_select", options=[dict(id="cc", name="v1.3.5")]), dict(id=33, name="State", data_type="single_select")]
def item(i, status="7 Merged", rel="v1.3.5", state=None, repo="clark-plan"):
    fl = [dict(id=11, name="Status", value=dict(name=dict(raw=status))), dict(id=22, name="Release", value=dict(name=rel))]
    if state: fl.append(dict(id=33, name="State", value=dict(name=state)))
    return dict(id=1000 + i, node_id="PVTI_%d" % i, content_type="Issue", content=dict(number=i, title="T%d" % i, repository_url="https://api.github.com/repos/insyncalan/" + repo, html_url="u%d" % i, state="open"), fields=fl)
class Gh:
    """call(method, path, body) -> (status, data); self.link is the Link header of the last answer (like gh_call.link)"""
    def __init__(s, pages, fields=FIELDS, link_attr=True):
        s.pages, s.fields, s.calls, s.n = pages, fields, [], 0
        if link_attr: s.link = ""
    def __call__(s, method, path, body=None):
        s.calls.append((method, path))
        if "/fields" in path: 
            if hasattr(s, "link"): s.link = ""
            return 200, s.fields
        pg = s.pages[s.n]; s.n += 1
        if hasattr(s, "link"): s.link = ('<https://api.github.com/x?per_page=100&after=CUR%d>; rel="next", <https://api.github.com/x?after=Z>; rel="last"' % s.n) if s.n < len(s.pages) else ""
        return 200, pg
class T(unittest.TestCase):
    def test_op_registered_and_allowed(self):
        self.assertIn("project.items.list", Q.OPS)
        for who in Q.TEAM: self.assertTrue(Q.allowed("project.items.list", who, "/nonexistent"))
        self.assertFalse(Q.allowed("project.items.list", "stranger", "/nonexistent"))
        rq("project.items.list", payload={}); rq("project.items.list", payload={"project": 3})
    def test_validation(self):
        for bad in ({"project": 0}, {"project": "3"}, {"project": True}, {"project": 1000}, {"project": 3, "owner": "x"}):
            with self.assertRaises(Q.Invalid): rq("project.items.list", payload=bad)
    def test_two_pages_normalised_and_stored(self):
        gh = Gh([[item(i) for i in range(1, 101)], [item(101, state="Merged"), item(102, repo="clark")]])
        r = C.execute(rq("project.items.list", payload={"project": 3}), False, gh)
        self.assertEqual(r["status"], "done"); d = r["detail"]
        self.assertEqual((d["count"], d["pages"], d["with_status"]), (102, 2, 102)); self.assertEqual(d["store"], "project.items.3")
        self.assertTrue(all(m == "GET" for m, _ in gh.calls))   # a read op writes nothing
        self.assertIn("after=CUR1", gh.calls[-1][1]); self.assertIn("fields[]=11&fields[]=22&fields[]=33", gh.calls[1][1])
        doc = d["_data"]["project.items.3"]; items = json.loads(doc["body"])
        self.assertEqual(doc["project"], 3); self.assertEqual(len(items), 102)
        a = items[100]; self.assertEqual((a["status"], a["release"], a["state"], a["id"], a["item_id"]), ("7 Merged", "v1.3.5", "Merged", "PVTI_101", 1101))
        self.assertEqual(a["content"], dict(number=101, type="Issue", title="T101", url="u101", state="open", repository="insyncalan/clark-plan"))
        self.assertEqual(items[101]["content"]["repository"], "insyncalan/clark")
        self.assertEqual(doc["fields"]["Status"]["options"], {"7 Merged": "aa", "8 Released": "bb"}); self.assertEqual(doc["fields"]["Status"]["id"], 11)
    def test_full_page_without_link_header_is_failed_not_guessed(self):
        r = C.execute(rq("project.items.list"), False, Gh([[item(i) for i in range(100)]], link_attr=False))
        self.assertEqual(r["status"], "failed"); self.assertIn("cannot page", r["detail"]["error"])
    def test_short_page_without_link_header_is_complete(self):
        r = C.execute(rq("project.items.list"), False, Gh([[item(1)]], link_attr=False)); self.assertEqual((r["status"], r["detail"]["count"]), ("done", 1))
    def test_not_returned_is_failed(self):
        r = C.execute(rq("project.items.list"), False, Gh([None])); self.assertEqual(r["status"], "failed")
        r = C.execute(rq("project.items.list"), False, Gh([[]], fields=[])); self.assertEqual(r["status"], "failed")
    def test_dry_run_makes_one_read_at_most(self):
        gh = Gh([[]]); r = C.execute(rq("project.items.list"), True, gh); self.assertEqual(r["status"], "dry_run"); self.assertEqual(gh.calls, [])
    def test_no_ledger_row(self): self.assertIsNone(C.ledger_row(rq("project.items.list")))
    def test_git_fetch_tag(self):
        self.assertTrue(Q.good_fetch_ref("refs/tags/v1.3.4")); self.assertFalse(Q.good_fetch_ref("refs/tags/../x")); self.assertFalse(Q.good_fetch_ref("refs/tags/"))
        self.assertEqual(C.fetch_map("refs/tags/v1.3.4"), ("refs/tags/v1.3.4", "refs/mirror/tags/v1.3.4")); self.assertEqual(C.fetch_map("main"), ("refs/heads/main", "refs/mirror/heads/main"))
        rq("git.fetch", payload={"ref": "refs/tags/v1.3.4"}, repo=CODE); rq("git.fetch", payload={"refs": ["refs/tags/v1.0.1", "main", "pull/5/head"]}, repo=CODE)
        with self.assertRaises(Q.Invalid): rq("git.fetch", payload={"ref": "refs/tags/a b"}, repo=CODE)
        calls = []
        def git(args): calls.append(list(args)); return (0, "abc\n" if "rev-parse" in args else "", "")
        with tempfile.TemporaryDirectory() as td:
            self.addCleanup(setattr, C, "MIRROR", C.MIRROR); C.MIRROR = td; os.makedirs(os.path.join(td, "insyncalan__clark.git")); open(os.path.join(td, "insyncalan__clark.git", "HEAD"), "w").write("x")
            r = C.execute(rq("git.fetch", payload={"refs": ["refs/tags/v1.3.4", "refs/tags/v1.3.3"]}, repo=CODE), False, None, git=git)
        self.assertEqual(r["status"], "noop" if r["detail"]["changed"] == 0 else "done")
        f = next(c for c in calls if "fetch" in c); self.assertIn("+refs/tags/v1.3.4:refs/mirror/tags/v1.3.4", f); self.assertIn("--no-tags", f); self.assertNotIn("--prune", f)
    def test_field_set_clear(self):
        class W(Gh):
            def __call__(s, method, path, body=None): s.calls.append((method, path, body)); return 200, {}
        w = W([]); r = C.execute(rq("project.field.set", "0", {"project": 3, "item_id": "1101", "field_id": 33, "clear": True}, by="wanda"), False, w)
        self.assertEqual(r["status"], "done"); self.assertEqual(w.calls[0][2], {"fields": [{"id": 33, "value": None}]}); self.assertEqual(w.calls[0][0], "PATCH")
        r = C.execute(rq("project.field.set", "0", {"project": 3, "item_id": "1101", "field_id": 33}, by="wanda"), False, W([])); self.assertEqual(r["status"], "failed")   # no value and no clear: still refused
class Reader(unittest.TestCase):
    def doc(self, at, project=3, items=None): return dict(project=project, fetched_at=at, body=json.dumps(items if items is not None else [{"id": "x", "status": "1 Not started"}]), fields={"Status": {"id": 11, "options": {}}})
    def test_fresh_read_no_queue(self):
        q = []; its, note = PR.items("tower", 900, 3, 0, read=lambda p: self.doc(1000), queue=lambda *a: q.append(a) or (True, ""), now=lambda: 1500)
        self.assertEqual((its[0]["id"], note, q), ("x", None, []))
    def test_stale_queues_one_and_not_checked(self):
        q = []; its, note = PR.items("tower", 900, 3, 0, read=lambda p: self.doc(100), queue=lambda *a: q.append(a) or (True, ""), now=lambda: 3000)
        self.assertIsNone(its); self.assertTrue(note.startswith("NOT_CHECKED: project.items.list pending")); self.assertEqual(len(q), 1); self.assertEqual(q[0][1], "projitems-3-10")
    def test_missing_and_wrong_project_and_bad_body(self):
        for d in (None, self.doc(2999, project=4), dict(self.doc(2999), body="not json")):
            q = []; its, note = PR.items("tower", 900, 3, 0, read=lambda p, d=d: d, queue=lambda *a: q.append(a) or (True, ""), now=lambda: 3000)
            self.assertIsNone(its); self.assertIn("NOT_CHECKED", note); self.assertEqual(len(q), 1)
    def test_queue_failure_is_reported(self):
        its, note = PR.items("tower", 900, 3, 0, read=lambda p: None, queue=lambda *a: (False, "boom"), now=lambda: 3000); self.assertIn("NOT queued: boom", note)
    def test_wait_rereads_after_the_request(self):
        docs = [self.doc(100), self.doc(2990)]; its, note = PR.items("tower", 900, 3, 60, read=lambda p: docs.pop(0), queue=lambda p, k, r, w: (True, ""), now=lambda: 3000)
        self.assertEqual((its[0]["id"], note), ("x", None))
    def test_dume_result_parse(self):
        class R: returncode = 0; stdout = 'noise\n{"status": "done", "detail": {"item_id": 77}}\n'; stderr = ""
        ok, r = PR.dume(["project-add", "5"], "wanda", run=lambda *a, **k: R()); self.assertTrue(ok); self.assertEqual(PR.add_item(5, "wanda", run=lambda *a, **k: R())[0], 77)
        class F(R): returncode = 1; stdout = '{"status": "failed"}'
        self.assertFalse(PR.set_field(1, 2, "v", "wanda", run=lambda *a, **k: F())[0])
        seen = []; PR.set_field(1, 2, None, "wanda", run=lambda cmd, **k: seen.append(cmd) or R()); self.assertIn("--clear", seen[0]); self.assertNotIn("--value", seen[0])
class Callers(unittest.TestCase):
    def test_board_sync_main_stops_when_not_checked(self):
        import board_sync as B
        old = B.PR.items; B.PR.items = lambda *a, **k: (None, "NOT_CHECKED: project.items.list pending (x)")
        try:
            with self.assertRaises(SystemExit) as e: B.main()
            self.assertIn("NOT_CHECKED", str(e.exception))
        finally: B.PR.items = old
    def test_board_sync_apply_through_dume_and_never_clears_on_unknown_option(self):
        import board_sync as B
        calls = []; oi, of, oa, od = B.PR.items, B.PR.set_field, B.PR.add_item, B.PR.fields
        B.PR.fields = lambda p=3: {"Status": {"id": 11, "options": {"8 Released": "bb"}}, "Release": {"id": 22, "options": {}}, "State": {"id": 33, "options": {}}}
        B.PR.set_field = lambda item, field, value, by, **k: calls.append((item, field, value, by)) or (True, {})
        proj = [{"id": "PVTI_5", "item_id": 1005, "status": "7 Merged", "state": "Open", "content": {"number": 5, "type": "Issue", "repository": "insyncalan/clark-plan"}}]
        p = {"items": [dict(id=5, action="advance", implied=8, release="1.3.5", state_stale=True), dict(id=5, action="advance", implied=3, release="1.3.5", state_stale=False)]}
        try:
            with tempfile.TemporaryDirectory() as td:
                os.environ["BOARD_BACKUPS"] = td; n = B.apply(p, proj, True)
        finally: B.PR.items, B.PR.set_field, B.PR.add_item, B.PR.fields = oi, of, oa, od
        self.assertEqual(calls[0], (1005, 11, "bb", "wanda")); self.assertEqual(calls[1], (1005, 33, None, "wanda"))   # advance, then the stale State is cleared
        self.assertEqual(n.get("status"), 1); self.assertEqual(n.get("failed"), 1)   # "3 PR open" has no option id: counted failed, NOT sent as a clear
        self.assertEqual(len(calls), 2)
    def test_tag_history_reads_mirror_and_queues_missing(self):
        import livedata as L
        runs = []
        def fake(cmd, **k):
            runs.append(cmd)
            class R: pass
            r = R(); r.returncode = 0; r.stderr = ""; r.stdout = "Merge pull request #7 from a/b\nMerge pull request #9 from c/d\n"
            if "refs/mirror/tags/v2" in cmd: r.returncode = 128; r.stdout = ""
            return r
        old = L.subprocess.run; L.subprocess.run = fake
        try: hist, miss = L.tag_history(["v1", "v2"])
        finally: L.subprocess.run = old
        self.assertEqual(hist, {"v1": {7, 9}}); self.assertEqual(miss, ["v2"])
        q = runs[-1]; self.assertIn("dume_cli.py", q[1]); self.assertEqual(q[2:5], ["git", "fetch", "refs/tags/v2"]); self.assertIn("--wait", q); self.assertEqual(q[q.index("--wait") + 1], "0"); self.assertFalse([c for c in runs if c[:2] == ["git", "fetch"]])
        self.assertNotIn("origin", " ".join(" ".join(c) for c in runs))
    def test_tag_history_parses_squash_subjects(self):
        import livedata as L
        class R: pass
        def fake(cmd, **k):
            r = R(); r.returncode = 0; r.stderr = ""; r.stdout = "Fix a (#11)\nMerge pull request #7 from a/b\n"; return r
        old = L.subprocess.run; L.subprocess.run = fake
        try: hist, miss = L.tag_history(["v1"])
        finally: L.subprocess.run = old
        self.assertEqual(hist, {"v1": {7, 11}}); self.assertEqual(miss, [])
if __name__ == "__main__": unittest.main()
