"""P7 D2 (red half): a red combined run is not a failed 'Tests passed' on Mergify's draft. Real runs (clark#2507, 27-11): the draft's test job failed, Mergify
left the queue 4-8 s later and its bot comment on the PR says state "dequeued", dequeue_reason.code CHECKS_INTERRUPTED; 'Tests passed' never reported a fail.
So the collector names the bot comment's dequeue as MERGE_DEQUEUED. CHECKS_INTERRUPTED is ALSO what a reclaimed runner or a cancelled run gives (Mergify: "an interrupted check says nothing about this pull request,
queue it again"), so (Wanda, 27-11 12:5x): it is MERGE_FAILED red (-> Rework) ONLY when a check on that PR's draft failed inside the queue entry's window (queued_at to left_at);
otherwise it is MERGE_INTERRUPTED (stage stays 4, an order to queue it again, no Rework).
LIMIT: CHECKS_INTERRUPTED is the only dequeue code seen; any other code is recorded (MERGE_DEQUEUED) and NOT turned into anything (nothing guessed). The failed check must be in the same engine_events call.
Run: cd engine && python3 -m unittest tests.test_p7_dequeue"""
import json
import unittest

from bifrost import decider, merge_path
from bifrost.collector import Collector

H = "a" * 40
QA = {"state": "4", "work": "active", "done_check_failed": False}
# the two payloads of the bot comment on clark#2507, as Mergify wrote them
FIRST = {"version": 1, "state": "dequeued", "queue_rule_name": "default", "queued_at": "2026-11-27T08:33:14.061124+00:00", "estimated_time_of_merge": None,
         "speculative_check_pr": None, "required_conditions": [], "left_at": "2026-11-27T08:34:02.616981+00:00",
         "dequeue_reason": {"code": "CHECKS_INTERRUPTED", "label": "checks interrupted", "message": "The merge conditions cannot be satisfied: the checks were interrupted before producing a result",
                            "checks": ["Tests passed"], "checks_count": 1}}
SECOND = dict(FIRST, queued_at="2026-11-27T08:37:11.004267+00:00", left_at="2026-11-27T08:38:10.592197+00:00",
              dequeue_reason=dict(FIRST["dequeue_reason"], checks=["Scan"]))
CHECKING = {"version": 1, "state": "checking", "queue_rule_name": "default", "queued_at": "2026-11-27T08:33:14.061124+00:00", "estimated_time_of_merge": "2026-11-27T08:51:00+00:00",
            "speculative_check_pr": None, "required_conditions": [], "step": "preparing"}


def body(*payloads):
    return "\n".join("<!---\nDO NOT EDIT\n-*- Mergify Payload -*-\n%s\n-*- Mergify Payload End -*-\n-->\n\n### Left the queue" % json.dumps(p) for p in payloads)


def comment(text, cid=1, user="mergify[bot]", pr=True, action="edited"):
    issue = {"number": 7, "title": "Row 9"}
    if pr:
        issue["pull_request"] = {"url": "https://api.example.test/pulls/7"}      # GitHub names the PR here, never empty
    return {"event": "issue_comment", "payload": {"action": action, "issue": issue, "sender": {"login": user},
            "comment": {"id": cid, "user": {"login": user}, "body": text, "html_url": "https://example.test/7#c%d" % cid, "updated_at": "2026-11-27T08:34:05Z"}}}


def pr_seen(head=H):
    return {"event": "pull_request", "payload": {"action": "synchronize", "sender": {"login": "x"}, "pull_request": {
        "number": 7, "state": "open", "head": {"sha": head, "ref": "row-9"}, "title": "Row 9", "updated_at": "2026-11-27T08:30:00Z"}}}


def draft_pr(number=8, target=7, branch="mergify/merge-queue/83d096690d"):
    return {"event": "pull_request", "payload": {"action": "opened", "sender": {"login": "mergify[bot]"}, "pull_request": {
        "number": number, "state": "open", "head": {"sha": "d" * 40, "ref": branch}, "title": "merge queue: checking #%d on main (3a41155)" % target, "updated_at": "2026-11-27T08:33:20Z"}}}


def draft_check(number=8, conclusion="failure", at="2026-11-27T08:33:58Z", run=100, name="ubuntu-24.04 · Python 3.x · named tests", branch="mergify/merge-queue/83d096690d"):
    return {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {"status": "completed", "head_sha": "d" * 40, "name": name, "id": run, "completed_at": at,
            "conclusion": conclusion, "app": {"slug": "github-actions"}, "pull_requests": [{"number": number}], "check_suite": {"head_branch": branch}}}}


RED_RUN = [pr_seen(), draft_pr(), draft_check(), comment(body(FIRST))]      # the real first queue run of clark#2507: the draft's test job failed 08:33:58Z, Mergify left 08:34:02Z


def collect(items):
    out = []
    c = Collector(out.append)
    for i in items:
        c.ingest(i)
    return out


class P7Dequeue(unittest.TestCase):
    def test_1_a_bot_dequeue_with_a_failed_check_on_its_draft_is_a_red_run_and_goes_to_rework(self):
        out = collect(RED_RUN)
        dq = [e for e in out if e["name"] == "MERGE_DEQUEUED"]
        self.assertEqual(len(dq), 1)
        e = dq[0]
        self.assertEqual((e["ticket"], e["head_sha"], e["pr"], e["actor"], e["dequeue_code"]), ("9", H, 7, "mergify[bot]", "CHECKS_INTERRUPTED"))
        self.assertEqual((e["queued_at"], e["left_at"]), (FIRST["queued_at"], FIRST["left_at"]))
        self.assertEqual(e["evidence"], "https://example.test/7#c1")
        failed = [x for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"]
        self.assertEqual([(x["head_sha"], x["reason"], x["ticket"]) for x in failed], [(H, "red", "9")])
        self.assertEqual(decider.decide(QA, failed[0])["state"]["state"], "4R")

    def test_2_the_two_real_dequeues_are_two_facts_and_the_same_comment_seen_again_is_one(self):
        second_fail = draft_check(number=9, at="2026-11-27T08:38:04Z", run=101, branch="mergify/merge-queue/414d43df78")
        two = collect([pr_seen(), draft_pr(), draft_check(), draft_pr(9, branch="mergify/merge-queue/414d43df78"), second_fail, comment(body(FIRST, SECOND))])
        self.assertEqual(len([e for e in two if e["name"] == "MERGE_DEQUEUED"]), 2)
        again = collect([pr_seen(), comment(body(FIRST)), comment(body(FIRST), action="created"), comment(body(FIRST), cid=2)])
        self.assertEqual(len([e for e in again if e["name"] == "MERGE_DEQUEUED"]), 1)
        self.assertEqual(len([x for x in merge_path.engine_events(two) if x["type"] == "MERGE_FAILED"]), 2)
        only_first = merge_path.engine_events(collect([pr_seen(), draft_pr(), draft_check(), comment(body(FIRST, SECOND))]))      # no failure inside the second entry's window
        self.assertEqual([x["type"] for x in only_first], ["MERGE_FAILED", "MERGE_INTERRUPTED"])

    def test_3_only_the_bots_dequeue_on_a_pull_request_counts(self):
        for items in ([pr_seen(), comment(body(CHECKING))],                                # still in the queue: not a dequeue
                      [pr_seen(), comment(body(FIRST), user="someone")],                   # a person typed the payload: not the bot
                      [pr_seen(), comment(body(FIRST), pr=False)],                         # a plain issue, not a pull request
                      [pr_seen(), comment("no payload here, just words")],
                      [pr_seen(), comment("-*- Mergify Payload -*-\n{not json\n-*- Mergify Payload End -*-")]):
            self.assertEqual([e for e in collect(items) if e["name"] == "MERGE_DEQUEUED"], [], items[-1])

    def test_4_a_dequeue_code_not_seen_before_is_recorded_and_not_called_red(self):
        other = dict(FIRST, dequeue_reason=dict(FIRST["dequeue_reason"], code="SOMETHING_NOT_SEEN_YET"))
        out = collect([pr_seen(), comment(body(other))])
        self.assertEqual([e["dequeue_code"] for e in out if e["name"] == "MERGE_DEQUEUED"], ["SOMETHING_NOT_SEEN_YET"])
        self.assertEqual([x for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"], [])

    def test_5_a_pr_head_never_seen_is_none_not_a_guess_and_the_row_comes_from_the_title(self):
        out = collect([draft_pr(), draft_check(), comment(body(FIRST))])
        failed = [x for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"]
        self.assertEqual([(x["head_sha"], x["ticket"]) for x in failed], [(None, "9")])


    def test_6_a_pass_for_a_head_is_voided_by_its_dequeue(self):
        passed = {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": "pass", "head_sha": H, "ticket": "9"}
        merged = {"name": "MERGED", "head_sha": H, "evidence": "d" * 40, "ticket": "9", "actor": "mergify[bot]"}
        for events in (collect(RED_RUN), collect([pr_seen(), comment(body(FIRST))])):      # a red dequeue and an interrupted one both void it
            got = [e for e in merge_path.engine_events([passed] + events + [merged]) if e["type"] == "MERGED"][0]
            self.assertEqual((got["outside_pipeline"], got["sha_mismatch"]), (True, True))

    def test_7_the_head_comes_from_a_check_on_the_pr_and_survives_a_saved_state(self):
        check = {"event": "check_run", "payload": {"sender": {"login": "x"}, "check_run": {"status": "completed", "head_sha": H, "name": "Scan", "id": 5, "completed_at": "2026-11-27T08:30:00Z",
                 "conclusion": "success", "app": {"slug": "github-actions"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}
        out = []
        c = Collector(out.append)
        c.ingest(check)
        self.assertEqual(c.pr_head, {7: H})
        d = Collector(out.append)
        d.load_state(json.loads(json.dumps(c.state())))
        d.ingest(comment(body(FIRST)))
        self.assertEqual([e["head_sha"] for e in out if e["name"] == "MERGE_DEQUEUED"], [H])


    def test_8_a_late_check_on_an_older_head_does_not_move_the_pr_head_back(self):
        old = "9" * 40
        late = {"event": "check_run", "payload": {"sender": {"login": "x"}, "check_run": {"status": "completed", "head_sha": old, "name": "Scan", "id": 6, "completed_at": "2026-11-27T08:29:00Z",
                "conclusion": "success", "app": {"slug": "github-actions"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}
        out = collect([pr_seen(H), late, comment(body(FIRST))])
        self.assertEqual([e["head_sha"] for e in out if e["name"] == "MERGE_DEQUEUED"], [H])


    def test_9_a_dequeue_without_a_failed_check_on_its_draft_is_interrupted_not_red_and_is_queued_again(self):
        ev = merge_path.engine_events(collect([pr_seen(), draft_pr(), comment(body(FIRST))]))
        self.assertEqual([x["type"] for x in ev], ["MERGE_INTERRUPTED"])
        x = ev[0]
        self.assertEqual((x["head_sha"], x["ticket"], x["pr"], x["dequeue_code"], x["left_at"]), (H, "9", 7, "CHECKS_INTERRUPTED", FIRST["left_at"]))
        got = decider.decide(QA, x)
        self.assertEqual(got["state"]["state"], "4")      # no Rework: the stage machine has no row for it and leaves the ticket in stage 4
        order = merge_path.requeue_order(x, QA, held=set())
        self.assertEqual((order["kind"], order["ticket"], order["pr"], order["head_sha"]), ("QUEUE_AGAIN", "9", 7, H))
        self.assertIsNone(merge_path.requeue_order(x, QA, held={order["key"]}))      # the same interruption is never ordered twice
        later = dict(x, left_at=SECOND["left_at"])
        self.assertNotEqual(merge_path.requeue_order(later, QA, held={order["key"]})["key"], order["key"])      # a later interruption of the same head is
        self.assertIsNone(merge_path.requeue_order(x, dict(QA, state="5"), held=set()))      # only a ticket in stage 4
        self.assertIsNone(merge_path.requeue_order(x, dict(QA, work="held"), held=set()))

    def test_10_only_a_failed_check_of_this_prs_draft_inside_the_queue_entry_makes_it_red(self):
        def types(*items):
            return [x["type"] for x in merge_path.engine_events(collect([pr_seen(), draft_pr()] + list(items) + [comment(body(FIRST))]))]
        self.assertEqual(types(draft_check()), ["MERGE_FAILED"])
        self.assertEqual(types(draft_check(conclusion="cancelled")), ["MERGE_INTERRUPTED"])      # a cancelled job is not a failure
        self.assertEqual(types(draft_check(conclusion="success")), ["MERGE_INTERRUPTED"])
        self.assertEqual(types(draft_check(at="2026-11-27T08:33:00Z")), ["MERGE_INTERRUPTED"])      # before the entry was queued (an older run)
        self.assertEqual(types(draft_check(at="2026-11-27T08:34:03Z")), ["MERGE_INTERRUPTED"])      # after it left
        self.assertEqual(types(draft_check(number=8, branch="row-9")), ["MERGE_FAILED"])      # the link is the draft PR's title, not the branch name of the check
        other = collect([pr_seen(), draft_pr(number=10, target=99), draft_check(number=10), comment(body(FIRST))])      # the draft of another PR
        self.assertEqual([x["type"] for x in merge_path.engine_events(other)], ["MERGE_INTERRUPTED"])
        self.assertEqual([x["type"] for x in merge_path.engine_events(collect([pr_seen(), draft_check(), comment(body(FIRST))]))], ["MERGE_INTERRUPTED"])      # a failed check of a PR not known as a draft
        reordered = collect([pr_seen(), draft_pr(), comment(body(FIRST)), draft_check()])      # the check reported after the comment
        self.assertEqual([x["type"] for x in merge_path.engine_events(reordered)], ["MERGE_FAILED"])

    def test_11_the_collector_links_a_check_on_a_merge_queue_draft_to_the_pr_it_tests_and_keeps_the_link_in_its_state(self):
        out = []
        c = Collector(out.append)
        for i in (pr_seen(), draft_pr(), draft_check(), {"event": "check_run", "payload": {"sender": {"login": "x"}, "check_run": {"status": "completed", "head_sha": H, "name": "Scan", "id": 7,
                  "completed_at": "2026-11-27T08:29:00Z", "conclusion": "success", "app": {"slug": "github-actions"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}):
            c.ingest(i)
        got = {e["pr"]: (e["queue_pr"], e["finished_utc"]) for e in out if e["name"] == "CI_RESULT"}
        self.assertEqual(got, {8: (7, "2026-11-27T08:33:58Z"), 7: (None, "2026-11-27T08:29:00Z")})
        d = Collector(out.append)
        d.load_state(json.loads(json.dumps(c.state())))
        self.assertEqual(d.draft_of, {8: 7})
        self.assertEqual(Collector(out.append).draft_of, {})


    def test_12_the_window_is_inclusive_to_the_second_a_stale_failure_does_not_count_and_a_bad_time_is_not_a_failure(self):
        def types(*items):
            return [x["type"] for x in merge_path.engine_events(collect([pr_seen(), draft_pr()] + list(items) + [comment(body(FIRST))]))]
        self.assertEqual(types(draft_check(at="2026-11-27T08:34:02Z")), ["MERGE_FAILED"])      # the second it left (times are cut to whole seconds)
        self.assertEqual(types(draft_check(at="2026-11-27T08:33:14Z")), ["MERGE_FAILED"])      # the second it was queued
        newer_green = draft_check(conclusion="success", at="2026-11-27T08:33:59Z", run=102)      # a newer run of the same check on the same head passed: the older failure is stale
        self.assertEqual(types(newer_green, draft_check()), ["MERGE_INTERRUPTED"])
        bad = {"name": "MERGE_DEQUEUED", "dequeue_code": "CHECKS_INTERRUPTED", "pr": 7, "queued_at": None, "left_at": "not a time", "head_sha": H, "ticket": "9"}
        fail = {"name": "CI_RESULT", "result": "fail", "check": "ubuntu-24.04 · Python 3.x · named tests", "queue_pr": 7, "finished_utc": "2026-11-27T08:33:58Z", "stale": False}
        self.assertEqual([x["type"] for x in merge_path.engine_events([fail, bad])], ["MERGE_INTERRUPTED"])

    def test_13_only_a_merge_queue_branch_is_a_draft_a_pr_with_such_a_title_is_a_pr(self):
        look_alike = {"event": "pull_request", "payload": {"action": "synchronize", "sender": {"login": "x"}, "pull_request": {
            "number": 8, "state": "open", "head": {"sha": "e" * 40, "ref": "row-9"}, "title": "merge queue: checking #7 on main", "updated_at": "2026-11-27T08:30:00Z"}}}
        out = []
        c = Collector(out.append)
        c.ingest(look_alike)
        self.assertEqual((c.draft_of, c.pr_head), ({}, {8: "e" * 40}))
        c.ingest(draft_pr(9))
        self.assertEqual((c.draft_of, c.pr_head), ({9: 7}, {8: "e" * 40}))      # a draft's own head is not kept as a PR head


    def test_14_only_a_failed_check_behind_tests_passed_makes_it_red_not_scan_or_the_advisory_screenshots(self):
        """Parker 27-11 13:04: Scan fails on EVERY Mergify draft (its committer is not a no-reply address) and Screenshots (Argos, advisory) fails too; neither is behind 'Tests passed'."""
        def types(*items):
            return [x["type"] for x in merge_path.engine_events(collect([pr_seen(), draft_pr()] + list(items) + [comment(body(FIRST))]))]
        scan = draft_check(name="Scan", at="2026-11-27T08:33:40Z", run=201)
        argos = draft_check(name="Screenshots (Argos, advisory)", at="2026-11-27T08:33:41Z", run=202)
        guard = draft_check(name="bifrost-point-map", at="2026-11-27T08:33:42Z", run=203)
        self.assertEqual(types(scan, argos, guard), ["MERGE_INTERRUPTED"])
        self.assertEqual(types(scan, argos, draft_check()), ["MERGE_FAILED"])      # the real 'named tests' failure still counts, next to the noise
        for name in ("ubuntu-24.04 · Python 3.x · shard 4/10", "ubuntu-24.04 · Python 3.9 · compile check", "Plan"):
            self.assertEqual(types(draft_check(name=name, run=300)), ["MERGE_FAILED"], name)
        self.assertEqual(types(draft_check(name="macos-latest · Mac smoke set", run=301)), ["MERGE_INTERRUPTED"])      # macOS never blocks (Alan 23-11)


if __name__ == "__main__":
    unittest.main()
