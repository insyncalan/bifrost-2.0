"""tools/replay_p7_d1_raw.py: replay merge_path.engine_events on RAW Dum-E replies (pr.get of the merge-queue draft, commit.get of the draft and of the merge commit, commit.checks of the draft) plus trees.json.
The fixtures here are built in a temp dir in the shape of the real replies (clark#2507 / #2510, 27-11). A value the raw files do not carry is NOT CHECKED and its event is not built.
Run: cd engine && python3 -m unittest tests.test_p7_d1_raw"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "..", "tools", "replay_p7_d1_raw.py")
DRAFT, MERGE, PRHEAD, BASE = "c" * 40, "3" * 40, "0" * 40, "b" * 40
TREE = "9" * 40
NC = "NOT CHECKED"


def reply(op, detail, target=""):
    return {"key": "k", "op": op, "repo": "insyncalan/clark", "target": target, "status": "done", "detail": detail}


def commit(sha, msg, parents):
    return reply("commit.get", {"ref": sha[:8], "sha": sha, "author": "mergify[bot]", "message": msg, "parents": parents})


def checks(sha, conclusion="success", status="completed", n=1):
    run = {"name": "Tests passed", "status": status, "conclusion": conclusion, "details_url": "https://github.com/insyncalan/clark/actions/runs/1/job/140414510208"}
    return reply("commit.checks", {"sha": sha, "complete": True, "check_total": 2, "all_completed": True,
                                   "check_runs": [run] * n + [{"name": "Scan", "status": "completed", "conclusion": "failure", "details_url": "x"}]})


def build(d, conclusion="success", status="completed", draft_head=DRAFT, tree_draft=TREE, tree_merge=TREE, n_checks=1, damage=None):
    files = {
        "pr_get_2510.out": reply("pr.get", {"pr": {"number": 2510, "title": "merge queue: merged #2507: x", "draft": True, "head_sha": draft_head}}, "2510"),
        "commit_get_%s.out" % DRAFT[:8]: commit(DRAFT, "Merge of PR 2507", [BASE, PRHEAD]),
        "commit_get_%s.out" % MERGE[:8]: commit(MERGE, "Merge pull request #2507 from o/b", [BASE, PRHEAD]),
        "commit_checks_%s.out" % DRAFT[:8]: checks(DRAFT, conclusion, status, n_checks),
    }
    trees = {DRAFT: tree_draft, MERGE[:8]: tree_merge}
    trees = {k: v for k, v in trees.items() if v}
    for name, obj in files.items():
        with open(os.path.join(d, name), "w") as f:
            f.write((damage[name] if damage and name in damage else json.dumps(obj)) + "\n")
    with open(os.path.join(d, "trees.json"), "w") as f:
        json.dump({"source": "test", "trees": trees}, f)


def run(d):
    p = subprocess.run([sys.executable, "-I", SCRIPT, d], capture_output=True, text=True)
    return p.returncode, [json.loads(x) for x in p.stdout.splitlines()], p.stderr


class Raw(unittest.TestCase):
    def test_green_draft_same_tree_is_inside_the_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            build(d)
            rc, rows, _ = run(d)
        self.assertEqual(rc, 0)
        self.assertEqual(rows, [{"pr": "2507", "merge_sha": MERGE, "tree": TREE, "tested_sha": DRAFT, "outside_pipeline": False, "sha_mismatch": False}])

    def test_check_run_not_success_is_flagged(self):
        for conclusion, status in (("failure", "completed"), ("cancelled", "completed"), ("success", "in_progress")):
            with tempfile.TemporaryDirectory() as d:
                build(d, conclusion, status)
                _, rows, _ = run(d)
            self.assertEqual([(r["tested_sha"], r["outside_pipeline"], r["sha_mismatch"]) for r in rows], [(None, True, True)], (conclusion, status))

    def test_different_tree_is_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            build(d, tree_merge="8" * 40)
            _, rows, _ = run(d)
        self.assertEqual([(r["tested_sha"], r["outside_pipeline"], r["sha_mismatch"]) for r in rows], [(None, True, True)])

    def test_draft_head_that_differs_between_files_is_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            build(d, draft_head="d" * 40)
            _, rows, _ = run(d)
        self.assertEqual(rows[0]["pr"], "2507")
        self.assertEqual([rows[0][k] for k in ("tested_sha", "outside_pipeline", "sha_mismatch")], [NC] * 3)

    def test_missing_tree_is_not_checked_and_never_invented(self):
        for kw in ({"tree_draft": None}, {"tree_merge": None}):
            with tempfile.TemporaryDirectory() as d:
                build(d, **kw)
                _, rows, _ = run(d)
            self.assertEqual(len(rows), 1)
            self.assertEqual([rows[0][k] for k in ("tested_sha", "outside_pipeline", "sha_mismatch")], [NC] * 3, kw)
            self.assertIn("tree", rows[0]["reason"])

    def test_two_tests_passed_entries_is_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            build(d, n_checks=2)
            _, rows, _ = run(d)
        self.assertEqual(rows[0]["tested_sha"], NC)

    def test_malformed_line_is_not_checked_not_a_crash(self):
        for name in ("commit_checks_%s.out" % DRAFT[:8], "commit_get_%s.out" % MERGE[:8], "pr_get_2510.out"):
            with tempfile.TemporaryDirectory() as d:
                build(d, damage={name: "{not json"})
                rc, rows, _ = run(d)
            self.assertEqual(rc, 0, name)
            self.assertTrue(rows and all(r["tested_sha"] == NC for r in rows), name)
            self.assertTrue(all("reason" in r for r in rows))

    def test_no_argument_fails(self):
        self.assertNotEqual(subprocess.run([sys.executable, "-I", SCRIPT], capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
