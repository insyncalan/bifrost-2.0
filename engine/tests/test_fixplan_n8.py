"""Fix plan N8 (=C7): the pre-CI result is recorded per head, without a hook edit: tools/pre_ci.py --post writes the 'tests run' record through Dum-E (a stub sender here, the real Dum-E is never called).
The record is one comment line `PRE-CI <40 hex head> pass|fail`; exit_check refuses a head with no record (or a record of another head, or a malformed one) and passes once it exists."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "engine"))
import pre_ci  # noqa: E402
from bifrost import exit_check  # noqa: E402

H1, H2 = "a" * 40, "b" * 40
BOT = "dume-bot"
ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")


def cm(head, result, user=BOT, body=None):
    return {"id": 1, "user": {"login": user}, "body": body if body is not None else "PRE-CI %s %s" % (head, result)}


class Sender:
    def __init__(self, reply=None, boom=None):
        self.calls, self.reply, self.boom = [], reply if reply is not None else {"status": "done"}, boom

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        if self.boom:
            raise self.boom
        return self.reply


def facts_for(head, rec):
    return {"ticket": "7", "head": head, "ready_for_qa": {"head": head, "pr": 5, "ticket": "7", "actor": "x", "time": "t"}, "named_tests": ["tests/a.py::test_x"],
            "tests_in_change": ["tests/a.py::test_x"], "tests_changed": ["tests/a.py::test_x"], "pre_ci": rec, "scan": {"head": head, "result": "clean"}}


class RecordBody(unittest.TestCase):
    def test_good(self):
        self.assertEqual(pre_ci.record_body(H1, "pass"), "PRE-CI %s pass" % H1)
        self.assertEqual(pre_ci.record_body(H1, "fail"), "PRE-CI %s fail" % H1)

    def test_bad_head_refused(self):
        for h in (None, True, 5, float("nan"), "", "a" * 39, "a" * 41, "A" * 40, H1 + "\n", "g" * 40, ["a" * 40], b"a" * 40, "a" * 10 ** 6):
            with self.assertRaises(ValueError, msg=repr(h)[:30]):
                pre_ci.record_body(h, "pass")

    def test_bad_result_refused(self):
        for r in ("not_checked", "PASS", "", None, True, 1, float("nan"), ["pass"], "pass\n", "pass fail"):
            with self.assertRaises(ValueError, msg=repr(r)):
                pre_ci.record_body(H1, r)


class Post(unittest.TestCase):
    def test_sends_one_comment_through_dume(self):
        s = Sender()
        pre_ci.post_record(s, "12", H1, "pass")
        self.assertEqual(len(s.calls), 1)
        a, k = s.calls[0]
        self.assertEqual(a[0], "issue.comment")
        self.assertEqual(a[1], "insyncalan/bifrost-2.0")
        self.assertEqual(a[2], "12")
        self.assertEqual(a[3], {"body": "PRE-CI %s pass" % H1})
        self.assertIn(H1, a[5])      # the dedup key holds the whole head

    def test_noop_counts_as_sent(self):
        pre_ci.post_record(Sender({"status": "noop"}), "12", H1, "fail")

    def test_not_done_is_refused(self):
        for reply in ({"status": "queued"}, {"status": "error"}, {}, None, "done", 5, {"status": True}, [], float("nan")):
            s = Sender()
            s.reply = reply
            with self.assertRaises(RuntimeError, msg=repr(reply)):
                pre_ci.post_record(s, "12", H1, "pass")

    def test_sender_raising_is_runtime_error(self):
        with self.assertRaises(RuntimeError):
            pre_ci.post_record(Sender(boom=OSError("x")), "12", H1, "pass")

    def test_bad_pr_never_sends(self):
        for pr in (None, True, 12, "", "0", "-1", "1\n", "0x1", "1 2", "9" * 12, "１２", "a"):
            s = Sender()
            with self.assertRaises(ValueError, msg=repr(pr)):
                pre_ci.post_record(s, pr, H1, "pass")
            self.assertEqual(s.calls, [], repr(pr))

    def test_bad_head_or_result_never_sends(self):
        s = Sender()
        for h, r in ((H1[:39], "pass"), (H1, "not_checked"), (None, "pass")):
            with self.assertRaises(ValueError):
                pre_ci.post_record(s, "12", h, r)
        self.assertEqual(s.calls, [])


class Read(unittest.TestCase):
    def rd(self, comments, head=H1, authors=(BOT,)):
        return pre_ci.read_record(comments, head, authors)

    def test_found(self):
        self.assertEqual(self.rd([cm(H1, "pass")]), {"head": H1, "result": "pass"})
        self.assertEqual(self.rd([cm(H1, "fail")]), {"head": H1, "result": "fail"})

    def test_none_when_missing_or_other_head(self):
        self.assertIsNone(self.rd([]))
        self.assertIsNone(self.rd([cm(H2, "pass")]))

    def test_malformed_never_counts(self):
        for body in ("PRE-CI %s pass extra" % H1, "pre-ci %s pass" % H1, "PRE-CI %s PASS" % H1, "PRE-CI %s pass\nmore" % H1, "PRE-CI %s pass\n" % H1, "PRE-CI %s  pass" % H1,
                     "PRE-CI %s pass" % H1[:39], "PRE-CI %s pass" % H1.upper(), "see PRE-CI %s pass" % H1, "PRE-CI %s not_checked" % H1, "", "x" * 2 * 10 ** 6, "PRE-CI %s pass" % H1 + " " * 10 ** 6):
            self.assertIsNone(self.rd([cm(H1, "pass", body=body)]), body[:50])

    def test_junk_comments_skipped_not_crashing(self):
        junk = [None, 5, "x", [], {}, {"body": "PRE-CI %s pass" % H1}, {"user": None, "body": "PRE-CI %s pass" % H1}, {"user": {"login": 5}, "body": "PRE-CI %s pass" % H1},
                {"user": {"login": BOT}, "body": None}, {"user": {"login": BOT}, "body": ["PRE-CI %s pass" % H1]}, {"user": "dume-bot", "body": "PRE-CI %s pass" % H1}]
        self.assertIsNone(self.rd(junk))
        self.assertEqual(self.rd(junk + [cm(H1, "pass")]), {"head": H1, "result": "pass"})

    def test_non_list_comments_is_none(self):
        for c in (None, "x", 5, {"a": 1}, True, float("nan")):
            self.assertIsNone(self.rd(c), repr(c))

    def test_deep_comment_does_not_crash(self):
        d = x = {}
        for _ in range(5000):
            x["user"] = {}
            x = x["user"]
        self.assertIsNone(self.rd([d]))

    def test_login_case_is_ignored(self):
        self.assertEqual(self.rd([cm(H1, "pass", user="DUME-BOT")]), {"head": H1, "result": "pass"})

    def test_other_author_not_trusted(self):
        self.assertIsNone(self.rd([cm(H1, "pass", user="someone")]))

    def test_no_trusted_authors_means_none(self):
        for a in ((), [], None, "dume-bot", "", (None,), ("",), 5):
            self.assertIsNone(self.rd([cm(H1, "pass")], authors=a), repr(a))

    def test_fail_wins_over_pass_on_one_head(self):
        self.assertEqual(self.rd([cm(H1, "pass"), cm(H1, "fail")])["result"], "fail")
        self.assertEqual(self.rd([cm(H1, "fail"), cm(H1, "pass")])["result"], "fail")

    def test_bad_head_arg_is_none(self):
        for h in (None, "", "a" * 39, True, 5, float("nan"), H1.upper()):
            self.assertIsNone(self.rd([cm(H1, "pass")], head=h), repr(h))


class WithExitCheck(unittest.TestCase):
    """ACCEPT: exit_check refuses a head with no record and passes once it exists."""

    def check(self, head, rec):
        return exit_check.exit_check(facts_for(head, rec))

    def pre_ci_failures(self, got):
        return [f for f in got["failing"] if f["check"] == "pre_ci_green"]

    def test_refuses_without_record_then_passes_with_it(self):
        comments = []
        got = self.check(H1, pre_ci.read_record(comments, H1, (BOT,)))
        self.assertEqual(got["result"], "fail")
        self.assertTrue(self.pre_ci_failures(got))
        s = Sender()
        pre_ci.post_record(s, "5", H1, "pass")
        comments.append({"id": 2, "user": {"login": BOT}, "body": s.calls[0][0][3]["body"]})
        got = self.check(H1, pre_ci.read_record(comments, H1, (BOT,)))
        self.assertEqual(got["result"], "pass", got)

    def test_record_of_another_head_refused(self):
        got = self.check(H1, pre_ci.read_record([cm(H2, "pass")], H1, (BOT,)))
        self.assertTrue(self.pre_ci_failures(got))
        got = self.check(H1, {"head": H2, "result": "pass"})
        self.assertTrue(self.pre_ci_failures(got))

    def test_fail_record_refused(self):
        got = self.check(H1, pre_ci.read_record([cm(H1, "fail")], H1, (BOT,)))
        self.assertTrue(self.pre_ci_failures(got))


class Producer(unittest.TestCase):
    """The pre_ci fact exit_check reads is filled from the PR comments of the exact head: gh_facts keeps the PRE-CI comments, exit_facts.entry reads them with the trusted logins of the relay list (read_record.RELAY_LOGINS: dume, insyncalan)."""

    def entry(self, comments, tests="pass", key=True):
        import exit_facts
        g = {"ticket": "7", "pr": 5, "head_sha": H1, "head8": H1[:8], "read_at": "2026-12-03T00:00:00+04:00", "repo": "insyncalan/bifrost-2.0",
             "approvals": {"pr": 5, "sha": H1, "tests": tests, "scan": "pass", "read_approve_head": "not checked"}}
        if key:
            g["pre_ci_comments"] = comments
        sig = {"head": H1, "pr": 5, "ticket": "7", "actor": "x", "time": "t"}
        return exit_facts.entry("7", sig, g, "DoD-1 | a | tests/test_a.py::test_x", lambda h: ["tests/test_a.py::test_x"])

    def test_trusted_record_fills_pre_ci(self):
        for who in ("dume", "insyncalan", "DUME"):
            e = self.entry([cm(H1, "pass", user=who)])
            self.assertEqual(e["pre_ci"], {"head": H1, "result": "pass"}, who)

    def test_untrusted_author_is_not_checked(self):
        import exit_facts
        for who in ("someone", BOT, "dume2", "xdume"):
            with self.assertRaises(exit_facts.NotChecked, msg=who):
                self.entry([cm(H1, "pass", user=who)])

    def test_no_record_or_other_head_is_not_checked(self):
        import exit_facts
        for c in ([], [cm(H2, "pass", user="dume")], [cm(H1, "pass", user="dume", body="PRE-CI %s pass extra" % H1)]):
            with self.assertRaises(exit_facts.NotChecked):
                self.entry(c)

    def test_fail_on_a_head_is_never_overridden_by_a_later_pass(self):
        """design note: a fail on a head cannot be overridden by a later pass on the same head; a new head is required."""
        e = self.entry([cm(H1, "fail", user="dume"), cm(H1, "pass", user="dume")])
        self.assertEqual(e["pre_ci"]["result"], "fail")
        self.assertEqual(exit_check.exit_check(e)["result"], "fail")
        e = self.entry([cm(H1, "pass", user="dume")], tests="fail")
        self.assertEqual(e["pre_ci"]["result"], "fail")

    def test_without_the_key_the_check_run_still_decides(self):
        e = self.entry(None, key=False)
        self.assertEqual(e["pre_ci"], {"head": H1, "result": "pass"})

    def test_a_non_list_key_is_not_checked(self):
        import exit_facts
        for v in ("not checked", 5, {}, None):
            with self.assertRaises(exit_facts.NotChecked, msg=repr(v)):
                self.entry(v)

    def test_gh_facts_keeps_only_the_pre_ci_comments(self):
        from bifrost import gh_facts
        items = [cm(H1, "pass", user="dume"), {"user": {"login": "dume"}, "body": "hello"}, {"user": {}, "body": 5}, "x"]
        self.assertEqual(gh_facts._pre_ci_comments(items), [items[0]])
        self.assertEqual(gh_facts._pre_ci_comments({"last": items}), [items[0]])
        self.assertIsNone(gh_facts._pre_ci_comments(None))


class Main(unittest.TestCase):
    """--post through main(): steps are stubbed, the repo is a tmp git repo, the sender is a stub."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = os.path.join(cls.tmp.name, "clone")
        os.makedirs(cls.repo)
        for a in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", cls.repo, *a], check=True, capture_output=True, env=ENV)
        cls.head = subprocess.run(["git", "-C", cls.repo, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def facts(self, head=None, base=None):
        p = os.path.join(self.tmp.name, "facts.json")
        with open(p, "w") as f:
            json.dump({"head": head or self.head, "base_sha": base or H2}, f)
        return p

    def run_main(self, result, extra=("--post", "9"), head=None, sender=None):
        sender = Sender() if sender is None else sender
        st = pre_ci.Steps.__new__(pre_ci.Steps)
        dict.__init__(st, {"scan": {"result": result, "why": ""}})
        with mock.patch.object(pre_ci, "steps", return_value=(st, "1 file")), mock.patch("builtins.print"):
            rc = pre_ci.main([self.facts(head), "--repo", self.repo, "--no-gate", *extra], send=sender or None)
        return rc, sender

    def test_pass_posts_pass_record(self):
        rc, s = self.run_main("pass")
        self.assertEqual(rc, 0)
        self.assertEqual(len(s.calls), 1)
        self.assertEqual(s.calls[0][0][3], {"body": "PRE-CI %s pass" % self.head})

    def test_fail_posts_fail_record_rc1(self):
        rc, s = self.run_main("fail")
        self.assertEqual(rc, 1)
        self.assertEqual(s.calls[0][0][3], {"body": "PRE-CI %s fail" % self.head})

    def test_not_checked_posts_nothing_rc2(self):
        rc, s = self.run_main("not_checked")
        self.assertEqual(rc, 2)
        self.assertEqual(s.calls, [])

    def test_no_post_flag_never_sends(self):
        rc, s = self.run_main("pass", extra=())
        self.assertEqual(rc, 0)
        self.assertEqual(s.calls, [])

    def test_head_not_checked_out_refused(self):
        rc, s = self.run_main("pass", head=H1)
        self.assertEqual(rc, 2)
        self.assertEqual(s.calls, [])

    def test_bad_pr_refused_rc2(self):
        for pr in ("0", "x", "1\n", "-3", ""):
            rc, s = self.run_main("pass", extra=("--post", pr))
            self.assertEqual(rc, 2, pr)
            self.assertEqual(s.calls, [], pr)

    def test_post_without_value_rc2(self):
        rc, s = self.run_main("pass", extra=("--post",))
        self.assertEqual(rc, 2)
        self.assertEqual(s.calls, [])

    def test_sender_failure_is_rc2_never_a_pass(self):
        for sender in (Sender({"status": "error"}), Sender(boom=RuntimeError("x")), Sender({"status": "queued"})):
            rc, _ = self.run_main("pass", sender=sender)
            self.assertEqual(rc, 2)
            rc, _ = self.run_main("fail", sender=sender)
            self.assertEqual(rc, 2)

    def test_unstubbed_send_is_the_real_dume_client_and_a_test_cannot_reach_it(self):
        """with no sender the import of dume_client is made; here it is a fake that fails the test if called, and a pass/fail run with --post and a refused post (head not checked out) must never reach it."""
        fake = mock.Mock()
        fake.send.side_effect = AssertionError("the real dume_client.send was called")
        with mock.patch.dict(sys.modules, {"dume_client": fake}):
            rc, _ = self.run_main("pass", head=H1, sender=False)      # head not checked out: refused before any send
            self.assertEqual(rc, 2)
            rc, _ = self.run_main("not_checked", sender=False)         # not checked: nothing posted
            self.assertEqual(rc, 2)
            rc, _ = self.run_main("pass", extra=(), sender=False)      # no --post
            self.assertEqual(rc, 0)
        fake.send.assert_not_called()

    def test_unstubbed_path_uses_dume_client_send(self):
        fake = mock.Mock()
        fake.send.return_value = {"status": "done"}
        with mock.patch.dict(sys.modules, {"dume_client": fake}):
            rc, _ = self.run_main("pass", sender=False)
        self.assertEqual(rc, 0)
        self.assertEqual(fake.send.call_count, 1)
        self.assertEqual(fake.send.call_args[0][3], {"body": "PRE-CI %s pass" % self.head})


if __name__ == "__main__":
    unittest.main()
