"""Row 2405 (Bifrost Defect): the merged-PR linker (tools/pr_link_merged.py) treated a follow-up PR of the same Row N ("Row N follow-up: ...") as a second PR, so row 2398 (PRs 1413 and 1415) was never linked.
One merged PR that is not a follow-up plus 1+ follow-ups: the row links to that one PR and a NOTE names the follow-ups. 2+ plain PRs, or follow-ups alone, stay NOT CHECKED and are never written.
Fixtures only: a fake KV and fake PR lists; no network, no live KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kvfake_merge as fk  # noqa: E402
from test_defect_2196 import Base, pr, row  # noqa: E402
import pr_link_merged as plm  # noqa: E402


def nc(out, err):
    return [x for x in out + err.splitlines() if x.startswith("NOT CHECKED")]


class FollowUp(Base):
    def test_a_row_follow_up_title_is_a_follow_up(self):      # AP1
        for title, want in (("Row 9001 follow-up: x", True), ("Row 9001 follow-up x", True), ("Row 9001: follow-up of the thing", False),
                            ("Row 9001 follow-upx", False), ("Row 9002 follow-up: x", False), ("row 9001 follow-up: x", False)):
            self.assertEqual(plm.is_follow_up({"title": title}, "9001"), want, title)

    def test_the_first_pr_is_linked_and_the_follow_up_is_noted(self):      # AP2
        k = fk.kvl({"9001": row(row=9001)})
        prs = [pr(901, "x", "Row 9001: the change"), pr(902, "x", "Row 9001 follow-up: bring a name back")]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(k.bucket.row("9001").get("pr"), 901)
        self.assertEqual([x for x in out if x.startswith("LINKED")], ["LINKED row 9001 -> PR 901"], (out, err))
        notes = [x for x in out if x.startswith("NOTE")]
        self.assertEqual(len(notes), 1, (out, err))
        self.assertIn("PR 902", notes[0])
        self.assertEqual(nc(out, err), [], (out, err))

    def test_two_plain_prs_are_still_not_checked(self):      # AP3
        k = fk.kvl({"9001": row(row=9001)})
        prs = [pr(901, "x", "Row 9001: a"), pr(902, "x", "Row 9001: b"), pr(903, "x", "Row 9001 follow-up: c")]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual((rc, k.bucket.row("9001").get("pr")), (2, None), (out, err))
        self.assertEqual(len([x for x in nc(out, err) if "row 9001" in x]), 1, (out, err))

    def test_a_follow_up_alone_links_nothing(self):      # AP4
        k = fk.kvl({"9001": row(row=9001)})
        rc, out, err = self.run_tool(k, [pr(902, "x", "Row 9001 follow-up: c")], apply=True)
        self.assertEqual((rc, k.bucket.row("9001").get("pr")), (2, None), (out, err))
        self.assertEqual(len([x for x in nc(out, err) if "row 9001" in x]), 1, (out, err))

    def test_the_logged_feed_links_row_2398(self):      # AP5: the two titles as the merged feed holds them
        k = fk.kvl({"2398": row(row=2398)})
        prs = [pr(1413, "x", "Row 2398: the READY_FOR_QA of a PR titled Row N sets ticket N"),
               pr(1415, "x", "Row 2398 follow-up: bring back test_title_text_does_not_attribute_a_row (PR 1413 renamed it; a rename is a deleted test)")]
        rc, out, err = self.run_tool(k, prs)
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], ["WOULD LINK row 2398 -> PR 1413"], (out, err))
        self.assertEqual(len([x for x in out if x.startswith("NOTE") and "PR 1415" in x]), 1, (out, err))
        self.assertEqual(rc, 0, (out, err))


if __name__ == "__main__":
    unittest.main()
