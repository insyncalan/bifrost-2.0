"""read_tick: a merged row (KV stage 5 or 6, or gh_state.pr_state merged) whose facts hold no comments list is counted as `merged: not read <n>`, never NOT CHECKED. A stage 2 to 4 row with the same facts stays NOT CHECKED (exit 2). Fake bucket only; the harness of test_g11_read_tick."""
import unittest

import test_g11_read_tick as base
from test_g11_read_tick import cli, facts, row


def nocomments(ticket):
    f = facts(ticket=ticket)
    del f["reads"]
    return f


class MergedSkip(base.Base):
    def run_rows(self, rows, fs):
        k = self.kvl(rows)
        return cli.run(k, [self.file({t: f}, "%s-aaaaaaaa.json" % t) for t, f in fs.items()], apply=False)

    def test_a_merged_row_without_comments_is_skipped_counted_and_exits_0(self):
        for kw in (dict(stage=5), dict(stage=6), dict(stage=4, gh_state=dict(head_sha=base.HEAD, pr_state="merged"))):
            out, rc = self.run_rows({"7": row(**kw)}, {"7": nocomments("7")})
            self.assertEqual((rc, out), (0, ["merged: not read 1"]), kw)

    def test_a_stage_2_to_4_row_without_comments_is_still_not_checked_exit_2(self):
        for st in (2, 3, 4):
            out, rc = self.run_rows({"7": row(stage=st)}, {"7": nocomments("7")})
            self.assertEqual(rc, 2, out)
            self.assertTrue(out[0].startswith("7: NOT CHECKED: the PR comments were not read in full"), out)
            self.assertFalse(any("merged: not read" in x for x in out), out)

    def test_the_count_equals_the_number_of_skipped_rows(self):
        rows = {"1": row(stage=5), "2": row(stage=6), "3": row(stage=4, gh_state=dict(head_sha=base.HEAD, pr_state="merged")), "4": row(stage=3)}
        out, rc = self.run_rows(rows, {t: nocomments(t) for t in rows})
        self.assertEqual(rc, 2, out)
        self.assertEqual([x for x in out if x.startswith("merged:")], ["merged: not read 3"])
        self.assertEqual(sum("NOT CHECKED" in x for x in out), 1, out)

    def test_a_merged_row_with_comments_is_still_read_not_skipped(self):
        k = self.kvl({"7": row(stage=5)})
        out, rc = cli.run(k, [self.file({"7": facts()})], apply=True)
        self.assertEqual((rc, len(k.bucket.updates)), (0, 1), out)
        self.assertFalse(any("merged: not read" in x for x in out), out)

    def test_a_merged_row_whose_reads_are_marked_not_checked_is_counted(self):
        out, rc = self.run_rows({"7": row(stage=6)}, {"7": facts(reads="not checked", not_checked=["reads"])})
        self.assertEqual((rc, out), (0, ["merged: not read 1"]))


if __name__ == "__main__":
    unittest.main()
