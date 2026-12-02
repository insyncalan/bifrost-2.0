"""Row 1893 AP1: a READ line relayed with a message id in front of it ('WO-M1-cap READ 7 aaaaaaaa APPROVE x') counts as a read; the same line from the row owner or the PR author does not.
Base = fixtures/ledger_guard.live-01-12-41a07ef8.py + ledger_guard_read_record_and_numbering.patch (the live state), then ledger_guard_wo_reads_1893.patch. The reads come from a temp replies log through the real wo_reads and the real stage7_check (no NATS, no GitHub, nothing written to the tower)."""
import importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); FIX = os.path.join(HERE, "fixtures", "ledger_guard.live-01-12-41a07ef8.py")
BASE = os.path.join(HERE, "ledger_guard_read_record_and_numbering.patch"); PATCH = os.path.join(HERE, "ledger_guard_wo_reads_1893.patch")
HEAD = "a" * 40; H8 = "a" * 8
LINE = "WO-M1-cap READ 7 %s APPROVE x" % H8
def row():
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 1]]}, pr_author="Author-y")
    return dict(row=1, stage=6, pr=7, owner="Owner-x", gh_state=g)
class Reads(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(FIX, c.f)
        for p in (BASE, PATCH): subprocess.run(["patch", "-p1", "-s"], cwd=c.tmp, stdin=open(p), check=True)
        sp = importlib.util.spec_from_file_location("ledger_guard_1893", c.f); c.m = importlib.util.module_from_spec(sp); sys.modules["ledger_guard_1893"] = c.m; sp.loader.exec_module(c.m)
        c.m.KEEPER_STATE = os.path.join(c.tmp, "keeper.json"); c.m.SENT_LOG = os.path.join(c.tmp, "replies.jsonl"); c.m.PR_COMMITS = os.path.join(c.tmp, "pc.json")
        json.dump({"reads": {"by_cid": {}}, "closed_prs": {}}, open(c.m.KEEPER_STATE, "w")); json.dump({}, open(c.m.PR_COMMITS, "w"))
    @classmethod
    def tearDownClass(c): sys.modules.pop("ledger_guard_1893", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def gate(self, sender):
        with open(self.m.SENT_LOG, "w") as f: f.write(json.dumps({"ts": 5, "from": sender, "text": LINE}) + "\n")
        old = row(); return self.m.stage7_check(old, dict(stage=7), by="x", now=1_800_000_000)[1]
    def test_a_relayed_read_counts_and_an_owner_or_author_read_does_not(self):
        self.assertEqual(self.gate("reviewer-b"), [], "relayed read by a reader counts 1")
        for who in ("Owner-x", "Author-y", "author-y"):
            miss = self.gate(who); self.assertTrue(any("none recorded" in m or "read" in m.lower() for m in miss), (who, miss))
if __name__ == "__main__": unittest.main()
