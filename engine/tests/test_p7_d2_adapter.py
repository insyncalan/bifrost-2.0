"""P7 D2 adapter: bifrost/gh_dume.py DumeGh(transport) is the `gh` of the QUEUE_AGAIN executor (pr, comments_of, edit_comment) on Dum-E requests, and bifrost/tick_cli.py
starts the tick with it ONLY when the flag --executor-live is given. The transport here is a FAKE (op, args) -> Dum-E result: no Dum-E call, no GitHub call, the real transport is never called.
Dum-E ops used: pr.get (READ, exists), issue.comments.list (READ, exists), issue.comment.edit (WRITE, exists in dume_queue.py, allowed for two named roles only).
The reply shapes are the REAL Dum-E ones as reported (not read here, not run live): pr.get detail {pr:{state, head_sha, merged, mergeable, ...}}, issue.comments.list detail {count, ids, last:[{id, user, body, ...}]}."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
from tests.test_p7_queue_again import REAL, ORDER, H

REPO = "insyncalan/clark"
TICKED = REAL.replace("- [ ] Requeue this pull request <!-- mergify:queue-control:requeue -->", "- [x] Requeue this pull request <!-- mergify:queue-control:requeue -->")


def done(detail):
    return {"status": "done", "op": "x", "repo": "code", "target": "7", "key": "k", "detail": detail}


PRD = {"number": 7, "title": "t", "state": "open", "draft": False, "head_sha": H, "head_ref": "b", "base_ref": "main", "mergeable": True, "mergeable_state": "clean",
       "created_at": "c", "labels": ["x"], "updated_at": "u", "closed_at": None, "merged_at": None, "merge_commit_sha": None, "html_url": "h", "merged": False, "body_len": 3, "body_head": "abc", "store": "s"}


def pr_reply(**kw):
    return done({"pr": dict(PRD, **kw), "store": "s"})


def crow(cid=7213662373, user="mergify[bot]", body=REAL):
    return {"id": cid, "user": user, "created_at": "c", "updated_at": "u", "body": body, "url": "x"}


def comments_reply(rows=None, count=None, ids=None):
    rows = [crow()] if rows is None else rows
    count = len(rows) if count is None else count
    return done({"issue": 7, "count": count, "pages": 1, "complete": count == len(rows), "store": "s", "ids": [r["id"] for r in rows] if ids is None else ids, "last": rows})


class Fake:
    def __init__(self, replies=None, boom=None):
        self.replies, self.boom, self.calls = replies or {}, boom, []

    def __call__(self, op, args):
        self.calls.append((op, args))
        if self.boom:
            raise self.boom
        r = self.replies[op]
        return r(op, args) if callable(r) else r


class P7D2Adapter(unittest.TestCase):
    def setUp(self):
        from bifrost import gh_dume
        self.m = gh_dume

    def gh(self, **kw):
        t = Fake(**kw)
        return self.m.DumeGh(t), t

    def test_1_pr_happy_path_gives_only_the_checked_fields(self):
        gh, t = self.gh(replies={"pr.get": pr_reply()})
        self.assertEqual(gh.pr(REPO, 7), {"state": "open", "head": {"sha": H}, "merged": False, "mergeable": True, "mergeable_state": "clean"})
        self.assertEqual(t.calls, [("pr.get", {"repo": "code", "target": "7", "payload": {}})])

    def test_2_comments_happy_path_with_the_real_comment(self):
        gh, t = self.gh(replies={"issue.comments.list": comments_reply()})
        got = gh.comments_of(REPO, 7)
        self.assertEqual(got, [{"id": 7213662373, "user": {"login": "mergify[bot]"}, "body": REAL}])
        self.assertEqual(t.calls, [("issue.comments.list", {"repo": "code", "target": "7", "payload": {}})])

    def test_3_edit_passes_exactly_the_one_id_and_the_one_body(self):
        gh, t = self.gh(replies={"issue.comment.edit": done({"id": 7213662373})})
        gh.edit_comment(REPO, 7213662373, TICKED)
        self.assertEqual(t.calls, [("issue.comment.edit", {"repo": "code", "target": "7213662373", "payload": {"body": TICKED}})])

    def test_4_malformed_pr_replies_raise_never_a_guess(self):
        bads = [None, [], "x", {}, {"status": "failed", "detail": {"error": "e"}}, {"status": "done"}, done(None), done([]), done({}), done({"pr": None}), done({"pr": {}})]
        bads += [pr_reply(state="merged"), pr_reply(state=1), pr_reply(head_sha="abc"), pr_reply(head_sha=5), pr_reply(head_sha=None), pr_reply(merged="no"), pr_reply(merged=None)]
        bads += [done({"pr": {k: v for k, v in PRD.items() if k != k2}}) for k2 in ("state", "head_sha", "merged")]
        bads += [done({"pr": dict(PRD, mergeable="yes")})]
        for bad in bads:
            gh, _ = self.gh(replies={"pr.get": bad})
            with self.assertRaises(self.m.DumeGhError, msg=repr(bad)):
                gh.pr(REPO, 7)

    def test_4b_mergeable_none_is_passed_as_none_not_an_error(self):
        gh, _ = self.gh(replies={"pr.get": pr_reply(mergeable=None)})
        self.assertIsNone(gh.pr(REPO, 7)["mergeable"])

    def test_5_malformed_comment_replies_raise_never_a_guess(self):
        row = crow(1, body="b")

        def d(**kw):
            base = {"count": 1, "ids": [1], "last": [row]}
            base.update(kw)
            return done(base)
        bads = [None, {"status": "done"}, done({}), d(last="x"), d(last=None), d(count="1"), d(count=True), d(count=-1), d(count=0), d(ids="x"), d(ids=[None]),
                d(last=[None]), d(last=[dict(row, id="1")]), d(last=[dict(row, id=True)]), d(last=[dict(row, id=0)]), d(last=[dict(row, user=None)]), d(last=[dict(row, user={"login": "a"})]),
                d(last=[dict(row, body=None)]), d(last=[{k: v for k, v in row.items() if k != "body"}]), d(last=[{k: v for k, v in row.items() if k != "user"}]), d(count=2, ids=[1, 1], last=[row, row])]
        for bad in bads:
            gh, _ = self.gh(replies={"issue.comments.list": bad})
            with self.assertRaises(self.m.DumeGhError, msg=repr(bad)):
                gh.comments_of(REPO, 7)

    def test_6_extra_fields_are_not_passed_on(self):
        gh, _ = self.gh(replies={"issue.comments.list": comments_reply([dict(crow(2, "a", "b"), reactions={})])})
        self.assertEqual(gh.comments_of(REPO, 7), [{"id": 2, "user": {"login": "a"}, "body": "b"}])
        gh, _ = self.gh(replies={"pr.get": pr_reply()})
        self.assertEqual(set(gh.pr(REPO, 7)), {"state", "head", "merged", "mergeable", "mergeable_state"})

    def test_12_mergeable_state_is_passed_when_present(self):
        for ms in ("clean", "dirty", "unknown"):
            gh, _ = self.gh(replies={"pr.get": pr_reply(mergeable_state=ms)})
            self.assertEqual(gh.pr(REPO, 7)["mergeable_state"], ms)

    def test_12b_absent_when_the_reply_has_none(self):
        gh, _ = self.gh(replies={"pr.get": done({"pr": {k: v for k, v in PRD.items() if k != "mergeable_state"}, "store": "s"})})
        self.assertEqual(gh.pr(REPO, 7), {"state": "open", "head": {"sha": H}, "merged": False, "mergeable": True})
        self.assertNotIn("mergeable_state", gh.pr(REPO, 7))

    def test_6b_a_short_list_with_the_mergify_comment_returns_what_last_holds(self):
        reply = comments_reply([crow(5, "someone", "hi"), crow()], count=9, ids=list(range(1, 8)) + [5, 7213662373])
        gh, _ = self.gh(replies={"issue.comments.list": reply})
        self.assertEqual([c["id"] for c in gh.comments_of(REPO, 7)], [5, 7213662373])

    def test_6c_a_short_list_without_the_mergify_comment_raises_never_no_box(self):
        from bifrost import queue_again
        reply = comments_reply([crow(5, "someone", "hi")], count=9)
        gh, _ = self.gh(replies={"pr.get": pr_reply(), "issue.comments.list": reply})
        with self.assertRaises(self.m.DumeGhError) as c:
            gh.comments_of(REPO, 7)
        self.assertIn("incomplete", str(c.exception))
        res = queue_again.execute(ORDER, gh, REPO)
        self.assertEqual((res["ok"], res["status"]), (False, "not_checked"))
        # a complete list without the comment is a real, final no_box
        gh, _ = self.gh(replies={"pr.get": pr_reply(), "issue.comments.list": comments_reply([crow(5, "someone", "hi")])})
        self.assertEqual(queue_again.execute(ORDER, gh, REPO)["status"], "no_box")

    def test_7_a_transport_that_raises_gives_the_error_in_every_method(self):
        gh, t = self.gh(boom=OSError("nats down"))
        for fn in (lambda: gh.pr(REPO, 7), lambda: gh.comments_of(REPO, 7), lambda: gh.edit_comment(REPO, 5, TICKED)):
            with self.assertRaises(self.m.DumeGhError) as c:
                fn()
            self.assertIn("nats down", str(c.exception))
        self.assertEqual(len(t.calls), 3)            # one try each, no retry

    def test_8_a_failed_edit_raises_and_is_not_repeated(self):
        for r in ({"status": "failed", "detail": {"error": "403"}}, {"status": "invalid"}, None, {"status": "queued"}):
            gh, t = self.gh(replies={"issue.comment.edit": r})
            with self.assertRaises(self.m.DumeGhError):
                gh.edit_comment(REPO, 5, TICKED)
            self.assertEqual(len(t.calls), 1)

    def test_9_the_adapter_edits_only_a_ticked_mergify_comment_and_checks_its_arguments(self):
        gh, t = self.gh(replies={"issue.comment.edit": done({})})
        for cid, body in ((5, "hello"), (5, REAL), (5, ""), (5, None), (0, TICKED), (True, TICKED), ("5", TICKED), (5, TICKED.replace("Mergify Payload", "Other"))):
            with self.assertRaises(self.m.DumeGhError, msg=repr((cid, body))):
                gh.edit_comment(REPO, cid, body)
        self.assertEqual(t.calls, [])

    def test_10_a_repo_that_is_not_ours_is_refused_before_any_call(self):
        gh, t = self.gh(replies={"pr.get": pr_reply()})
        for repo in ("someone/else", "", None, "insyncalan/clark2"):
            with self.assertRaises(self.m.DumeGhError):
                gh.pr(repo, 7)
        with self.assertRaises(self.m.DumeGhError):
            gh.pr(REPO, True)
        self.assertEqual(t.calls, [])

    def test_11_the_executor_through_the_adapter_ticks_once_and_a_failed_edit_is_not_checked(self):
        from bifrost import queue_again
        state = {"body": REAL, "edits": 0}

        def comments(op, args):
            return comments_reply([crow(body=state["body"])])

        def edit(op, args):
            state["edits"] += 1
            state["body"] = args["payload"]["body"].replace("- [x] Requeue this pull request <!-- mergify:queue-control:requeue -->", "Requeue requested.")
            return done({})
        gh, t = self.gh(replies={"pr.get": pr_reply(), "issue.comments.list": comments, "issue.comment.edit": edit})
        res = queue_again.execute(ORDER, gh, REPO)
        self.assertEqual((res["ok"], res["status"], state["edits"]), (True, "requeue_requested", 1))
        state.update(body=REAL, edits=0)
        gh2, t2 = self.gh(replies={"pr.get": pr_reply(), "issue.comments.list": comments, "issue.comment.edit": {"status": "failed", "detail": {"error": "403"}}})
        res = queue_again.execute(dict(ORDER, key="k2"), gh2, REPO)
        self.assertEqual((res["ok"], res["status"]), (False, "not_checked"))
        self.assertEqual(len([c for c in t2.calls if c[0] == "issue.comment.edit"]), 1)


class P7D2Clock(unittest.TestCase):
    def setUp(self):
        from bifrost import tick_cli
        self.m = tick_cli
        self.seen = []
        self.m_main = lambda argv, gh=None: self.seen.append((list(argv), gh)) or 0

    def run_cli(self, argv, transport=None):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = self.m.main(argv, tick_main=self.m_main, make_transport=(lambda: transport) if transport else None)
        return code, err.getvalue()

    def test_1_no_live_flag_no_gh(self):
        code, _ = self.run_cli(["l.db", "--repo", "r", "--bundles", "b"])
        self.assertEqual((code, self.seen), (0, [(["l.db", "--repo", "r", "--bundles", "b"], None)]))

    def test_2_no_live_flag_keeps_the_gh_repo_but_gives_no_gh(self):
        self.run_cli(["l.db", "--repo", "r", "--bundles", "b", "--gh-repo", REPO])
        self.assertIsNone(self.seen[0][1])

    def test_3_live_flag_with_gh_repo_gives_a_DumeGh_and_the_flag_is_not_passed_on(self):
        from bifrost import gh_dume
        self.run_cli(["l.db", "--repo", "r", "--bundles", "b", "--gh-repo", REPO, "--executor-live"], transport=Fake())
        argv, gh = self.seen[0]
        self.assertIsInstance(gh, gh_dume.DumeGh)
        self.assertNotIn("--executor-live", argv)
        self.assertIn(REPO, argv)

    def test_4_live_flag_without_gh_repo_exits_2_and_runs_nothing(self):
        code, err = self.run_cli(["l.db", "--repo", "r", "--bundles", "b", "--executor-live"], transport=Fake())
        self.assertEqual((code, self.seen), (2, []))
        self.assertIn("--gh-repo", err)

    def test_5_the_default_tick_says_not_live_and_the_flag_is_set_nowhere_in_the_repo(self):
        import subprocess
        root = ENGINE.parent
        files = subprocess.run(["git", "-C", str(root), "grep", "-l", "executor-live"], capture_output=True, text=True).stdout.split()
        self.assertTrue(set(files) <= {"engine/bifrost/tick_cli.py", "engine/tests/test_p7_d2_adapter.py", "docs/p3-clock/install.md"}, files)
        for f in files:
            if f.startswith("docs/"):
                self.assertNotRegex(open(root / f).read(), r"(?m)^\d.*executor-live")       # no cron line of the repo carries it

    def test_6_the_real_transport_is_not_built_without_the_flag(self):
        built = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.m.main(["l.db", "--repo", "r", "--bundles", "b", "--gh-repo", REPO], tick_main=self.m_main, make_transport=lambda: built.append(1))
        self.assertEqual(built, [])


if __name__ == "__main__":
    unittest.main()
