"""Defect 2215 (Bifrost 2.0 headless pipeline): the pre-CI result is recorded per exact head, so exit_check has a pre_ci record to read.
tools/pre_ci.py --post PR writes the comment `PRE-CI <head sha8> pass` through a writer seam (a stub here; the real Dum-E is never called, no GitHub, no ~/wo/state);
engine/bifrost/gh_facts.py reads it back (pre_ci_record, read_pre_ci_authors, facts_of(pre_ci_authors=...)) into approvals.tests, from a listed author only, and exit_facts.entry / exit_check decide from that.
Everything runs on stubs and temp dirs."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import pre_ci  # noqa: E402
import exit_facts  # noqa: E402
from bifrost import exit_check, gh_facts  # noqa: E402
from test_gh_facts import PR, CHECKS  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
LOGIN = "writer-login"      # a stand-in login for the stub store only; the real one is whatever the authors file holds
BASE = "c" * 40
STEPS_PASS = {"scan": {"result": "pass", "why": ""}, "named": {"result": "pass", "why": ""}}
STEPS_FAIL = {"scan": {"result": "pass", "why": ""}, "named": {"result": "fail", "why": "x"}}
STEPS_NC = {"scan": {"result": "pass", "why": ""}, "named": {"result": "not_checked", "why": "y"}}
NO_RECORD = "refused: the tests run was not read"      # exit_facts._record: approvals.tests is not pass or fail
BODY = "Row 1881\nDoD-1 | the entry | engine/tests/test_defect_2215.py::test_a\n"
CHANGED = ["tests/test_defect_2215.py::test_a"]


class Store:
    """a stub of the PR comments plus the writer seam: send() appends the comment as LOGIN, like Dum-E would; it never touches anything else"""
    def __init__(self, reply=None, boom=None):
        self.comments, self.calls, self.reply, self.boom = [], [], reply if reply is not None else {"status": "done"}, boom

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        if self.boom:
            raise self.boom
        if isinstance(self.reply, dict) and self.reply.get("status") in ("done", "noop"):
            self.comments.append({"id": len(self.comments) + 1, "user": {"login": LOGIN}, "body": a[3]["body"], "created_at": "2026-12-07T04:00:00Z"})
        return self.reply


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="t2215_")
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.repo = os.path.join(self.d, "repo")
        os.mkdir(self.repo)
        for c in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", self.repo, *c], check=True, env=ENV, capture_output=True)
        self.head = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def facts_file(self, facts=None, name="facts.json"):
        p = os.path.join(self.d, name)
        with open(p, "w") as fh:
            json.dump({"head": self.head, "base_sha": BASE} if facts is None else facts, fh)
        return p

    def run_main(self, steps, argv, send=None, facts=None):
        """-> (rc, stdout, stderr); pre_ci.steps is replaced by a fixed answer, everything else (arguments, facts, git, post) is the real code"""
        out, err = io.StringIO(), io.StringIO()
        fp = self.facts_file(facts)
        with mock.patch.object(pre_ci, "steps", return_value=(dict(steps), "1 file changed")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pre_ci.main([fp, "--repo", self.repo, "--no-gate"] + argv, **({} if send is None else {"send": send}))
        return rc, out.getvalue(), err.getvalue()

    def authors_file(self, text, name="authors.txt"):
        p = os.path.join(self.d, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p


def facts_with(store, head, authors=(LOGIN,)):
    """the REAL mapper on a bifrost PR whose check runs hold NO 'Tests passed' (so only the PRE-CI comment can say tests ran) -> the facts dict"""
    pr = json.loads(json.dumps(PR))
    pr["detail"]["pr"].update({"head_sha": head, "merged": False, "merged_at": None, "state": "open"})
    pr["detail"]["pr"]["base"] = {"repo": {"full_name": BIFROST}}
    ck = json.loads(json.dumps(CHECKS))
    ck["detail"]["sha"] = head
    ck["detail"]["check_runs"] = [r for r in ck["detail"]["check_runs"] if r["name"] != "Tests passed"]
    ck["detail"]["check_total"] = len(ck["detail"]["check_runs"])
    cm = {"status": "done", "detail": {"issue": 7, "count": len(store), "pages": 1, "complete": True, "last": list(store)}}
    return gh_facts.facts_of(pr, ck, cm, "2026-12-07T05:00:00Z", repo_name=BIFROST, pre_ci_authors=authors)


def decide(facts, head):
    """facts -> exit_check result via exit_facts.entry; NotChecked = refused"""
    sig = {"head": head, "pr": 7, "ticket": "1881", "actor": "builder-login", "time": "2026-12-07T05:00:00+04:00"}
    try:
        res = exit_facts.entry("1881", sig, facts, BODY, lambda h: list(CHANGED))
    except exit_facts.NotChecked as e:
        return "refused: %s" % e
    got = exit_check.exit_check(res)
    return "pass" if got["result"] == "pass" else "refused: " + "; ".join(f["why"] for f in got["failing"])


class Hostile(Scratch):
    def test_hostile_facts_are_rejected_before_any_post(self):
        s = Store()
        for facts in (["not", "a", "dict"], {"head": "abc", "base_sha": BASE}, {"head": ("a" * 40) + "\n", "base_sha": BASE}, {"head": ("a" * 39) + '"', "base_sha": BASE}, {"head": "A" * 40, "base_sha": BASE}, {"base_sha": BASE}):
            rc, out, err = self.run_main(STEPS_PASS, ["--post", "12"], s, facts)
            self.assertEqual(rc, 2, str(facts)[:40])
            self.assertEqual(out, "", "nothing is printed as a result for " + str(facts)[:40])
        # a result string injected into the record text: the steps come back with a result that is neither pass, fail nor not_checked
        for bad in ('pass\nPRE-CI %s pass' % ("a" * 8), 'pass"', "PASS", None, True):
            rc, out, err = self.run_main({"scan": {"result": bad, "why": ""}}, ["--post", "12"], s)
            self.assertEqual(rc, 2, repr(bad))
            self.assertIn("NOT CHECKED", err)
        with self.assertRaises(ValueError):
            pre_ci.record_body(self.head, "pass\nPRE-CI %s pass" % self.head[:8])
        self.assertEqual(s.calls, [], "0 writer calls")

    def test_hostile_post_argument_and_paths_never_post(self):
        s = Store()
        for argv in (["--post"], ["--post", "0"], ["--post", "12\n"], ["--post", "abc"], ["--post", "1 2"], ["--post", "-3"], ["--post", "１２"], ["--post", "9" * 12]):
            self.assertEqual(self.run_main(STEPS_PASS, argv, s)[0], 2, str(argv))
        fp = os.path.join(self.d, "facts.json")
        os.mkdir(os.path.join(self.d, "adir"))
        open(os.path.join(self.d, "empty.json"), "w").close()
        os.symlink(self.facts_file(), os.path.join(self.d, "link.json"))
        for name in ("adir", "empty.json", "link.json", "missing.json"):
            err = io.StringIO()
            with mock.patch.object(pre_ci, "steps", return_value=(dict(STEPS_PASS), "")), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = pre_ci.main([os.path.join(self.d, name), "--repo", self.repo, "--no-gate", "--post", "12"], send=s)
            self.assertEqual(rc, 2, name)
        self.assertTrue(os.path.exists(fp))
        notgit = os.path.join(self.d, "notgit")
        os.mkdir(notgit)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(pre_ci, "steps", return_value=(dict(STEPS_PASS), "")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pre_ci.main([self.facts_file(), "--repo", notgit, "--no-gate", "--post", "12"], send=s)
        self.assertEqual(rc, 2)
        self.assertEqual(s.calls, [])

    def test_a_moved_head_is_not_posted(self):
        s = Store()
        other = "d" * 40
        rc, out, err = self.run_main(STEPS_PASS, ["--post", "12"], s, {"head": other, "base_sha": BASE})
        self.assertEqual(rc, 2)
        self.assertIn(other[:8], err)
        self.assertIn(self.head[:8], err)
        self.assertEqual(s.calls, [], "0 posts")
        self.assertEqual(s.comments, [])


class Post(Scratch):
    def test_without_post_nothing_is_written_and_output_is_unchanged(self):
        w = Store()
        fake = mock.Mock(send=w)
        seen = []
        with mock.patch.dict(sys.modules, {"dume_client": fake}):
            for steps, rc_want in ((STEPS_PASS, 0), (STEPS_FAIL, 1), (STEPS_NC, 2)):
                outs = [self.run_main(steps, []) for _ in range(2)]
                self.assertEqual(outs[0], outs[1], "the same run twice gives the same rc, stdout and stderr")
                rc, out, err = outs[0]
                self.assertEqual(rc, rc_want)
                lines = out.splitlines()
                head = json.loads(lines[0])
                self.assertEqual(head, {"head": self.head, "base": BASE, "result": {0: "pass", 1: "fail", 2: "not_checked"}[rc_want], "steps": steps, "pr_size": "1 file changed"})
                self.assertEqual(lines[1:], ["FAIL named"] if rc_want == 1 else [])
                seen.append(out)
        self.assertEqual(len(set(seen)), 3, "3 runs, 3 different results, each repeated identically")
        self.assertEqual(w.calls, [], "0 writer calls")
        self.assertEqual(w.comments, [])

    def test_post_writes_one_record_for_the_exact_head(self):
        s = Store()
        rc, out, err = self.run_main(STEPS_PASS, ["--post", "12"], s)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(s.calls), 1, "1 record")
        a, k = s.calls[0]
        self.assertEqual((a[0], a[1], a[2], a[3]), ("issue.comment", BIFROST, "12", {"body": "PRE-CI %s pass" % self.head[:8]}))
        self.assertIn(self.head, a[5], "the idempotency key holds the whole head")
        self.assertEqual(gh_facts.pre_ci_record(s.comments, self.head, [LOGIN]), "pass", "the reader reads back what the tool wrote")
        s2 = Store()
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "12"], s2)[0], 0)
        self.assertEqual(s2.calls, s.calls, "a rerun on the same head hands the same record and the same key")
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "13"], Store())[0], 0)

    def test_only_a_pass_is_recorded_as_pass(self):
        for steps, rc_want in ((STEPS_FAIL, 1), (STEPS_NC, 2)):
            s = Store()
            rc, out, err = self.run_main(steps, ["--post", "12"], s)
            self.assertEqual(rc, rc_want, "same rc as without --post")
            self.assertEqual([c for c in s.comments if "pass" in c["body"]], [], "0 pass records")
            self.assertEqual(s.calls, [], "a fail or not_checked is not posted")
            self.assertTrue(decide(facts_with(s.comments, self.head), self.head).startswith(NO_RECORD), "exit_check refuses: no record")

    def test_a_failed_post_is_not_checked_and_keeps_the_old_record(self):
        old = {"id": 9, "user": {"login": LOGIN}, "body": "PRE-CI %s pass" % ("e" * 8), "created_at": "2026-12-07T03:00:00Z"}
        for kind, s in (("raises", Store(boom=OSError("down"))), ("not ok", Store(reply={"status": "error"})), ("queued", Store(reply={"status": "queued"})),
                        ("none", Store(reply=None)), ("timeout", Store(boom=subprocess.TimeoutExpired("dume", 90)))):
            if kind == "none":
                s.reply = "garbage"
            s.comments = [dict(old)]
            rc, out, err = self.run_main(STEPS_PASS, ["--post", "12"], s)
            self.assertEqual(rc, 2, kind)
            self.assertIn("NOT CHECKED", err, kind)
            self.assertEqual(len(s.calls), 1, kind)
            self.assertEqual(s.comments, [old], "the old record is as it was: " + kind)
            self.assertTrue(decide(facts_with(s.comments, self.head), self.head).startswith(NO_RECORD), kind)


class ReadBack(Scratch):
    def test_exit_check_refuses_a_head_without_a_record_and_passes_with_it(self):
        a, b = self.head, "b" * 40
        s = Store()
        self.assertTrue(decide(facts_with(s.comments, a), a).startswith(NO_RECORD), "no record yet: refused")
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "12"], s)[0], 0)
        self.assertEqual(decide(facts_with(s.comments, a), a), "pass", "head A passes")
        self.assertTrue(decide(facts_with(s.comments, b), b).startswith(NO_RECORD), "head B is refused")
        self.assertTrue(decide(facts_with(s.comments, a, authors=None), a).startswith(NO_RECORD), "no authors list: refused")
        self.assertTrue(decide(facts_with(s.comments, a, authors=[]), a).startswith(NO_RECORD), "an empty authors list: refused")
        self.assertTrue(decide(facts_with(s.comments, a, authors=["someone-else"]), a).startswith(NO_RECORD), "a record by an unlisted login: refused")

    def test_the_reader_is_strict(self):
        h = self.head
        ok = lambda body, login=LOGIN: {"user": {"login": login}, "body": body}
        rec = lambda cs, authors=(LOGIN,): gh_facts.pre_ci_record(cs, h, authors)
        self.assertEqual(rec([ok("PRE-CI %s pass" % h[:8])]), "pass")
        self.assertEqual(rec([ok("PRE-CI %s pass" % h[:8], LOGIN.upper())]), "pass", "logins compare case-insensitively")
        self.assertEqual(rec([ok("PRE-CI %s pass" % h[:8]), ok("PRE-CI %s fail" % h[:8])]), "fail", "a fail on the head wins")
        for body in ("PRE-CI %s pass" % ("f" * 8), "PRE-CI %s pass" % h, "PRE-CI %s pass " % h[:8], "PRE-CI %s pass\nmore" % h[:8], "pre-ci %s pass" % h[:8], "PRE-CI %s PASS" % h[:8],
                     "PRE-CI %s  pass" % h[:8], "see PRE-CI %s pass" % h[:8], "PRE-CI %s not_checked" % h[:8], "PRE-CI %s pass" % h[:7], "", "x" * 10 ** 6):
            self.assertIsNone(rec([ok(body)]), body[:40])
        self.assertIsNone(rec([ok("PRE-CI %s pass" % h[:8], "other")]), "an unlisted login")
        self.assertIsNone(rec([ok("PRE-CI %s pass" % h[:8])], authors=[]), "empty list")
        self.assertIsNone(rec([ok("PRE-CI %s pass" % h[:8])], authors=None), "no list")
        self.assertIsNone(rec([ok("PRE-CI %s pass" % h[:8])], authors="writer-login"), "a bare string is not a list")
        for junk in (None, "x", 5, {}, [None, 5, "x", [], {}, {"body": "PRE-CI %s pass" % h[:8]}, {"user": None, "body": "PRE-CI %s pass" % h[:8]}, {"user": {"login": 5}, "body": "PRE-CI %s pass" % h[:8]},
                                  {"user": {"login": LOGIN}, "body": None}, {"user": "writer-login", "body": "PRE-CI %s pass" % h[:8]}]):
            self.assertIsNone(rec(junk))
        self.assertIsNone(gh_facts.pre_ci_record([ok("PRE-CI %s pass" % h[:8])], h[:8], [LOGIN]), "the head must be a full sha")
        self.assertIsNone(gh_facts.pre_ci_record([ok("PRE-CI %s pass" % h[:8])], None, [LOGIN]))

    def test_a_push_voids_the_record(self):
        s = Store()
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "12"], s)[0], 0)
        pushed = self.head[:7] + ("0" if self.head[7] != "0" else "1") + "9" * 32      # a new head: the comment is for the old sha8
        self.assertEqual(decide(facts_with(s.comments, self.head), self.head), "pass")
        self.assertTrue(decide(facts_with(s.comments, pushed), pushed).startswith(NO_RECORD))

    def test_a_check_run_result_is_never_overridden_by_a_comment(self):
        s = Store()
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "12"], s)[0], 0)
        pr = json.loads(json.dumps(PR))
        pr["detail"]["pr"].update({"head_sha": self.head, "merged": False, "merged_at": None})
        pr["detail"]["pr"]["base"] = {"repo": {"full_name": BIFROST}}
        ck = json.loads(json.dumps(CHECKS))
        ck["detail"]["sha"] = self.head
        for r in ck["detail"]["check_runs"]:
            if r["name"] == "Tests passed":
                r["conclusion"] = "failure"
        cm = {"status": "done", "detail": {"issue": 7, "count": 1, "pages": 1, "complete": True, "last": s.comments}}
        f = gh_facts.facts_of(pr, ck, cm, "2026-12-07T05:00:00Z", repo_name=BIFROST, pre_ci_authors=[LOGIN])
        self.assertEqual(f["approvals"]["tests"], "fail")

    def test_unread_comments_are_not_a_record(self):
        s = Store()
        self.assertEqual(self.run_main(STEPS_PASS, ["--post", "12"], s)[0], 0)
        f = facts_with(s.comments, self.head)
        self.assertEqual(f["approvals"]["tests"], "pass")
        pr = json.loads(json.dumps(PR))
        pr["detail"]["pr"].update({"head_sha": self.head, "merged": False})
        ck = json.loads(json.dumps(CHECKS))
        ck["detail"]["sha"] = self.head
        ck["detail"]["check_runs"] = [r for r in ck["detail"]["check_runs"] if r["name"] != "Tests passed"]
        ck["detail"]["check_total"] = len(ck["detail"]["check_runs"])
        partial = {"status": "done", "detail": {"issue": 7, "count": 5, "pages": 1, "complete": True, "last": s.comments}}      # 1 of 5 comments inlined
        f = gh_facts.facts_of(pr, ck, partial, "2026-12-07T05:00:00Z", repo_name=BIFROST, pre_ci_authors=[LOGIN])
        self.assertEqual(f["approvals"]["tests"], gh_facts.NC)
        f = gh_facts.facts_of(pr, ck, {"status": "queued", "detail": {}}, "2026-12-07T05:00:00Z", repo_name=BIFROST, pre_ci_authors=[LOGIN])
        self.assertEqual(f["approvals"]["tests"], gh_facts.NC)


class Authors(Scratch):
    def test_authors_file_fails_closed(self):
        rd = gh_facts.read_pre_ci_authors
        got, why = rd(self.authors_file("writer-login\n\n  other-login  \n"))
        self.assertEqual((got, why), (["writer-login", "other-login"], None))
        for name, text in (("empty", ""), ("blank", "\n  \n\n"), ("odd", "writer login\n"), ("odd2", "writer-login\n<script>\n"), ("nonascii", "writér\n"), ("nul", "a\x00b\n"), ("huge", "a" * 10 ** 6)):
            got, why = rd(self.authors_file(text, name))
            self.assertIsNone(got, name)
            self.assertTrue(why and "not checked" in why.lower(), name)
        with open(os.path.join(self.d, "bin"), "wb") as fh:
            fh.write(b"\xff\xfe\x00")
        self.assertIsNone(rd(os.path.join(self.d, "bin"))[0], "not utf-8")
        os.mkdir(os.path.join(self.d, "adir"))
        os.symlink(self.authors_file("writer-login\n"), os.path.join(self.d, "link.txt"))
        fifo = os.path.join(self.d, "fifo.txt")
        os.mkfifo(fifo)
        home = mock.patch.dict(os.environ, {"HOME": self.d})      # the p=None case reads ~/wo/state under HOME: a temp HOME, never the real one (row 2251)
        home.start()
        self.addCleanup(home.stop)
        for p in (os.path.join(self.d, "adir"), os.path.join(self.d, "link.txt"), os.path.join(self.d, "missing.txt"), fifo, "", None, 5, os.path.join(self.d, "a\x00b")):
            got, why = rd(p)
            self.assertIsNone(got, repr(p))
            self.assertTrue(why and "not checked" in why.lower(), repr(p))

    def test_the_default_path_is_the_state_file_and_is_not_invented(self):
        with mock.patch.dict(os.environ, {"HOME": self.d}):      # a temp HOME: the real ~/wo/state is never read
            got, why = gh_facts.read_pre_ci_authors()
        self.assertIsNone(got)
        self.assertIn("pre-ci-authors.txt", why)
        self.assertEqual(gh_facts.PRE_CI_AUTHORS_FILE, "~/wo/state/pre-ci-authors.txt")


class ZeroTests(Scratch):
    """Hawkeye CHANGES on 6283c5a2: on Python < 3.12 `unittest -k nomatch` runs 0 tests with rc 0; that is never a pass"""
    def fake_gate(self, text, rc=0):
        p = os.path.join(self.d, "fakegate.sh")
        with open(p, "w") as fh:
            fh.write("cat <<'EOF'\n%s\nEOF\nexit %d\n" % (text, rc))
        os.makedirs(os.path.join(self.repo, "engine"), exist_ok=True)
        return p

    def one(self, text, rc=0):
        return pre_ci.test_step(self.fake_gate(text, rc), self.repo, ["x"], "t")

    def test_ran_0_tests_rc_0_is_not_a_pass(self):
        for text in ("Ran 0 tests in 0.000s\n\nOK", "Ran 0 test in 0.000s\n\nOK", "", "OK", "Ran many tests", "Ran -1 tests", "Ran 3 tests in 0.1s\nOK\nRan 0 tests in 0.0s"):
            r = self.one(text)
            self.assertEqual(r["result"], "not_checked", text)
            self.assertNotEqual(r["result"], "pass", text)

    def test_ran_n_tests_ok_is_a_pass_with_the_count(self):
        r = self.one("..F\nRan 3 tests in 0.1s\n\nOK")
        self.assertEqual(r["result"], "pass")
        self.assertIn("3", r["why"])
        self.assertEqual(self.one("Ran 1 test in 0.1s\n\nOK")["result"], "pass")
        self.assertEqual(self.one("Ran 3 tests in 0.1s\n\nFAILED (failures=1)", 1)["result"], "fail", "rc 1 is still a fail")

    def test_a_zero_run_through_main_posts_nothing_and_is_rc_2(self):
        s = Store()
        z = self.one("Ran 0 tests in 0.0s\n\nOK")
        rc, out, err = self.run_main({"scan": {"result": "pass", "why": ""}, "named": z}, ["--post", "12"], s)
        self.assertEqual((rc, s.calls), (2, []))

    def test_empty_steps_are_refused_and_post_nothing(self):
        s = Store()
        rc, out, err = self.run_main({}, ["--post", "12"], s)
        self.assertEqual((rc, s.calls), (2, []))
        self.assertIn("NOT CHECKED", err)
        self.assertEqual(self.run_main({}, [], s)[0], 2)

    def test_the_count_is_handed_to_the_writer_and_the_body_stays_readable(self):
        s = Store()
        st = {"scan": {"result": "pass", "why": ""}, "named": {"result": "pass", "why": "ran 3 tests"}}
        self.assertEqual(self.run_main(st, ["--post", "12"], s)[0], 0)
        a, k = s.calls[0]
        self.assertIn("ran 3 tests", k["reason"])
        self.assertEqual(a[3]["body"], "PRE-CI %s pass" % self.head[:8])
        self.assertEqual(gh_facts.pre_ci_record(s.comments, self.head, [LOGIN]), "pass")

    def test_without_post_the_printed_json_is_the_old_shape_and_with_post_the_count_reaches_the_writer(self):
        """AP1: the stdout JSON line without --post is byte-identical to 6283c5a2 (why '' for a pass); the count lives outside the printed step"""
        gate = self.fake_gate("..F\nRan 3 tests in 0.1s\n\nOK")
        os.makedirs(os.path.join(self.repo, "engine", "tests"), exist_ok=True)
        fp = self.facts_file()
        def go(argv, send=None):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(pre_ci, "git", return_value=self.head), \
                 contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                parts = [pre_ci.test_step(gate, self.repo, ["x"], "t") for _ in range(2)]
                st = {"scan": {"result": "pass", "why": ""}, "named": pre_ci._fold(parts), "affected": pre_ci._fold(parts[:1])}
                with mock.patch.object(pre_ci, "steps", return_value=(st, "1 file changed")):
                    rc = pre_ci.main([fp, "--repo", self.repo, "--no-gate"] + argv, **({} if send is None else {"send": send}))
            return rc, out.getvalue()
        rc, out = go([])
        self.assertEqual(rc, 0)
        j = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(j["steps"]["named"], {"result": "pass", "why": ""})
        self.assertEqual(j["steps"]["affected"], {"result": "pass", "why": ""})
        s = Store()
        rc, out = go(["--post", "12"], s)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.strip().splitlines()[-1])["steps"]["named"], {"result": "pass", "why": ""})
        self.assertIn("ran 3 tests", s.calls[0][1]["reason"])


if __name__ == "__main__":
    unittest.main()
