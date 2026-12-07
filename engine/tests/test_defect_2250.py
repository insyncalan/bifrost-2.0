"""Row 2250: who writes gh_state on a row linked to a MERGED PR, and the writer that was missing.

AP1 (writer answer, origin/main 4a2c30fc): the only writer is engine/bifrost/gh_state_writer.py write_gh_state (:184), reached by tools/gh_state_write.py (main :43, lines :15); its facts come from tools/gh_facts_collect.py (OPEN PRs only); no cron calls it; tools/pr_link_merged.py:277 writes only the row pr (pr_set.kv_writer). For a merged-linked row nothing wrote gh_state, so tools/merged_to_5.py:171 refused 'the row pr is not the gh_state pr None'. The new tools/merged_gh_state.py writes it through write_gh_state.
LIMIT: the merged feed has no check runs; merged_to_5.py:188-195 needs Tests and Scan on the row, so a 2 to 5 move needs a feed entry with checks (tested below) or another writer of the row checks.
Fake bucket under the real KVLedger and the tower-ref guard (tests/kvfake_merge.py); no live KV, no GitHub."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import gh_state_writer  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import HEAD, MSHA, feed_of, rec  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402

LINKED = dict(row=1, stage=2, pr=7, title="t", owner="o", stage_numbering=2)
OTHER = "d" * 40


def srow(**k):
    return dict(LINKED, **k)


def tool_rows(rows, prs, apply=False):
    k = fk.kvl(rows)
    feed, _wf = m5.feed_to_prs(feed_of(prs))
    lines, nc, w = mg.run(k, {t: k.bucket.row(t) for t in rows}, feed, apply=apply)
    return k, lines, nc, w


class Defect2250(unittest.TestCase):
    def test_the_gh_state_writer_is_named(self):
        doc = mg.__doc__ + __doc__
        for ref in ("gh_state_writer.py write_gh_state (:184", "tools/gh_state_write.py (main :43", "pr_link_merged.py:277", "merged_to_5.py:171"):
            self.assertIn(ref, doc.replace("tools/pr_link_merged.py (the linker, row 2196) writes only the row pr (pr_set.kv_writer, :277)", "pr_link_merged.py:277") if ref.startswith("pr_link") else doc)
        src = open(os.path.join(ROOT, "engine", "bifrost", "gh_state_writer.py")).read().split("\n")
        self.assertTrue(src[183].startswith("def write_gh_state("))
        wr = open(os.path.join(ROOT, "tools", "gh_state_write.py")).read().split("\n")
        self.assertTrue(wr[14].startswith("def lines(") and wr[42].startswith("def main("))
        lk = open(os.path.join(ROOT, "tools", "pr_link_merged.py")).read().split("\n")
        self.assertIn("pr_set.kv_writer", lk[276])
        callers = [f for f in os.listdir(os.path.join(ROOT, "tools")) if f.endswith(".py") and "write_gh_state" in open(os.path.join(ROOT, "tools", f)).read()]
        self.assertEqual(sorted(callers), ["gh_state_write.py", "merged_gh_state.py"])      # the old CLI and this row's tool; the linker is not one

    def test_a_linked_row_gets_its_gh_state(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True)
        g = k.bucket.row("1")["gh_state"]
        self.assertEqual((nc, w), (0, 1))
        self.assertEqual((g["pr"], g["head_sha"], g["merge_sha"], g["pr_state"]), (7, HEAD, MSHA, "merged"))
        self.assertNotIn("checks", g)      # empty until the mover (or a checks writer) reads them
        self.assertEqual(k.bucket.row("1")["stage"], 2)      # the stage is never touched
        self.assertEqual(k.bucket.updates, ["1"])      # one write through the guard
        self.assertTrue(any("WROTE" in x for x in lines))

    def test_dry_writes_nothing(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)})
        self.assertEqual((k.bucket.updates, w), ([], 1))
        self.assertTrue(any("WOULD WRITE" in x for x in lines))

    def test_the_mover_still_refuses_a_mismatch(self):
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(checks=None)}))
        base = dict(LINKED, gh_state=dict(pr=7, head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]]}))
        bad = {"pr": dict(base, gh_state=dict(base["gh_state"], pr=8)),
               "head": dict(base, gh_state=dict(base["gh_state"], head_sha=OTHER)),
               "checks": dict(base, gh_state=dict(base["gh_state"], checks={"runs": [["Tests passed", "success", 1], ["Scan", "failure", 2]]}))}
        for name, row in bad.items():
            kind, env, line = m5.plan_row("1", row, feed, window_from=wf)
            self.assertNotEqual(kind, "candidate", name)
            self.assertIsNone(env, name)
        self.assertEqual(m5.plan_row("1", base, feed, window_from=wf)[0], "candidate")      # the same row without the defect would move

    def test_a_foreign_gh_state_is_not_overwritten(self):
        foreign = dict(pr=5, head_sha=OTHER, repo="insyncalan/bifrost-2.0")
        k, lines, nc, w = tool_rows({"1": srow(gh_state=foreign)}, {"7": rec(checks=None)}, apply=True)
        self.assertEqual((nc, w, k.bucket.updates), (1, 0, []))
        self.assertEqual(k.bucket.row("1")["gh_state"], foreign)
        self.assertEqual(len(lines), 1)
        self.assertTrue(re.search(r"NOT CHECKED: ticket 1: gh_state is for PR 5, the row pr is 7", lines[0]), lines[0])

    def test_one_not_checked_row_never_stops_the_rest(self):
        rows = {"1": srow(pr=None), "2": srow(row=2, pr=7, gh_state=dict(pr=7, head_sha=HEAD, repo="insyncalan/bifrost-2.0", checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 2]]})),
                "3": srow(row=3, pr=9, gh_state=dict(pr=4, head_sha=OTHER, repo="insyncalan/bifrost-2.0"))}
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(title="Row 2", checks=None), "9": rec(title="Row 3", pr=9, checks=None)}))
        lines, nc, moved = m5.run(rows, feed, window_from=wf)
        self.assertEqual((moved, nc), (1, 2))      # WOULD MOVE 2; 1 has no PR, 3 has a foreign gh_state
        self.assertEqual(sum(x.startswith("WOULD MOVE ticket 2") for x in lines), 1)
        self.assertEqual(sum("NOT CHECKED" in x or "refused: no PR" in x for x in lines), 2)
        self.assertTrue(any("the row pr 9 is not the gh_state pr 4" in x for x in lines))

    def test_a_feed_entry_with_checks_lets_the_row_move(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec()}, apply=True)      # rec() carries Bifrost CI and Scan success
        row = k.bucket.row("1")
        self.assertEqual(nc, 0)
        feed, wf = m5.feed_to_prs(feed_of({"7": rec()}))
        self.assertEqual(m5.plan_row("1", row, feed, window_from=wf)[0], "candidate")

    def test_without_checks_the_mover_stays_not_checked(self):
        k, lines, nc, w = tool_rows({"1": srow()}, {"7": rec(checks=None)}, apply=True)
        feed, wf = m5.feed_to_prs(feed_of({"7": rec(checks=None)}))
        kind, _e, line = m5.plan_row("1", k.bucket.row("1"), feed, window_from=wf)
        self.assertEqual(kind, "not_checked")
        self.assertIn("no gh_state.checks runs", line)      # the LIMIT: the feed has no check runs

    def test_the_writer_is_the_guarded_one(self):
        self.assertTrue(callable(gh_state_writer.write_gh_state))
        self.assertIn("gh_state_writer.write_gh_state(", open(os.path.join(ROOT, "tools", "merged_gh_state.py")).read())


if __name__ == "__main__":
    unittest.main()
