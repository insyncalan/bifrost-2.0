"""Row 2324 (AP1-AP3): tools/junit_producer_cron.py fetches the head of a bifrost row with the FULL repo name.
Dum-E refuses the short word `--repo bifrost` ("repo 'bifrost' not allowed") and takes `--repo insyncalan/bifrost-2.0` (dume_queue.READ_ONLY_REPOS);
without a --repo it used its default (clark), so a bifrost head never reached ~/wo/mirror/insyncalan__bifrost-2.0.git.
No network, no store, no gh: the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer and test_g11_junit_producer_repo_mirror)."""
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


class FetchRepo(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        for d in (BF_DIR, CK_DIR):
            os.makedirs(os.path.join(self.mirror, d))
        self.out = []

    def tick(self, rows, fake):
        a = Args(self.runs, self.mirror, True, {k: BODY for k in rows})
        return q.tick(a, rows, self.out.append, fake)

    def fetches(self, fake):
        return [c[0] for c in fake.calls if c[0][0] == "dume"]

    def test_a_bifrost_row_fetches_with_the_full_bifrost_repo_name(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick({"1": repo_row(5, H1, BF)}, fake), 0, self.out)
        got = self.fetches(fake)
        self.assertEqual(got, [["dume", "git", "fetch", "pull/5/head", "--sha", H1, "--repo", "insyncalan/bifrost-2.0"]])
        self.assertNotIn("bifrost", got[0][-1].split("/"), "never the short word, Dum-E refuses it")

    def test_a_clark_row_still_fetches_with_repo_code(self):
        fake = Fake(self.runs, gate=writes_junit(self.runs, "7", H2))
        self.assertEqual(self.tick({"2": repo_row(7, H2, CK)}, fake), 0, self.out)
        self.assertEqual(self.fetches(fake), [["dume", "git", "fetch", "pull/7/head", "--sha", H2, "--repo", "code"]])

    def test_a_failed_fetch_still_says_not_in_mirror(self):
        bad = Fake(self.runs, fetch_rc=1)
        self.assertEqual(self.tick({"1": repo_row(5, H1, BF)}, bad), 2)
        said = [x for x in self.out if x.startswith("NOT CHECKED: head not in the mirror")]
        self.assertEqual(said, ["NOT CHECKED: head not in the mirror (ticket 1)"], self.out)
        self.assertEqual(len(self.fetches(bad)), 1)


if __name__ == "__main__":
    unittest.main()
