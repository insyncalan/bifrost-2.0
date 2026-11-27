"""P7 D2 (red half): a red combined run is not a failed 'Tests passed' on Mergify's draft. Real runs (clark#2507, 27-11): the draft's test job failed, Mergify
left the queue 4-8 s later and its bot comment on the PR says state "dequeued", dequeue_reason.code CHECKS_INTERRUPTED; 'Tests passed' never reported a fail.
So the collector names the bot comment's dequeue as MERGE_DEQUEUED and merge_path turns CHECKS_INTERRUPTED into MERGE_FAILED red (-> Rework).
LIMIT: CHECKS_INTERRUPTED is the only dequeue code seen; any other code is recorded (MERGE_DEQUEUED) and NOT turned into a red (nothing guessed).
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


def collect(items):
    out = []
    c = Collector(out.append)
    for i in items:
        c.ingest(i)
    return out


class P7Dequeue(unittest.TestCase):
    def test_1_a_bot_dequeue_for_checks_interrupted_is_a_red_run_and_goes_to_rework(self):
        out = collect([pr_seen(), comment(body(FIRST))])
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
        two = collect([pr_seen(), comment(body(FIRST, SECOND))])
        self.assertEqual(len([e for e in two if e["name"] == "MERGE_DEQUEUED"]), 2)
        again = collect([pr_seen(), comment(body(FIRST)), comment(body(FIRST), action="created"), comment(body(FIRST), cid=2)])
        self.assertEqual(len([e for e in again if e["name"] == "MERGE_DEQUEUED"]), 1)
        self.assertEqual(len([x for x in merge_path.engine_events(two) if x["type"] == "MERGE_FAILED"]), 2)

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
        out = collect([comment(body(FIRST))])
        failed = [x for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"]
        self.assertEqual([(x["head_sha"], x["ticket"]) for x in failed], [(None, "9")])


    def test_6_a_pass_for_a_head_is_voided_by_its_dequeue(self):
        passed = {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": "pass", "head_sha": H, "ticket": "9"}
        merged = {"name": "MERGED", "head_sha": H, "evidence": "d" * 40, "ticket": "9", "actor": "mergify[bot]"}
        dq = collect([pr_seen(), comment(body(FIRST))])[-1]
        got = [e for e in merge_path.engine_events([passed, dq, merged]) if e["type"] == "MERGED"][0]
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


if __name__ == "__main__":
    unittest.main()
