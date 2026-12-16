"""Row 2171 (Bifrost 2.0 defect): pickup resume orders git.ref.create with an entry_head nobody checked in the target repo; a conflict repeats every tick; no default repo.
AP1 resume checks entry_head in the TARGET repo through the injected commit reader (commit.get), else one NOT CHECKED line naming repo and sha and no order.
AP2 a conflict on resume: the branch head equals entry_head, or descends from main of the repo (injected ancestor reader), is adopted; otherwise one NOT CHECKED line and a stuck-rows line.
AP3 no --repos input is NOT CHECKED, no order (no default repo). AP5 a valid entry_head still resumes.
AP4 (gh_facts_collect default repo) moved to row 2176 by the PM ruling (Romanoff 07-12 02:37): not built here.
Stubs only: the decision (kv_decide) is stubbed as in test_pickup_path_repo_sha; Dum-E, the readers and the mover are recording fakes. Nothing real is called."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402

BIFROST, MAIN = "insyncalan/bifrost-2.0", "b" * 40
CLARK_SHA, GOOD_SHA = "ca3ce0d0" + "0" * 32, "a" * 40
BRANCH_HEAD = "d" * 40
QUOTE = "pick up (07-12-2026 10:00)"
DATA = {"repos": {"7": BIFROST, "8": BIFROST}, "heads": {BIFROST: MAIN}}


class Fake:
    def __init__(self, order_answer=None, known=(), branch_head=None, descends=None):
        self.log, self.order_answer, self.known, self.branch_head, self.descends = [], order_answer or {"status": "done"}, set(known), branch_head, descends

    def client(self, op, payload, key, repo="DEFAULT"):
        self.log.append(("order", op, repo, payload["ref"], payload["sha"]))
        return self.order_answer

    def commit_reader(self, repo, ref):
        self.log.append(("read", repo, ref))
        if ref in self.known:
            return {"status": "done", "detail": {"sha": ref}}
        if ref.startswith("row-") and self.branch_head:
            return {"status": "done", "detail": {"sha": self.branch_head}}
        return {"status": "failed", "detail": {"err": "HTTP 422 No commit found for SHA: " + ref}}

    def ancestor_reader(self, repo, base, head):
        self.log.append(("ancestor", repo, base, head))
        return self.descends

    def orders(self):
        return [e for e in self.log if e[0] == "order"]


def run(fake, head=CLARK_SHA, data=DATA, tickets=("7",), readers=True):
    def decide(rows, tickets_, hd, pickup, dt, apply=False, limit=None, stopped=(), failed=()):
        return [{"ticket": t, "stage": 2, "action": "resume", "head": head, "resumed": "branch order only"} for t in tickets_]
    kw = {"commit_reader": fake.commit_reader, "ancestor_reader": fake.ancestor_reader} if readers else {}
    with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: (data or {}).get(key)):
        return pickup_path.kv_run({t: {"stage": 2} for t in tickets}, [], list(tickets), MAIN, QUOTE, {}, apply=True, mover=None, client=fake.client, **kw)


class Defect2171(unittest.TestCase):
    def test_resume_checks_entry_head_in_the_target_repo(self):      # AP1
        f = Fake()      # the foreign (clark) sha is not a commit of bifrost-2.0
        out = run(f)
        r = out["rows"][0]
        self.assertEqual(f.orders(), [])
        self.assertEqual(f.log[0], ("read", BIFROST, CLARK_SHA))
        self.assertEqual(r["action"], "skip")
        self.assertTrue(r["skipped"].startswith("NOT CHECKED:"))
        self.assertIn(BIFROST, r["skipped"])
        self.assertIn(CLARK_SHA, r["skipped"])
        self.assertEqual(len(out["skipped"]), 1)
        self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_a_conflict_on_resume_is_adopted_when_the_branch_head_is_the_entry_head(self):      # AP2 adopt (equals entry_head)
        f = Fake({"status": "conflict", "detail": {"err": "refs/heads/row-7 exists"}}, known=[GOOD_SHA], branch_head=GOOD_SHA)
        r = run(f, head=GOOD_SHA)["rows"][0]
        self.assertEqual(r["branch"], "row-7")
        self.assertNotIn("skipped", r)
        self.assertNotIn("NOT DONE", r.get("note", ""))

    def test_a_conflict_on_resume_is_adopted_when_the_branch_descends_from_main(self):      # AP2 adopt (descendant of main)
        f = Fake({"status": "conflict"}, known=[GOOD_SHA], branch_head=BRANCH_HEAD, descends=True)
        out = run(f, head=GOOD_SHA)
        self.assertEqual(out["rows"][0]["branch"], "row-7")
        self.assertIn(("ancestor", BIFROST, MAIN, BRANCH_HEAD), f.log)
        self.assertEqual(out.get("stuck_lines", []), [])

    def test_a_resume_conflict_is_adopted_or_listed_once(self):      # AP2 stuck: not adopted, one NOT CHECKED line per row, one stuck-rows line, exit 2
        for descends in (False, None):
            f = Fake({"status": "conflict"}, known=[GOOD_SHA], branch_head=BRANCH_HEAD, descends=descends)
            out = run(f, head=GOOD_SHA, tickets=("7", "8"))
            r7, r8 = out["rows"]
            for r in (r7, r8):
                self.assertTrue(r["skipped"].startswith("NOT CHECKED:"))
                self.assertNotIn("branch", r)
                self.assertEqual(r["skipped"].count("NOT CHECKED"), 1)
            self.assertEqual(len(out["skipped"]), 2)
            self.assertEqual(out["stuck_lines"], ["stuck rows: 7, 8"])
            self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_no_repos_means_not_checked_no_default_repo(self):      # AP3
        f = Fake(known=[GOOD_SHA])
        out = run(f, head=GOOD_SHA, data={}, readers=False)
        r = out["rows"][0]
        self.assertEqual(f.orders(), [])
        self.assertTrue(r["skipped"].startswith("NOT CHECKED:"))
        self.assertIn("repos", r["skipped"])
        self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_a_valid_entry_head_still_resumes_2171(self):      # AP5
        f = Fake(known=[GOOD_SHA])
        out = run(f, head=GOOD_SHA)
        self.assertEqual(f.orders(), [("order", "git.ref.create", BIFROST, "refs/heads/row-7", GOOD_SHA)])
        self.assertEqual(out["rows"][0]["branch"], "row-7")
        self.assertEqual(out["rows"][0]["action"], "resume")
        self.assertEqual(pickup_path.kv_exit(out), 0)


    def main_kv_kwargs(self, apply):      # main_kv with every outside call stubbed: what run_kv is handed
        from types import SimpleNamespace
        from bifrost import kv_ledger
        a = pickup_path.argparse.Namespace(db=None, submit=False, controls=None, apply=apply, head=MAIN, quote=QUOTE, actor="relay", when=None, tickets=["7"], repo=".", **{k: None for k in pickup_path.INPUTS})
        rd, anc, seen = (lambda repo, ref: None), None, {}
        with mock.patch.object(kv_ledger, "open_live", lambda by=None, stage_sender=None: SimpleNamespace(close=lambda: None)), \
                mock.patch("ready_fix_tick.load_dume", lambda: (lambda *a, **k: {"status": "done"})), \
                mock.patch.object(pickup_path.ctl_mod, "pause_view", lambda ctl, name: ("run", [])), \
                mock.patch.object(pickup_path, "_dume_client", lambda: "client"), \
                mock.patch.object(pickup_path, "_dume_readers", lambda: (rd, anc)), \
                mock.patch.object(pickup_path, "run_kv", lambda *args, **kw: seen.update(kw) or {"rows": []}), \
                mock.patch.object(pickup_path, "kv_exit", lambda out: 0), \
                mock.patch("sys.stdout", new=__import__("io").StringIO()):
            rc = pickup_path.main_kv(a)
        return rc, seen, rd

    def test_main_kv_apply_passes_the_readers_and_dry_passes_none(self):      # reader item 3: commit_reader=None would skip AP1/AP2
        rc, seen, rd = self.main_kv_kwargs(True)
        self.assertEqual(rc, 0)
        self.assertIs(seen["commit_reader"], rd)
        self.assertIsNone(seen["ancestor_reader"])      # production: no ancestor reader, only head == entry_head is adopted
        rc, seen, _ = self.main_kv_kwargs(False)
        self.assertEqual((seen["commit_reader"], seen["ancestor_reader"]), (None, None))      # dry: nothing is ordered, so nothing is read


if __name__ == "__main__":
    unittest.main()
