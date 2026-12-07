"""Row 2176: gh_facts_collect trusts the PR reply, not the flag: wrong-repo PR, PR number, strict title, same-head file (stub client, no GitHub)."""
import copy
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import gh_facts_collect as c  # noqa: E402
from test_gh_facts import PR, H  # noqa: E402
from test_gh_facts_collect import Fake, run, at  # noqa: E402

BF = "insyncalan/bifrost-2.0"
CL = "insyncalan/clark"
ROWS = {"12": {"stage": 3, "stage_numbering": 2, "pr": 5}}


def pr_reply(number=5, title="Row 12 x", base=CL):
    r = copy.deepcopy(PR)
    p = r["detail"]["pr"]
    p.update({"number": number, "title": title, "merged": False, "merged_at": None, "merge_commit_sha": None})
    if base is None:
        p.pop("base")
    else:
        p["base"] = {"repo": {"full_name": base}}
    return r


class Defect2176(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def go(self, reply, repo="code", prs="5", **kw):
        args = ["--prs", prs, "--out-dir", self.d, "--write"] + (["--repo", repo] if repo else [])
        return run(args, Fake(pr=reply), rows=ROWS, **kw)

    def test_a_pr_of_the_wrong_repo_is_refused_in_both_directions(self):
        rc, lines = self.go(pr_reply(base=BF), repo="code")          # a bifrost PR read with the clark flag
        self.assertEqual(rc, 1)
        self.assertIn("NOT CHECKED", lines[0])
        rc2, lines2 = self.go(pr_reply(base=CL), repo=BF)            # a clark PR read with the bifrost flag
        self.assertEqual(rc2, 1)
        self.assertIn("NOT CHECKED", lines2[0])
        self.assertEqual(os.listdir(self.d), [])                     # 2 refusals, 0 files written
        rc3, _ = self.go(pr_reply(base=BF), repo=BF)                 # the right pairing is written, repo from the reply
        self.assertEqual(rc3, 0)
        f = json.load(open(os.path.join(self.d, os.listdir(self.d)[0])))["12"]
        self.assertEqual((f["repo"], f["gh_state"]["repo"]), (BF, BF))

    def test_repo_flag_is_required(self):
        with self.assertRaises(SystemExit) as cm:
            c.main(["--prs", "5", "--out-dir", self.d], client=Fake(pr=pr_reply()), rows=lambda: ROWS)
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(os.listdir(self.d), [])

    def test_a_pr_number_mismatch_is_not_checked(self):
        rc, lines = self.go(pr_reply(number=99, title="Row 12.5 follow up"))
        self.assertEqual(rc, 1)
        self.assertIn("NOT CHECKED", lines[0])
        rc, lines = self.go(pr_reply(number=99))                     # the title alone is fine: only the number is wrong
        self.assertEqual(rc, 1)
        self.assertIn("NOT CHECKED", lines[0])
        self.assertEqual(os.listdir(self.d), [])

    def test_the_title_must_be_exactly_row_n(self):
        for t in ("Row 12.5", "Row 12-fix", "Row 12\n", "Row 012", "Row 120", "Row 12.5 follow up"):
            rc, lines = self.go(pr_reply(title=t))
            self.assertEqual(rc, 1, t)
            self.assertIn("NOT CHECKED", lines[0], t)
        self.assertEqual(os.listdir(self.d), [])
        for t in ("Row 12", "Row 12 x", "Row 12: x"):
            rc, _ = self.go(pr_reply(title=t))
            self.assertEqual(rc, 0, t)
            for x in os.listdir(self.d):
                os.unlink(os.path.join(self.d, x))

    def test_the_same_head_file_is_read_before_overwrite(self):
        rc, _ = self.go(pr_reply(), now=at(10))
        self.assertEqual(rc, 0)
        name = os.listdir(self.d)[0]
        p = os.path.join(self.d, name)
        before = open(p).read()
        rc, lines = self.go(pr_reply(), now=at(9))                   # same head, existing read_at LATER: refused
        self.assertEqual(rc, 1)
        self.assertIn("REFUSED", lines[0])
        rc, lines = self.go(pr_reply(), now=at(10))                  # same head, equal read_at: refused
        self.assertEqual(rc, 1)
        self.assertEqual(open(p).read(), before)
        open(p, "w").write("not json")                               # same head, unreadable: refused, not overwritten
        rc, lines = self.go(pr_reply(), now=at(11))
        self.assertEqual(rc, 1)
        self.assertEqual(open(p).read(), "not json")
        os.unlink(p)
        self.go(pr_reply(), now=at(10))
        rc, _ = self.go(pr_reply(), now=at(11))                      # same head, older existing read_at: written
        self.assertEqual(rc, 0)

    def test_a_valid_pr_is_still_collected(self):
        rc, lines = self.go(pr_reply())
        self.assertEqual(rc, 0)
        self.assertEqual(os.listdir(self.d), ["12-%s.json" % H[:8]])
        f = json.load(open(os.path.join(self.d, os.listdir(self.d)[0])))["12"]
        self.assertEqual((f["pr"], f["repo"]), (5, CL))


if __name__ == "__main__":
    unittest.main()
