"""P7 D2, QUEUE_AGAIN executor (Wanda 27-11 14:40). merge_path.requeue_order gives an order QUEUE_AGAIN when a run was interrupted (nothing failed on its draft); this executes it: tick the box
'Requeue this pull request' in Mergify's bot comment, as done by hand on clark#2507 at 12:37 (diff: that one line, '[ ]' -> '[x]'; PATCH issues/comments/<id> with the full body).
The tests run on a FAKE queue (FakeGitHub): no live call. The comment text is REAL: tests/fixtures/mergify_dequeued_clark_2507.md is the bot comment as it was before the tick (Dum-E's stored
copy of clark#2507 comment 7213662373; the repo owner's name replaced by OWNER).
LIMIT: only the 'dequeued' comment of Mergify has this box; the wording is Mergify's and may change: a comment without the box is NOT ticked (result 'no_box'), nothing is guessed."""
import os
import unittest

from bifrost import queue_again

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = open(os.path.join(HERE, "fixtures", "mergify_dequeued_clark_2507.md"), encoding="utf-8").read()
BOX = "- [ ] Requeue this pull request <!-- mergify:queue-control:requeue -->"
H = "a" * 40
ORDER = {"kind": "QUEUE_AGAIN", "ticket": "9", "pr": 7, "head_sha": H, "key": "queue-again:9:%s:2026-11-27T08:34:02.616981+00:00" % H}


class FakeGitHub:
    """The part of GitHub the executor uses, in memory. Mergify's reaction to a tick can be switched on (it replaces the box by 'Requeue requested')."""

    def __init__(self, comments, head=H, state="open", react=True, repo="OWNER/clark"):
        self.repo, self.head, self.state, self.react = repo, head, state, react
        self.comments = [dict(c) for c in comments]
        self.calls = []

    def pr(self, repo, number):
        self.calls.append(("pr", repo, number))
        return {"number": number, "state": self.state, "head": {"sha": self.head}}

    def comments_of(self, repo, number):
        self.calls.append(("comments", repo, number))
        return [dict(c) for c in self.comments]

    def edit_comment(self, repo, comment_id, body):
        self.calls.append(("edit", repo, comment_id))
        for c in self.comments:
            if c["id"] == comment_id:
                c["body"] = body
                if self.react:
                    c["body"] = body.replace("- [x] Requeue this pull request <!-- mergify:queue-control:requeue -->", "Requeue requested.")
        return {"id": comment_id}


def bot(cid, body, login="mergify[bot]"):
    return {"id": cid, "user": {"login": login}, "body": body}


class P7QueueAgain(unittest.TestCase):
    def test_1_the_box_is_ticked_on_the_real_comment_and_nothing_else_changes(self):
        gh = FakeGitHub([bot(7213662373, REAL)], react=False)
        res = queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual((res["ok"], res["comment_id"], res["status"]), (True, 7213662373, "ticked"))
        new = gh.comments[0]["body"]
        self.assertEqual(new, REAL.replace(BOX, BOX.replace("[ ]", "[x]")))      # the one line, like the hand edit of 12:37
        self.assertEqual(len([c for c in gh.calls if c[0] == "edit"]), 1)
        self.assertEqual(new.count("- [ ]"), REAL.count("- [ ]") - 1)      # the merge conditions' boxes stay unticked

    def test_2_mergifys_answer_is_read_back_and_a_box_that_is_still_there_is_not_ok(self):
        ok = queue_again.execute(ORDER, FakeGitHub([bot(1, REAL)], react=True), "OWNER/clark")
        self.assertEqual((ok["ok"], ok["status"]), (True, "requeue_requested"))
        stuck = queue_again.execute(ORDER, FakeGitHub([bot(1, REAL)], react=False), "OWNER/clark")      # ticked, Mergify has not answered (yet)
        self.assertEqual((stuck["ok"], stuck["status"]), (True, "ticked"))
        lost = FakeGitHub([bot(1, REAL)], react=False)
        lost.edit_comment = lambda repo, cid, body: {"id": cid}      # the edit did not take
        res = queue_again.execute(ORDER, lost, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "edit_not_seen"))

    def test_3_only_mergifys_own_comment_with_the_box_is_edited_and_the_newest_one_wins(self):
        other = bot(5, REAL, login="someone")      # a person pasting the same text is not Mergify
        gh = FakeGitHub([other])
        res = queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "no_box"))
        self.assertFalse([c for c in gh.calls if c[0] == "edit"])
        two = FakeGitHub([bot(10, REAL), bot(20, REAL)], react=False)
        res = queue_again.execute(ORDER, two, "OWNER/clark")
        self.assertEqual(res["comment_id"], 20)
        self.assertIn(BOX, two.comments[0]["body"])      # the older comment is not touched

    def test_4_a_comment_that_is_not_dequeued_gets_no_tick(self):
        checking = REAL.replace('"state": "dequeued"', '"state": "checking"')
        gh = FakeGitHub([bot(1, checking)])
        res = queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "not_dequeued"))
        self.assertFalse([c for c in gh.calls if c[0] == "edit"])
        no_payload = FakeGitHub([bot(1, REAL.split("-*- Mergify Payload -*-")[0] + REAL.split("-*- Mergify Payload End -*-")[1])])
        self.assertEqual(queue_again.execute(ORDER, no_payload, "OWNER/clark")["status"], "not_dequeued")      # a payload that is not there is not read as dequeued

    def test_5_the_order_is_for_this_head_and_an_open_pr(self):
        moved = FakeGitHub([bot(1, REAL)], head="b" * 40)      # a new push: the order was for another head, the PR is not queued 'as it is'
        res = queue_again.execute(ORDER, moved, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "head_changed"))
        self.assertFalse([c for c in moved.calls if c[0] == "edit"])
        for state in ("closed", "merged"):
            gh = FakeGitHub([bot(1, REAL)], state=state)
            self.assertEqual(queue_again.execute(ORDER, gh, "OWNER/clark")["status"], "not_open")
            self.assertFalse([c for c in gh.calls if c[0] == "edit"])

    def test_6_a_wrong_order_is_refused_before_any_call(self):
        for bad in ({}, dict(ORDER, kind="QUEUE_LABEL"), dict(ORDER, pr=None), dict(ORDER, pr=0), dict(ORDER, pr=True), dict(ORDER, head_sha="short"), dict(ORDER, key="")):
            gh = FakeGitHub([bot(1, REAL)])
            res = queue_again.execute(bad, gh, "OWNER/clark")
            self.assertEqual((res["ok"], res["status"]), (False, "bad_order"), bad)
            self.assertEqual(gh.calls, [])
        self.assertEqual(queue_again.execute(ORDER, FakeGitHub([]), "")["status"], "bad_order")      # no repo named

    def test_7_one_order_is_executed_once(self):
        done = set()
        gh = FakeGitHub([bot(1, REAL)], react=True)
        self.assertEqual(queue_again.execute(ORDER, gh, "OWNER/clark", done)["status"], "requeue_requested")
        self.assertEqual(done, {ORDER["key"]})
        again = queue_again.execute(ORDER, gh, "OWNER/clark", done)
        self.assertEqual((again["ok"], again["status"]), (True, "already_done"))
        self.assertEqual(len([c for c in gh.calls if c[0] == "edit"]), 1)
        failed = set()
        queue_again.execute(ORDER, FakeGitHub([]), "OWNER/clark", failed)
        self.assertEqual(failed, set())      # a refused or failed try is not recorded as done: it may be tried again

    def test_8_a_read_that_fails_is_not_checked_and_edits_nothing(self):
        class Broken(FakeGitHub):
            def comments_of(self, repo, number):
                raise OSError("network down")
        gh = Broken([bot(1, REAL)])
        res = queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "not_checked"))
        self.assertIn("network down", res["reason"])
        self.assertFalse([c for c in gh.calls if c[0] == "edit"])

    def test_9_the_edit_changes_only_the_box_line_crlf_and_trailing_spaces_included(self):
        body = REAL.replace("\n", "\r\n").replace(BOX, BOX + "  ")
        gh = FakeGitHub([bot(1, body)], react=False)
        queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual(gh.comments[0]["body"], body.replace("- [ ] Requeue this pull request", "- [x] Requeue this pull request"))


    def test_10_two_boxes_in_one_comment_are_not_guessed_and_a_comment_that_vanishes_is_not_seen(self):
        two = REAL.replace("</details>", BOX + "\n</details>")
        gh = FakeGitHub([bot(1, two)])
        res = queue_again.execute(ORDER, gh, "OWNER/clark")
        self.assertEqual((res["ok"], res["status"]), (False, "no_box"))
        self.assertFalse([c for c in gh.calls if c[0] == "edit"])
        gone = FakeGitHub([bot(1, REAL)])
        gone.edit_comment = lambda repo, cid, body: gone.comments.clear()      # the comment is gone after the edit
        self.assertEqual(queue_again.execute(ORDER, gone, "OWNER/clark")["status"], "edit_not_seen")


    def test_11_a_box_that_is_still_unticked_is_not_ok_even_when_the_text_says_requeue_requested(self):
        odd = FakeGitHub([bot(1, REAL)])
        odd.edit_comment = lambda repo, cid, body: odd.comments[0].update(body=REAL + "\nRequeue requested.")      # the tick was undone
        self.assertEqual(queue_again.execute(ORDER, odd, "OWNER/clark")["status"], "edit_not_seen")


if __name__ == "__main__":
    unittest.main()
