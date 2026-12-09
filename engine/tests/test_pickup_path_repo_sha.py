"""clark-plan #2117: pickup_path --kv orders the branch row-<ticket> in the repo of the ticket at THAT repo's main sha (inputs --repos {ticket: repo} and --heads {repo: sha}), orders it BEFORE the KV
move to stage 2, and a failed order leaves the row at stage 1. The decision (kv_decide) is stubbed as in test_kv_pickup_path; Dum-E and the KV mover are recording fakes: nothing real is called.
LIMIT: the live Dum-E answer for an existing ref at the SAME sha is not checked (only the 'conflict' answer for another sha is known from the audit log)."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402

ENGINE_SHA, BIFROST_MAIN, CLARK_MAIN = "7" * 40, "b" * 40, "c" * 40
REPOS = {"1": "insyncalan/bifrost-2.0", "2": "code", "3": "code"}
HEADS = {"insyncalan/bifrost-2.0": BIFROST_MAIN, "code": CLARK_MAIN}
QUOTE = "pick up (06-12-2026 18:00)"


class Fake:
    """Dum-E and the mover, recording the order of their calls"""
    def __init__(self, answers=None):
        self.log, self.answers = [], answers or {}

    def client(self, op, payload, key, repo="DEFAULT"):
        self.log.append(("order", op, repo, payload["ref"], payload["sha"], key))
        return self.answers.get(payload["ref"], {"status": "done"})

    def mover(self, t, step, cmd, reason, fields=None):
        self.log.append(("move", t, step))
        return {"frm": 1, "to": 2, "applied": True, "rev": 9}


def run(tickets, fake, kvdata=None):
    def decide(rows, tickets_, head, pickup, data, apply=False, limit=None, stopped=(), failed=()):
        return [{"ticket": t, "stage": 1, "action": "pick", "check": {"result": "pass"}} for t in tickets_]
    rows = {t: {"stage": 1, "stage_numbering": 2} for t in tickets}
    with mock.patch.object(pickup_path, "kv_decide", decide), mock.patch.object(pickup_path, "_load", lambda inputs, key: (kvdata or {}).get(key)):
        return pickup_path.kv_run(rows, [], tickets, ENGINE_SHA, QUOTE, {}, apply=True, mover=fake.mover, client=fake.client)


DATA = {"repos": REPOS, "heads": HEADS}


class RepoAndSha(unittest.TestCase):
    def test_a_bifrost_row_orders_its_branch_in_bifrost_at_its_main_sha(self):
        f = Fake()
        out = run(["1"], f, kvdata=DATA)
        self.assertEqual(f.log[0], ("order", "git.ref.create", "insyncalan/bifrost-2.0", "refs/heads/row-1", BIFROST_MAIN, pickup_path.request_key("insyncalan/bifrost-2.0", "row-1", BIFROST_MAIN)))
        self.assertEqual(out["rows"][0]["branch"], "row-1")

    def test_a_clark_row_orders_its_branch_at_clark_main(self):
        f = Fake()
        run(["2"], f, kvdata=DATA)
        self.assertEqual(f.log[0][2:5], ("code", "refs/heads/row-2", CLARK_MAIN))      # not the engine checkout head
        self.assertNotIn(ENGINE_SHA, [x for e in f.log for x in e])

    def test_an_existing_ref_at_another_sha_is_reported_not_done(self):
        f = Fake({"refs/heads/row-3": {"status": "conflict", "detail": {"err": "refs/heads/row-3 exists at 935c9c87fd, not cccccccccc: Dum-E never moves or deletes a ref"}}})
        out = run(["3", "2"], f, kvdata=DATA)
        r3, r2 = out["rows"]
        self.assertEqual(r3["action"], "skip")
        self.assertIn("NOT DONE", r3["skipped"])
        self.assertIn("exists at 935c9c87fd", r3["skipped"])
        self.assertIn("conflict", r3["skipped"])
        self.assertEqual(r2["branch"], "row-2")      # the next row goes on
        self.assertEqual(pickup_path.kv_exit(out), 1)      # one row failed, one picked: exit 1

    def test_a_failed_branch_order_leaves_the_row_at_stage_1(self):
        for answer in ({"status": "failed", "detail": {"err": "HTTP 422 Object does not exist"}}, None):
            f = Fake({"refs/heads/row-2": answer} if answer else {})
            if answer is None:
                f.client = lambda *a, **k: None      # Dum-E gave no answer
            out = run(["2"], f, kvdata=DATA)
            self.assertEqual([e for e in f.log if e[0] == "move"], [])      # no KV move
            self.assertEqual(out["rows"][0]["action"], "skip")
            self.assertIn("the row stays at stage 1", out["rows"][0]["skipped"])
            self.assertNotIn("moved", out["rows"][0])

    def test_a_good_order_moves_the_row_to_stage_2(self):
        f = Fake()
        out = run(["1", "2"], f, kvdata=DATA)
        self.assertEqual([e[0] for e in f.log], ["order", "move", "order", "move"])      # order first, then the move, per row
        self.assertEqual([e for e in f.log if e[0] == "move"], [("move", "1", 2), ("move", "2", 2)])
        self.assertEqual(out["rows"][0]["moved"]["to"], 2)

    def test_a_row_with_no_repo_or_no_main_sha_is_not_checked_and_nothing_is_ordered(self):
        for data in ({"repos": {"1": "insyncalan/bifrost-2.0"}, "heads": {}}, {"repos": {}, "heads": HEADS}):
            f = Fake()
            out = run(["1"], f, kvdata=data)
            self.assertEqual(f.log, [])
            self.assertTrue(out["rows"][0]["skipped"].startswith("NOT CHECKED:"))

    # row 2171 AP3: the name is kept, the old one-repo path is GONE: with no repos input nothing is ordered (R4 YES Romanoff 22:56)
    def test_without_the_repos_input_the_old_one_repo_path_is_kept(self):
        f = Fake()
        out = run(["1"], f)
        self.assertEqual(f.log, [])
        self.assertTrue(out["rows"][0]["skipped"].startswith("NOT CHECKED:"))

    def test_without_the_repos_input_nothing_is_ordered_no_default_repo(self):      # row 2171 AP3, added: a ticket with no repo is not ordered even when another ticket has one
        f = Fake()
        out = run(["1", "2"], f, kvdata={"repos": {"1": "insyncalan/bifrost-2.0"}, "heads": HEADS})
        self.assertEqual([e[3] for e in f.log if e[0] == "order"], ["refs/heads/row-1"])      # only ticket 1 is ordered
        self.assertTrue(out["rows"][1]["skipped"].startswith("NOT CHECKED:"))
        self.assertNotIn("moved", out["rows"][1])

    def test_a_move_that_fails_after_the_order_says_the_branch_was_created(self):
        f = Fake()
        f.mover = lambda *a: (_ for _ in ()).throw(RuntimeError("guard refused"))
        out = run(["1"], f, kvdata=DATA)
        self.assertIn("the branch row-1 WAS created", out["rows"][0]["skipped"])


if __name__ == "__main__":
    unittest.main()
