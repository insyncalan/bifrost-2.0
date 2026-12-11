"""Row 2322 (AP1, AP2): tools/junit_producer_cron.py picks the mirror folder and the repo of its dume fetch from the repo of the picked row.
The repo of a row is gh_state.repo: the bifrost name, the clark name, or absent (a clark row on the cron line, which passes --default-repo; a caller that passes none keeps the bifrost behaviour).
No network, no store, no gh: the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, H2, Args, Fake, row, writes_junit, q  # noqa: E402

BF, CK = "insyncalan/bifrost-2.0", "insyncalan/clark"
BF_DIR, CK_DIR = "insyncalan__bifrost-2.0.git", "insyncalan__clark.git"


def repo_row(pr, head, repo):
    r = row(pr, head)
    r["gh_state"]["repo"] = repo
    return r


class RepoMirror(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        for d in (BF_DIR, CK_DIR):
            os.makedirs(os.path.join(self.mirror, d))
        self.out = []

    def tick(self, rows, fake, apply=True, default_repo=None):
        a = Args(self.runs, self.mirror, apply, {k: BODY for k in rows})
        if default_repo:
            a.default_repo = default_repo
        return q.tick(a, rows, self.out.append, fake)

    def git_dirs(self, fake):
        return sorted({c[0][c[0].index("--git-dir") + 1] for c in fake.calls if "--git-dir" in c[0]})

    def fetches(self, fake):
        return [c[0] for c in fake.calls if c[0][0] == "dume"]

    def clones(self, fake):
        return [c[0][-2] for c in fake.calls if c[0][0] == "git" and "--upload-pack" in c[0] and c[0][-1] == H1]

    def test_each_row_uses_the_mirror_of_its_own_repo(self):
        bf = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": repo_row(5, H1, BF)}, bf), 0, self.out)
        self.assertEqual(self.git_dirs(bf), [os.path.join(self.mirror, BF_DIR)])
        self.assertEqual(self.clones(bf), ["file://" + os.path.join(self.mirror, BF_DIR)])
        self.assertEqual(self.fetches(bf), [["dume", "git", "fetch", "pull/5/head", "--sha", H1, "--repo", BF]])   # row 2324: a bifrost fetch names the full repo
        self.out.clear()
        ck = Fake(self.runs, gate=writes_junit(self.runs, "7", H2))
        self.assertEqual(self.tick({"2": repo_row(7, H2, CK)}, ck), 0, self.out)
        self.assertEqual(self.git_dirs(ck), [os.path.join(self.mirror, CK_DIR)])
        self.assertEqual([c[0][-2] for c in ck.calls if c[0][0] == "git" and "--upload-pack" in c[0] and c[0][-1] == H2][0], "file://" + os.path.join(self.mirror, CK_DIR))
        self.assertEqual(self.fetches(ck), [["dume", "git", "fetch", "pull/7/head", "--sha", H2, "--repo", "code"]])

    def test_a_clark_head_is_not_looked_for_in_the_bifrost_mirror(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "7", H2))
        self.assertEqual(self.tick({"2": repo_row(7, H2, CK)}, fake), 0, self.out)
        self.assertNotIn(os.path.join(self.mirror, BF_DIR), self.git_dirs(fake))
        self.assertFalse([x for x in self.out if "head not in the mirror" in x], self.out)

    def test_a_dry_tick_names_the_repo_it_would_fetch_from(self):
        fake = Fake(self.runs)
        self.assertEqual(self.tick({"2": repo_row(7, H2, CK)}, fake, apply=False), 0)
        self.assertEqual(fake.calls, [])
        self.assertTrue([x for x in self.out if x.startswith("dry: would fetch pull/7/head") and CK in x], self.out)

    def test_an_unknown_repo_is_skipped_and_the_next_row_is_taken(self):
        rows = {"1": repo_row(5, H1, "insyncalan/other"), "2": repo_row(7, H2, CK)}
        fake = Fake(self.runs, gate=writes_junit(self.runs, "7", H2))
        self.assertEqual(self.tick(rows, fake), 0, self.out)
        skipped = [x for x in self.out if x.startswith("NOT CHECKED: ticket 1:")]
        self.assertEqual(len(skipped), 1, self.out)
        self.assertIn("insyncalan/other", skipped[0])
        self.assertTrue((Path(self.runs) / "facts" / ("7-" + H2[:8]) / "junit.xml").is_file())
        self.assertFalse([c for c in fake.calls if "pull/5/head" in c[0]])      # nothing ran for the unknown row
        self.assertFalse((Path(self.runs) / "named" / "5.txt").exists())

    def test_an_unknown_repo_alone_runs_nothing_and_says_so(self):
        for bad in (["x"], 5, ""):
            self.out.clear()
            fake = Fake(self.runs)
            self.assertEqual(self.tick({"1": repo_row(5, H1, bad)}, fake), 0, self.out)      # like a refused row: printed, skipped, exit 0
            self.assertEqual(fake.calls, [])
            self.assertEqual(len([x for x in self.out if x.startswith("NOT CHECKED: ticket 1:")]), 1, self.out)

    def test_the_cron_line_makes_a_row_with_no_repo_a_clark_row(self):
        class A:
            state_dir, python, checkout, logs_dir, bodies, runs, mirror = "/s", "python3", "/c", None, "/s/bodies.json", None, None
        cron = [x for x in q.cron_line(A) if not x.startswith("#")][0]
        self.assertIn("--default-repo " + CK, cron)
        sink = []
        self.assertEqual(q.main(["--state-dir", "/s", "--print-cron", "--default-repo", CK], out=sink.append), 0)      # the option exists; the producer's default is clark
        self.assertEqual(q.main(["--state-dir", "/s", "--print-cron", "--default-repo", "insyncalan/other"], out=sink.append), 2)
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": row(5, H1)}, fake, default_repo=CK), 0, self.out)
        self.assertEqual(self.git_dirs(fake), [os.path.join(self.mirror, CK_DIR)])
        self.assertEqual(self.fetches(fake), [["dume", "git", "fetch", "pull/5/head", "--sha", H1, "--repo", "code"]])

    def test_a_caller_with_no_default_repo_keeps_the_old_bifrost_behaviour(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": row(5, H1)}, fake), 0, self.out)
        self.assertEqual(self.git_dirs(fake), [os.path.join(self.mirror, BF_DIR)])
        self.assertEqual(self.fetches(fake), [["dume", "git", "fetch", "pull/5/head", "--sha", H1, "--repo", BF]])


if __name__ == "__main__":
    unittest.main()
