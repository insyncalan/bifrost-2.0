"""Row 2393: a RESUMED row whose branch row-N already exists at a head that is an ancestor of the entry head (main) with 0 commits ahead is adopted (row 2360 rule, behind_reader),
no ref is created, moved or deleted by pickup; a branch with commits not on main is skipped with those commits listed; a reader failure is logged with its reason.
Live 18-12 11:00: rows 1612 and 1626 were skipped "its descent from main was not read" because the resume conflict path did not pass behind_reader. Fakes only: no network, no git."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402

MAIN, OTHER = "b" * 40, "c" * 40
REPO = "insyncalan/bifrost-2.0"


def run_resume(behind=None, ahead=None, with_behind=True):
    log, moves = [], []

    def client(op, payload, key, repo="DEFAULT"):
        log.append((op, payload["ref"]))
        return {"status": "conflict", "detail": {"err": "refs/heads/row-10 exists"}}

    def commit_reader(repo, ref):
        return {"status": "done", "detail": {"sha": OTHER if ref.startswith("row-") else ref}}

    def decide(rows, tickets_, hd, pickup, dt, apply=False, limit=None, stopped=(), failed=()):
        return [{"ticket": t, "stage": 2, "action": "resume", "head": MAIN, "check": {"ok": True}} for t in tickets_]
    data = {"repos": {"10": REPO}, "heads": {REPO: MAIN}}
    mover = lambda *a, **k: moves.append(a) or {"frm": 1, "to": 2, "applied": True, "rev": 5}      # noqa: E731
    kw = {"behind_reader": behind} if with_behind else {}
    if ahead:
        kw["ahead_reader"] = ahead
    with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: data.get(key)):
        with mock.patch.object(pickup_path.log, "warning") as warn:
            out = pickup_path.kv_run({"10": {"stage": 2}}, [], ["10"], MAIN, "q (18-12-2026 11:00)", {}, apply=True, mover=mover, client=client,
                                     commit_reader=commit_reader, ancestor_reader=lambda *a: None, **kw)
    return out, log, moves, [c.args for c in warn.call_args_list]


class AncestorBranch(unittest.TestCase):
    def test_pickup_reads_descent_before_skip(self):      # AP1
        asked = []

        def behind(repo, bhead, bh):
            asked.append((repo, bhead, bh))
            return True
        out, log, moves, _ = run_resume(behind=behind)
        self.assertEqual(asked, [(REPO, OTHER, MAIN)])      # 1 read, on the resume conflict path
        self.assertNotIn("skipped", out["rows"][0])

    def test_ancestor_branch_adopted_not_moved(self):      # AP2
        out, log, moves, _ = run_resume(behind=lambda *a: True)
        r = out["rows"][0]
        self.assertEqual(r.get("branch"), "row-10", r)
        self.assertEqual(log, [("git.ref.create", "refs/heads/row-10")])      # the one existing order; no delete, no update, no second create
        self.assertEqual(moves, [])
        self.assertIn("adopted", r.get("note", ""), r)      # the logged reason

    def test_branch_with_commits_skipped_and_listed(self):      # AP3
        out, log, moves, _ = run_resume(behind=lambda *a: False, ahead=lambda repo, bhead, bh: ["1" * 40, "2" * 40])
        r = out["rows"][0]
        self.assertEqual(r["action"], "skip")
        self.assertIn("it holds a commit main lacks", r["skipped"])
        self.assertIn("1" * 8, r["skipped"])
        self.assertIn("2" * 8, r["skipped"])

    def test_unmerged_branch_never_deleted(self):      # AP4
        out, log, moves, _ = run_resume(behind=lambda *a: False)
        self.assertEqual([op for op, _ in log], ["git.ref.create"])
        self.assertTrue(all(op not in ("git.ref.delete", "git.ref.update") for op, _ in log))
        self.assertEqual(moves, [])

    def test_reader_failure_logged_with_reason(self):
        def boom(repo, bhead, bh):
            raise OSError("git missing")
        out, log, moves, warns = run_resume(behind=boom)
        r = out["rows"][0]
        self.assertEqual(r["action"], "skip")
        self.assertIn("OSError", r["skipped"])
        self.assertIn("git missing", r["skipped"])

    def test_adopted_ancestor_gets_main_merged_in(self):
        out, log, moves, _ = run_resume(behind=lambda *a: True)
        r = out["rows"][0]
        self.assertEqual(r.get("branch"), "row-10")      # the builder starts from this branch with main merged in; pickup moves no ref
        self.assertEqual([op for op, _ in log], ["git.ref.create"])
        self.assertIn("merge", r.get("note", ""), r)


if __name__ == "__main__":
    unittest.main()
