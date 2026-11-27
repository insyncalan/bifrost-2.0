"""Engine-style unittest: the tower readers of ledger gh (bifrost_feed.py line 179 and 247, stage7.group_of / from_items / summarize) with a gh that is
null (the new exporter writes gh = {issue_state: null, pr_state: null, tag: null}). Read-only, no network.
FEEDPATCH_DIR picks the directory holding the two files under test (default: the directory of this test).
bifrost_feed.py is a script, so it is run as a subprocess in a throw-away HOME; STUBS: ledger_guard, ledger_read, stage_hist (the tower modules are not here),
ledger.py (absent, so the feed falls back to www/live/ledger.json). Everything is written under a temp dir."""
import json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); DIR = os.environ.get("FEEDPATCH_DIR") or HERE
sys.path.insert(0, DIR)
import stage7
NULLGH = {"issue_state": None, "pr_state": None, "tag": None}
STUBS = {
 "ledger_guard.py": "def gate0_view(d): return None\ndef closed_still(d): return False\n",
 "ledger_read.py": "def snapshot(): return {'rows': {}, 'keys': {}}\ndef keys_fresh(s): return False\n",
 "stage_hist.py": "def dt_full(t): return 'T'\ndef build(x): return []\n",
}
def run_feed(rows):
    """-> feed.json dict built by DIR/bifrost_feed.py from these ledger rows."""
    tmp = tempfile.mkdtemp(); self_home = tmp + "/home"
    try:
        os.makedirs(self_home + "/wo"); os.makedirs(self_home + "/www/live"); os.makedirs(tmp + "/run")
        shutil.copy(DIR + "/bifrost_feed.py", tmp + "/run/bifrost_feed.py"); shutil.copy(DIR + "/stage7.py", self_home + "/wo/stage7.py")
        for k, v in STUBS.items():
            open((tmp + "/run/" if k == "stage_hist.py" else self_home + "/wo/") + k, "w").write(v)
        json.dump({"rows": rows}, open(self_home + "/www/live/ledger.json", "w"))
        env = dict(os.environ, HOME=self_home, FEED_TEST_DIR=tmp + "/t")
        r = subprocess.run([sys.executable, tmp + "/run/bifrost_feed.py"], env=env, capture_output=True, text=True, timeout=60)
        if r.returncode: raise AssertionError("feed failed: " + r.stderr[-600:])
        return json.load(open(tmp + "/t/out/feed.json"))
    finally: shutil.rmtree(tmp, ignore_errors=True)
def row(n, stage, **kw): return dict(dict(row=n, stage=stage, title="t%d" % n, release="1.3", src="x"), **kw)
def item(feed, n): return [i for i in feed["items"] if i["row"] == n][0]
def grp(s, gid): return [g for g in s["groups"] if g["id"] == gid][0]

class GroupOf(unittest.TestCase):
    def test_real_values_keep_their_groups(self):
        for gh, want in [({"issue_state": "open", "pr_state": "open", "tag": None}, "followup"), ({"pr_state": "open", "tag": "v1.2"}, "followup"),
                         ({"issue_state": "open", "pr_state": "merged", "tag": "v1.2"}, "shipped"), ({"tag": "v1.2"}, "shipped"),
                         ({"issue_state": "closed", "pr_state": "merged", "tag": None}, "candidate"), ({"issue_state": "open", "pr_state": None, "tag": None}, "candidate"),
                         ({"issue_state": None, "pr_state": "merged", "tag": None}, "candidate"), ({"issue_state": None, "pr_state": None, "tag": "v1.3"}, "shipped")]:
            self.assertEqual(stage7.group_of(gh), want, gh)
    def test_null_forms_are_not_read(self):
        for gh in (None, {}, dict(NULLGH), {"issue_state": None}):
            self.assertEqual(stage7.group_of(gh), "not_read", repr(gh))
    def test_non_dict_does_not_crash(self):
        for gh in ("", "open", 0, []): self.assertEqual(stage7.group_of(gh), "not_read", repr(gh))
    def test_not_read_group_is_named(self):
        self.assertEqual(stage7.NOT_READ[1], "Not read")

class Summaries(unittest.TestCase):
    def test_summarize_null_row_in_not_read(self):
        s = stage7.summarize([dict(row=1, stage=7, gh=None), dict(row=2, stage=7, gh=dict(NULLGH)), dict(row=3, stage=7, gh={"tag": "v1"}), dict(row=4, stage=7, gh={"issue_state": "open"}), dict(row=5, stage=7)])
        self.assertEqual(grp(s, "not_read")["rows"], [1, 2, 5]); self.assertEqual(grp(s, "shipped")["rows"], [3]); self.assertEqual(grp(s, "candidate")["rows"], [4])
        self.assertEqual(sum(g["count"] for g in s["groups"]), s["total"])
    def test_from_items_real_values_checked(self):
        s = stage7.from_items([dict(row=1, stage=7, s7="candidate"), dict(row=2, stage=7, s7="shipped"), dict(row=3, stage=7, s7="followup"), dict(row=4, stage=3, s7=None)])
        self.assertTrue(s["checked"]); self.assertEqual([g["id"] for g in s["groups"]], ["candidate", "shipped", "followup"]); self.assertEqual(s["total"], 3)
        self.assertEqual([g["rows"] for g in s["groups"]], [[1], [2], [3]])
    def test_from_items_missing_s7_still_unchecked_and_empty(self):
        s = stage7.from_items([dict(row=1, stage=7, s7="candidate"), dict(row=2, stage=7, s7=None)])
        self.assertFalse(s["checked"]); self.assertEqual(sum(g["count"] for g in s["groups"]), 0)
    def test_from_items_not_read_is_listed_and_not_checked(self):
        s = stage7.from_items([dict(row=1, stage=7, s7="candidate"), dict(row=2, stage=7, s7="not_read")])
        self.assertFalse(s["checked"]); self.assertEqual(grp(s, "not_read")["rows"], [2]); self.assertEqual(grp(s, "candidate")["rows"], [1]); self.assertEqual(sum(g["count"] for g in s["groups"]), s["total"])

class FeedStage0(unittest.TestCase):
    def test_gh_variants_at_stage_0(self):
        f = run_feed([row(1, 0, gh=None), row(2, 0, gh={}), row(3, 0, gh=dict(NULLGH)), row(4, 0), row(5, 0, gh={"issue_state": "closed", "pr_state": None, "tag": None}),
                      row(6, 0, gh={"issue_state": "open", "pr_state": None, "tag": None}), row(7, 0, gh={"issue_state": "Closed"}), row(8, 0, gh_state={"issue_state": "closed"}),
                      row(9, 0, gh=None, gh_state={"issue_state": "open"})])
        self.assertEqual(f["excluded_closed_stage0"], [5, 7, 8])
        for n in (1, 2, 3, 4): i = item(f, n); self.assertTrue(i.get("gh_not_read"), n); self.assertIn("github state not read", i["basis"], n)
        for n in (6, 9): i = item(f, n); self.assertFalse(i.get("gh_not_read")); self.assertNotIn("github state not read", i["basis"])
        self.assertEqual(sorted(i["row"] for i in f["items"]), [1, 2, 3, 4, 6, 9])
    def test_null_gh_rows_at_other_stages_not_dropped(self):
        f = run_feed([row(1, 2, gh=dict(NULLGH)), row(2, 8, gh=dict(NULLGH))])
        self.assertEqual(f["excluded_closed_stage0"], []); self.assertEqual(len(f["items"]), 2)
        for i in f["items"]: self.assertFalse(i.get("gh_not_read"))

class FeedStage7(unittest.TestCase):
    def test_stage7_groups_and_checked(self):
        f = run_feed([row(1, 7, gh=dict(NULLGH)), row(2, 7, gh=None), row(3, 7, gh={}), row(4, 7, gh={"issue_state": "open", "pr_state": None, "tag": None}),
                      row(5, 7, gh={"issue_state": "open", "pr_state": None, "tag": "v1.2"}), row(6, 7, gh={"issue_state": "open", "pr_state": "open", "tag": None})])
        s = f["stage7"]
        self.assertEqual(grp(s, "not_read")["rows"], [1, 2, 3]); self.assertEqual(grp(s, "candidate")["rows"], [4]); self.assertEqual(grp(s, "shipped")["rows"], [5]); self.assertEqual(grp(s, "followup")["rows"], [6])
        self.assertFalse(s["checked"]); self.assertEqual(s["total"], 6); self.assertEqual(sum(g["count"] for g in s["groups"]), 6)
        self.assertEqual([item(f, n)["s7"] for n in (1, 2, 3)], ["not_read"] * 3); self.assertTrue(item(f, 1)["gh_not_read"]); self.assertFalse(item(f, 4).get("gh_not_read"))
    def test_stage7_real_only_is_checked(self):
        f = run_feed([row(4, 7, gh={"issue_state": "open", "pr_state": None, "tag": None}), row(5, 7, gh={"issue_state": "closed", "pr_state": "merged", "tag": "v1.2"})])
        s = f["stage7"]; self.assertTrue(s["checked"]); self.assertEqual([g["id"] for g in s["groups"]], ["candidate", "shipped", "followup"])
        self.assertEqual(grp(s, "candidate")["rows"], [4]); self.assertEqual(grp(s, "shipped")["rows"], [5])
    def test_row_without_gh_key_is_unchecked_not_grouped(self):
        f = run_feed([row(1, 7), row(2, 7, gh={"tag": "v1"})])
        self.assertIsNone(item(f, 1)["s7"]); self.assertFalse(f["stage7"]["checked"]); self.assertEqual(sum(g["count"] for g in f["stage7"]["groups"]), 0)
if __name__ == "__main__": unittest.main()
