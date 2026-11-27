"""27-11: Dum-E read answers carry the facts the P8 Mergify-green rule needs: pr rows have `user` (author login) and `merged_by` (merger login), commit.get has `tree`.
GitHub's LIST pulls endpoint has no merged_by (only the single-PR GET has it): in pr.list rows merged_by is None = not read. Logins only, never an email.
Real consumer, fake transport only: no GitHub, no network. CI runs only engine/tests, so this imports the tower code by path.
Run: cd engine && python3 -m unittest tests.test_dume_read_fields_27_11"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tower"))
import dume_queue as Q  # noqa: E402
import dume_consumer as C  # noqa: E402

CODE = Q.REPOS["code"]
SHA = "3a41155846fe1ac2ebdf4aacbedb915fa81c09b9"
TREE = "03dd0c2bd542216194be5d16ec170e3122d90184"
EMAIL = "someone@example.com"


def gh_pr(merged_by=True):
    x = {"number": 2504, "title": "t", "state": "closed", "draft": False, "body": "b", "head": {"sha": "b" * 40, "ref": "x"}, "base": {"ref": "main"},
         "user": {"login": "owner-account", "email": EMAIL}, "merged_at": "2026-11-27T08:14:45Z", "merge_commit_sha": SHA, "merged": True, "labels": []}
    if merged_by:
        x["merged_by"] = {"login": "mergify[bot]", "email": EMAIL}
    return x


class Gh:
    def __init__(self, routes): self.routes, self.calls = routes, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        for k, v in self.routes.items():
            if path.startswith(k): return 200, v
        raise AssertionError(path)


def run(op, target, payload, routes):
    return C.execute(Q.request(op, "code", target, payload, "jarvis", "t"), False, Gh(routes))


class T(unittest.TestCase):
    def test_1_pr_row_has_the_author_and_the_merger_login(self):
        r = C.pr_row(gh_pr())
        self.assertEqual((r["user"], r["merged_by"]), ("owner-account", "mergify[bot]"))
        d = run("pr.get", "2504", {}, {"repos/%s/pulls/2504" % CODE: gh_pr()})["detail"]["pr"]
        self.assertEqual((d["user"], d["merged_by"]), ("owner-account", "mergify[bot]"))

    def test_2_a_list_shaped_answer_has_no_merged_by_so_it_is_none(self):
        r = C.pr_row(gh_pr(merged_by=False))
        self.assertEqual((r["user"], r["merged_by"]), ("owner-account", None))
        rows = run("pr.list", "", {"state": "all"}, {"repos/%s/pulls?" % CODE: [gh_pr(merged_by=False)]})["detail"]["prs"]
        self.assertEqual((rows[0]["user"], rows[0]["merged_by"]), ("owner-account", None))

    def test_3_commit_get_carries_the_tree_sha(self):
        x = {"sha": SHA, "commit": {"tree": {"sha": TREE}, "author": {"date": "d"}, "committer": {"date": "d"}, "message": "m"}, "parents": [{"sha": "a" * 40}], "author": {"login": "u"}}
        d = run("commit.get", "", {"ref": SHA}, {"repos/%s/commits/" % CODE: x})["detail"]
        self.assertEqual(d["tree"], TREE)
        del x["commit"]["tree"]
        self.assertIsNone(run("commit.get", "", {"ref": SHA}, {"repos/%s/commits/" % CODE: x})["detail"]["tree"])

    def test_4_no_email_in_any_answer(self):
        x = {"sha": SHA, "commit": {"tree": {"sha": TREE}, "author": {"date": "d", "email": EMAIL}, "committer": {"date": "d", "email": EMAIL}, "message": "m"}, "parents": [], "author": {"login": "u", "email": EMAIL}}
        for text in (json.dumps(C.pr_row(gh_pr())), json.dumps(run("commit.get", "", {"ref": SHA}, {"repos/%s/commits/" % CODE: x})["detail"]),
                     json.dumps(run("pr.get", "2504", {}, {"repos/%s/pulls/2504" % CODE: gh_pr()})["detail"]["pr"])):
            self.assertNotIn(EMAIL, text)


if __name__ == "__main__":
    unittest.main()
