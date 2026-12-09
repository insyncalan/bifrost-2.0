"""Row 2291: tools/merged_gh_state.py takes ONE repo per run: --repo (default insyncalan/bifrost-2.0, so the cron behaves as before; the other known repo is insyncalan/clark).
The Dum-E client of the checks read, the repo test of the PR record and the repo test of an existing gh_state use that repo; gh_facts.CHECK_NAMES maps the clark check names
('Tests passed', 'Scan', the names the clark CI really has on a merged head, read 09-12 from head 99e3b187 of PR 2751) so merged_to_5._row_gate finds both.
Fake bucket under the real KVLedger and the tower-ref guard, a stub reader and a stub Dum-E client; no live Dum-E, no live KV, no GitHub."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import gh_facts  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import HEAD, MSHA, feed_of, rec  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402

BIFROST, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
CLARK_RUNS = [["Tests passed", "success", 1], ["Scan", "success", 2]]
ROW = dict(row=1, stage=2, pr=7, title="t", owner="o", stage_numbering=2)


def clark_rec(**k):
    return rec(repo=CLARK, checks=None, **k)


def stub_reader(runs=CLARK_RUNS):
    seen = []

    def read(head):
        seen.append(head)
        return ([list(r) for r in runs], None) if runs is not None else (None, "no checks")
    read.seen = seen
    return read


def run_tool(prs, repo, apply=False, reader=None):
    k = fk.kvl({"1": dict(ROW)})
    feed, _wf = m5.feed_to_prs(feed_of(prs))
    lines, nc, w = mg.run(k, {"1": k.bucket.row("1")}, feed, apply=apply, reader=reader or stub_reader(), repo=repo)
    return k, lines, nc, w


class Client:
    """a stub of gfc.DumeClient: records the repo it was made with and answers a clark-shaped merged head"""
    made = []

    def __init__(self, repo):
        Client.made.append(repo)

    def checks(self, sha):
        return {"status": "done", "detail": {"sha": sha, "check_total": 3, "complete": True, "statuses": [], "status_total": 0, "statuses_complete": True,
                                            "check_runs": [{"name": "Plan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-09T04:00:00Z"},
                                                           {"name": "Tests passed", "status": "completed", "conclusion": "success", "completed_at": "2026-12-09T04:00:10Z"},
                                                           {"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-09T04:00:20Z"}]}}


class Repo2291(unittest.TestCase):
    def test_the_repo_option_reaches_the_dume_client_and_defaults_to_bifrost(self):
        import gh_facts_collect as gfc
        real = gfc.DumeClient
        gfc.DumeClient = Client
        try:
            Client.made.clear()
            mg.dume_checks_reader(repo=CLARK)(HEAD)
            mg.dume_checks_reader()(HEAD)
            mg.dume_checks_reader(repo=BIFROST)(HEAD)
        finally:
            gfc.DumeClient = real
        self.assertEqual(Client.made, [CLARK, BIFROST, BIFROST])      # 2 repos tested, the default is bifrost, 0 reads with the wrong repo
        got = []
        real_reader = mg.dume_checks_reader
        mg.dume_checks_reader = lambda client=None, repo=mg.REPO: got.append(repo) or stub_reader()
        try:
            for argv, want in ((["--repo", CLARK], CLARK), ([], BIFROST)):
                k = fk.kvl({"1": dict(ROW)})
                with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                    import json
                    json.dump(feed_of({"7": clark_rec(pr=7)}), f)
                try:
                    mg.main(["--kv", "--prs", f.name] + argv, opener=lambda name, k=k: k)
                finally:
                    os.unlink(f.name)
                self.assertEqual(got[-1], want)
        finally:
            mg.dume_checks_reader = real_reader

    def test_a_clark_row_is_written_with_repo_clark_and_refused_with_bifrost(self):
        k, lines, nc, w = run_tool({"7": clark_rec(pr=7)}, CLARK, apply=True)
        self.assertEqual((w, nc), (1, 0), lines)
        g = k.bucket.row("1")["gh_state"]
        self.assertEqual((g["pr"], g["head_sha"], g["merge_sha"]), (7, HEAD, MSHA))
        self.assertEqual([r[0] for r in g["checks"]["runs"]], ["Tests passed", "Scan"])
        self.assertNotIn("repo", g)      # the writer keeps the clark default: no repo key
        k2, lines2, nc2, w2 = run_tool({"7": clark_rec(pr=7)}, BIFROST, apply=True)
        self.assertEqual((w2, nc2), (0, 1))
        self.assertIn("the repo of PR 7 is %r, not %s" % (CLARK, BIFROST), lines2[0])      # both repo names in the line
        self.assertNotIn("gh_state", k2.bucket.row("1"))
        k3, lines3, nc3, w3 = run_tool({"7": rec(pr=7)}, CLARK, apply=True)      # a bifrost PR record in a clark run
        self.assertEqual((w3, nc3), (0, 1))
        self.assertIn("is %r, not %s" % (BIFROST, CLARK), lines3[0])

    def test_clark_check_names_map_to_tests_passed_and_scan(self):
        table = gh_facts.CHECK_NAMES[CLARK]
        self.assertEqual((table["Tests passed"], table["Scan"]), ("Tests passed", "Scan"))      # 2 names mapped
        self.assertEqual(gh_facts.CHECK_NAMES[BIFROST], {"engine": "Bifrost CI"})      # bifrost unchanged

        class C(Client):
            def checks(self, sha):
                r = Client.checks(self, sha)
                if self.drop:
                    r["detail"]["check_runs"] = [x for x in r["detail"]["check_runs"] if x["name"] != "Scan"]
                    r["detail"]["check_total"] = len(r["detail"]["check_runs"])
                return r
        for drop, want_gate in ((False, None), (True, "no Scan run recorded on the row head")):
            C.drop = drop
            runs, why = mg.dume_checks_reader(C(CLARK), repo=CLARK)(HEAD)
            self.assertIsNone(why)
            gate = m5._row_gate({"checks": {"runs": [r + [HEAD] for r in runs]}}, HEAD)
            if want_gate is None:
                self.assertIsNone(gate)      # 1 success head: 0 gate failures
            else:
                self.assertIn(want_gate, gate)      # 1 failing head

    def test_an_unknown_repo_is_refused_before_any_read(self):
        calls = []
        real = mg.dume_checks_reader
        mg.dume_checks_reader = lambda client=None, repo=None: calls.append(repo) or stub_reader()
        try:
            for bad in ("insyncalan/other", "", "clark"):
                k = fk.kvl({"1": dict(ROW)})
                with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                    import json
                    json.dump(feed_of({"7": clark_rec(pr=7)}), f)
                try:
                    out = []
                    import io
                    import contextlib
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                        rc = mg.main(["--kv", "--prs", f.name, "--repo", bad], opener=lambda name, k=k: k)
                finally:
                    os.unlink(f.name)
                self.assertEqual(rc, 2, bad)
                self.assertIn(repr(bad) if bad else "--repo", buf.getvalue())      # the line names the value
                self.assertEqual(k.bucket.updates, [])
        finally:
            mg.dume_checks_reader = real
        self.assertEqual(calls, [])      # 0 reads, the reader was never made


if __name__ == "__main__":
    unittest.main()
