"""Row 2042 (BIF-04): the collector attributes a PR to a ticket only by a branch exactly row-<digits> or a plan issue link, only for the allowed author; CI_RESULT only for the required check; a second PR claiming a mapped ticket gets one NOT CHECKED line."""
import unittest

from bifrost.collector import Collector

PLAN = "org/plan"
H1, H2, M = "%040x" % 1, "%040x" % 2, "%040x" % 3
ALLOWED = "insyncalan"
ENGINE_CHECK = "engine"


def prp(n, head, branch, title="t", body="", author=ALLOWED, **more):
    return dict(number=n, title=title, body=body, head=dict(sha=head, ref=branch), user={"login": author}, html_url="https://x/pull/%d" % n,
                updated_at="2026-11-28T09:00:00Z", **more)


def ready(n, head, branch, **kw):
    return {"event": "pull_request", "payload": {"action": "ready_for_review", "sender": {"login": "builder"}, "pull_request": prp(n, head, branch, **kw)}}


def merged(n, head, branch, **kw):
    return {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "mergify[bot]"}, "pull_request": prp(
        n, head, branch, merged=True, merged_by={"login": "mergify[bot]"}, merge_commit_sha=M, merged_at="2026-11-28T10:00:00Z", **kw)}}


def check(name, n, head):
    return {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {
        "id": 100 + len(name), "name": name, "status": "completed", "conclusion": "success", "head_sha": head, "completed_at": "2026-11-28T09:30:00Z",
        "pull_requests": [{"number": n}], "html_url": "https://x/run/5"}}}


def one(item):
    return Collector(plan_repo=PLAN).ingest(item)


class RowAttribution(unittest.TestCase):
    def test_title_text_does_not_attribute_a_row(self):      # row 2398: this name was renamed by PR #1413 and honesty_check counts a rename as a deleted test; it is back, narrowed to the titles that still attribute nothing
        for title in ("fix the thing, see row 2042", "Rows 2042 and up", "no number here"):
            with self.subTest(title=title):
                self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", title=title))], [None])

    def test_title_text_attributes_a_row_only_when_branch_and_link_give_nothing(self):      # row 2398: was test_title_text_does_not_attribute_a_row; the title is now the last resort (see test_defect_ready_for_qa_title_row.py)
        ev = one(ready(11, H1, "feature-x", title="Row 2042: fix the thing"))
        self.assertEqual([e["ticket"] for e in ev], ["2042"])
        ev = one(ready(11, H1, "row-77", title="Row 2042: fix the thing"))
        self.assertEqual([e["ticket"] for e in ev], ["77"], "the branch still wins")

    def test_only_the_exact_row_branch_attributes(self):
        for br, want in (("row-2042", "2042"), ("row-2042-x", None), ("fix-row-2042", None), ("Row-2042", None), ("row-2042/y", None)):
            with self.subTest(branch=br):
                self.assertEqual([e["ticket"] for e in one(ready(11, H1, br))], [want])

    def test_author_must_be_on_the_allow_list(self):
        ok = one(ready(11, H1, "row-2042", author=ALLOWED))[0]["ticket"]
        other = one(ready(12, H2, "row-2042", author="someone-else"))[0]["ticket"]
        self.assertEqual((ok, other), ("2042", None))
        import bifrost.collector as c
        self.assertEqual(c.ALLOWED_AUTHOR, ALLOWED)

    def test_ci_result_only_for_the_required_check(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        got = {n: [e["name"] for e in c.ingest(check(n, 11, H1))] for n in (ENGINE_CHECK, "Lint", "random-check")}
        got = {n: v for n, v in got.items()}
        self.assertEqual(got, {ENGINE_CHECK: ["CI_RESULT"], "Lint": [], "random-check": []})

    def test_second_pr_does_not_take_over_a_ticket(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        c.ingest(ready(12, H2, "row-2042"))
        self.assertEqual(c.pr_row.get(11), "2042")
        self.assertNotIn(12, c.pr_row)
        c.ingest(merged(12, H2, "row-2042"))      # the same PR again: still one line, and its merge has no ticket
        self.assertEqual(c.not_checked, ["NOT CHECKED: ticket 2042: PR 12 claims a ticket already mapped to PR 11"])
        m = c.ingest(merged(11, H1, "row-2042"))
        self.assertEqual([e["ticket"] for e in m], ["2042"])

    def test_ap6_a_plan_link_attributes_only_for_the_allowed_author_and_a_row_in_the_body_never(self):
        got = [e["ticket"] for e in one(ready(11, H1, "feature-x", body="Closes %s#42" % PLAN))]
        other = [e["ticket"] for e in one(ready(11, H1, "feature-x", body="Closes %s#42" % PLAN, author="someone-else"))]
        text = [e["ticket"] for e in one(ready(11, H1, "feature-x", body="Row 44, PR 1 of 3"))]
        self.assertEqual((got, other, text), (["42"], [None], [None]))

    def test_ap7_a_branch_with_a_trailing_newline_is_not_a_row_branch(self):
        self.assertEqual([e["ticket"] for e in one(ready(11, H1, "row-2042\n"))], [None])

    def test_ap8_a_failed_non_engine_check_is_no_fact_and_a_merge_by_the_second_pr_has_no_ticket(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        item = check("Lint", 11, H1)
        item["payload"]["check_run"]["conclusion"] = "failure"
        self.assertEqual(c.ingest(item), [])
        c.ingest(ready(12, H2, "row-2042"))
        self.assertEqual([e["ticket"] for e in c.ingest(merged(12, H2, "row-2042"))], [None])

    def test_ap9_only_plain_positive_numbers_count_no_unicode_digits_no_leading_zero_no_giant_number(self):
        for br in ("row-\u0663\u0664", "row-\uff15", "row-007", "row-0", "row-" + "9" * 5000):
            with self.subTest(branch=br[:20]):
                self.assertEqual([e["ticket"] for e in one(ready(11, H1, br))], [None])
        self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", body="Closes %s#\u0667" % PLAN))], [None])
        self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", body="Closes %s#7x" % PLAN))], [None])

    def test_ap10_a_pr_keeps_its_first_mapping_when_its_body_or_branch_changes(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "feature-x", body="Closes %s#5" % PLAN))
        c.ingest(ready(11, H1, "feature-x", body="Closes %s#6" % PLAN))
        c.ingest(ready(12, H2, "row-5"))
        self.assertEqual(c.pr_row, {11: "5"})
        self.assertEqual(c.not_checked, ["NOT CHECKED: ticket 5: PR 12 claims a ticket already mapped to PR 11"])

    def test_ap11_a_push_attributes_only_an_exact_row_branch(self):
        def push(ref, who=ALLOWED):
            return {"event": "push", "payload": {"ref": ref, "before": H1, "after": H2, "sender": {"login": who}, "repository": {"pushed_at": "2026-11-28T09:00:00Z"}}}
        got = {r: [e["ticket"] for e in one(push(r))] for r in ("refs/heads/row-7", "refs/heads/mallory/row-99-x", "refs/heads/foo-row-7", "refs/heads/row-7-x")}
        self.assertEqual(got, {"refs/heads/row-7": ["7"], "refs/heads/mallory/row-99-x": [None], "refs/heads/foo-row-7": [None], "refs/heads/row-7-x": [None]})
        self.assertEqual([e["ticket"] for e in one(push("refs/heads/row-7", who="builder"))], [None])      # only a push by the owner account counts

    def test_ap12_a_check_that_is_not_the_required_one_is_listed_as_dropped_not_silent(self):
        c = Collector(plan_repo=PLAN)
        self.assertEqual(c.ingest(check("Lint", 11, H1)), [])
        self.assertEqual(c.dropped, [("check_run", "Lint")])

    def test_ap13_a_pr_closed_unmerged_releases_its_ticket_a_merged_one_keeps_it(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        closed = {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "builder"}, "pull_request": prp(11, H1, "row-2042", merged=False)}}
        c.ingest(closed)
        self.assertNotIn(11, c.pr_row)
        ev = c.ingest(ready(12, H2, "row-2042"))      # a replacement PR for the same ticket is mapped, no NOT CHECKED line
        self.assertEqual(([e["ticket"] for e in ev], c.pr_row.get(12), c.not_checked), (["2042"], "2042", []))
        c.ingest(merged(12, H2, "row-2042"))
        self.assertEqual(c.pr_row.get(12), "2042")      # merged keeps the mapping

    def test_ap14_at_most_ten_claim_lines_then_one_k_more_line(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(1, H1, "row-2042"))
        for n in range(2, 2 + 10):
            c.ingest(ready(n, H2, "row-2042"))
        self.assertEqual(len(c.not_checked), 10)
        for n in range(12, 15):
            c.ingest(ready(n, H2, "row-2042"))
        self.assertEqual(len(c.not_checked), 11)
        self.assertEqual(c.not_checked[-1], "NOT CHECKED: 3 more PRs claim a mapped ticket, not listed")
        self.assertTrue(all(l.startswith("NOT CHECKED: ticket 2042: PR ") for l in c.not_checked[:10]))

    def test_ap15_a_revert_takes_the_row_of_the_reverted_pr_only_and_an_unmapped_original_is_not_checked(self):
        def revert(n, orig, **kw):
            return merged(n, H2, "revert-%d" % orig, title="Revert row-2042 title", body="Reverts #%d for Row 77" % orig, **kw)
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        ev = c.ingest(revert(20, 11))
        self.assertEqual([e["ticket"] for e in ev], ["2042"])
        self.assertEqual(c.not_checked, [])
        ev = c.ingest(revert(21, 99))      # the original maps to no ticket: no ticket from the title, the body or the branch, and one line
        self.assertEqual([e["ticket"] for e in ev], [None])
        self.assertEqual(c.not_checked, ["NOT CHECKED: revert PR 21 undoes PR 99, which maps to no ticket"])

    def test_ap17_a_plan_link_in_a_quote_a_fence_inline_code_or_a_comment_attributes_nothing(self):
        link = "org/plan#42"
        bodies = ("> see %s" % link, "text\n> %s\nmore" % link, "```\n%s\n```" % link, "~~~\n%s\n~~~" % link, "`%s`" % link, "<!-- %s -->" % link,
                  "<!--\n%s\n-->" % link, "```\n%s" % link, "x other/org/plan#42", "x xorg/plan#42",
                  "``%s``" % link, "````\n```\n%s\n````" % link, "a\r> %s" % link, "a\r\n> %s" % link)
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", body=body))], [None])
        for body in ("Closes %s" % link, "Closes %s\n\n> unrelated quote" % link, "```\ncode\n```\nCloses %s" % link):
            with self.subTest(body=body):
                self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", body=body))], ["42"])

    def test_ap18_the_link_mask_stays_inside_one_paragraph_and_is_fast(self):
        import time
        body = "don't ` use\n\nCloses org/plan#42\n\nother ` x"      # a lone backtick must not swallow a real link in the next paragraph
        self.assertEqual([e["ticket"] for e in one(ready(11, H1, "feature-x", body=body))], ["42"])
        t0 = time.monotonic()
        evil = " ".join("`" * n for n in range(1, 700)) + " org/plan#42"      # runs of distinct lengths: no later run matches an earlier one
        one(ready(12, H2, "feature-x", body=evil))
        self.assertLess(time.monotonic() - t0, 5)

    def test_ap16_a_closed_unmerged_event_after_the_merge_does_not_release_the_ticket(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(ready(11, H1, "row-2042"))
        c.ingest(merged(11, H1, "row-2042"))
        c.ingest({"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "x"}, "pull_request": prp(11, H1, "row-2042", merged=False)}})
        self.assertEqual(c.pr_row.get(11), "2042")
        c.ingest(ready(12, H2, "row-2042"))
        self.assertNotIn(12, c.pr_row)


if __name__ == "__main__":
    unittest.main()
