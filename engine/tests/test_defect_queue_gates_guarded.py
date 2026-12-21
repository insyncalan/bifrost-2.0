"""Row 2399 (RED FIRST, draft): the queue tick labels `queue` and posts `@mergifyio queue` only after the reads, the three required checks and, on a guarded path, the per-head WO-GRANT.
Fakes only: no GitHub, no KV. PROPOSAL, NOT CHECKED: the Dum-E op `pr.files` (changed-file list), the WO-GRANT comment text `WO-GRANT-<pr> <head8>` (Wanda 01:16) and the comment op `issue.comment` are not in the code today (ticket Open question 1 and 2); the first read of the ticket fixes the names."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from tests import gh_facts_samples as samples  # noqa: E402
from tests.test_g11_queue_tick import AT, HEAD, NEW, Fake, cm, row, run_obj  # noqa: E402

GUARDED, PLAIN = ["engine/bifrost/collector.py"], ["docs/readme.md"]
OWNERS = "/.github/ @x\n/tools/ @x\n/engine/bifrost/ @x\n"
GATES = dict(required=("engine", "Scan"), guard=OWNERS, mergify=True)      # the three checks: read-gate is the check name, engine and Scan are required too
GRANT = "WO-GRANT-7 %s" % HEAD[:8]
CHECKS = [run_obj("read-gate"), run_obj("engine"), run_obj("Scan")]


class Gates(Fake):
    """Fake send with the changed files of the PR (op pr.files) and a count of mergify comments."""
    def __init__(self, files=PLAIN, **kw):
        super().__init__(**kw)
        self.files = files

    def __call__(self, op, repo, target, payload, requester, key, *a, **k):
        if op == "pr.files":
            self.calls.append((op, repo, target, payload, requester, key))
            r = copy.deepcopy(samples.REAL_PRGET)
            r["detail"] = {"files": self.files, "count": len(self.files)} if self.files is not None else {}
            return r if self.files is not None else {"status": "error", "detail": {}}
        return super().__call__(op, repo, target, payload, requester, key, *a, **k)

    def mergify(self):
        return [c for c in self.calls if c[0] == "issue.comment" and "@mergifyio queue" in str(c[3])]


def tick(fake, comments, files=PLAIN, checks=CHECKS):
    f = fake if fake is not None else Gates(files=files, comments={7: comments}, checks={7: checks})
    out = qt.run({"1": row(owner="row-owner")}, f, "read-gate", live=True, **GATES)
    return f, out


class QueueGates(unittest.TestCase):
    def test_guarded_pr_needs_two_reads_other_needs_one(self):      # AP1
        one = [cm("reader-b"), cm("reader-c", login="wanda", line=GRANT)]
        two = one + [cm("reader-d")]
        f, _ = tick(Gates(files=GUARDED, comments={7: one}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 0, "a guarded PR with 1 read is not labelled")
        f, _ = tick(Gates(files=GUARDED, comments={7: two}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 1, "a guarded PR with 2 reads and the grant is labelled")
        f, _ = tick(Gates(files=PLAIN, comments={7: [cm("reader-b")]}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 1, "a plain PR with 1 read is labelled")

    def test_all_three_required_checks_must_be_green_on_the_head(self):      # AP2
        for bad in ("read-gate", "engine", "Scan"):
            checks = [run_obj(n, "failure" if n == bad else "success") for n in ("read-gate", "engine", "Scan")]
            f, _ = tick(None, [cm("reader-b")], checks=checks)
            self.assertEqual(len(f.labels()), 0, "%s red: no label" % bad)
        f, _ = tick(None, [cm("reader-b")], checks=[run_obj("read-gate"), run_obj("engine")])
        self.assertEqual(len(f.labels()), 0, "Scan missing: no label")

    def test_guarded_pr_needs_the_per_head_grant(self):      # AP3
        two = [cm("reader-b"), cm("reader-d")]
        f, _ = tick(Gates(files=GUARDED, comments={7: two}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 0, "2 reads but no grant: no label")
        other = two + [cm("reader-c", login="wanda", line="WO-GRANT-7 %s" % NEW[:8])]
        f, _ = tick(Gates(files=GUARDED, comments={7: other}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 0, "a grant for another head does not count")
        relay = two + [cm("reader-c", login=sorted(qt.read_record.RELAY_LOGINS)[0], line=GRANT)]
        f, _ = tick(Gates(files=GUARDED, comments={7: relay}, checks={7: CHECKS}), None)
        self.assertEqual(len(f.labels()), 0, "a grant by a relay login does not count (wanda only)")

    def test_label_and_mergify_comment_once_per_head(self):      # AP4
        f, out = tick(None, [cm("reader-b")])
        self.assertEqual((len(f.labels()), len(f.mergify())), (1, 1))
        f2 = Gates(files=PLAIN, comments={7: [cm("reader-b")]}, checks={7: CHECKS})
        qt.run({"1": row(owner="row-owner")}, f2, "read-gate", live=True, **GATES, done={"queue:7:%s" % HEAD[:8]})
        self.assertEqual((len(f2.labels()), len(f2.mergify())), (0, 0), "the done key: no second label, no second comment")

    def test_a_head_change_drops_the_queue_claim(self):      # AP5
        f = Gates(files=PLAIN, comments={7: [cm("reader-b", sha8=HEAD[:8])]}, checks={7: CHECKS}, heads={7: NEW})
        qt.run({"1": row(owner="row-owner")}, f, "read-gate", live=True, **GATES)
        self.assertEqual(len(f.labels()), 0, "the read and the checks of the old head do not count on the new head")

    def test_an_unread_gate_is_not_checked_and_nothing_is_labelled(self):      # AP6
        f = Gates(files=None, comments={7: [cm("reader-b")]}, checks={7: CHECKS})      # the changed-file list cannot be read
        out = qt.run({"1": row(owner="row-owner")}, f, "read-gate", live=True, **GATES)
        self.assertEqual((len(f.labels()), out["rc"]), (0, 2))
        self.assertTrue(any("not_checked" in l for l in out["lines"]), out["lines"])
        f = Gates(files=PLAIN, comments={7: [cm("reader-b")]}, checks={7: CHECKS})      # the CODEOWNERS of the base cannot be read
        out = qt.run({"1": row(owner="row-owner")}, f, "read-gate", live=True, **dict(GATES, guard=""))
        self.assertEqual((len(f.labels()), out["rc"]), (0, 2))


if __name__ == "__main__":
    unittest.main()
