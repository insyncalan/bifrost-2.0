"""P7 d2b: hostile inputs of --dume-conflicts (hourly.dume_pr_getter, live_reads.mergeable_items dume path, hourly.main). Offline, fakes only.
Each test states the EXPECTED safe behaviour. Out of scope here (LIMITS in the PR body): repos alias None/empty, mergeable_state case, dirty with a bad head sha, duplicate PRs, hostile list entries.
Run: cd engine && python3 -m unittest tests.test_p7_d2b_hostile_fix"""
import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from bifrost import gh_dume, hourly, live_reads
from tests import test_p7_d2_conflict
from tests.test_p9b_live_reads import H, pull

REPO = next(iter(gh_dume.REPOS))
T0 = 3600 * 10


def good(**kw):
    kw.setdefault("head_sha", H)
    return test_p7_d2_conflict.detail(**kw)


def run_items(getter, prs=None, state=None, hour=10):
    state = {} if state is None else state
    return live_reads.mergeable_items(None, REPO, prs if prs is not None else [pull("unknown")], hour, state, dume_get=getter), state


def q(**kw):
    d = {"number": 1, "state": "open", "labels": [{"name": "queue"}]}
    d.update(kw)
    return d


class Getter(unittest.TestCase):
    def g(self, reply):
        return hourly.dume_pr_getter(lambda op, args: reply)

    def test_01_empty_pr_dict_is_not_a_read(self):
        with self.assertRaises(ValueError):
            self.g({"status": "done", "detail": {"pr": {}}})(REPO, 1)

    def test_02_reply_for_a_different_pr_is_refused(self):
        with self.assertRaises(ValueError):
            self.g({"status": "done", "detail": {"pr": good()}})(REPO, 7)

    def test_03_odd_pr_numbers_are_refused_before_dume_is_asked(self):
        calls = []
        g = hourly.dume_pr_getter(lambda op, args: calls.append(args) or {"status": "done", "detail": {"pr": good()}})
        for n in (None, True, False, -1, 0, 1.5, float("nan"), "12", "1; rm -rf /", "", [], {}, "../../x"):
            with self.assertRaises(ValueError, msg="pr number %r" % (n,)):
                g(REPO, n)
        self.assertEqual(calls, [])

    def test_04_the_right_pr_is_still_read(self):
        for st in ("done", "noop"):
            self.assertEqual(self.g({"status": st, "detail": {"pr": good()}})(REPO, 2500)["number"], 2500)


class Items(unittest.TestCase):
    def test_10_number_none_or_bool_is_not_asked_of_dume(self):
        for n in (None, True):
            seen = []
            r, st = run_items(lambda repo, k: seen.append(k) or good(mergeable=False), prs=[q(number=n)])
            self.assertEqual(seen, [], "queued PR with number %r asked of Dum-E" % (n,))
            self.assertEqual(len(r["lines"]), 1, "no NOT CHECKED line for number %r" % (n,))
            self.assertIn("NOT CHECKED", r["lines"][0]["line"])

    def test_11_getter_exceptions_become_not_checked(self):
        for exc in (RuntimeError("x"), TypeError("x"), AttributeError("x"), subprocess.TimeoutExpired("dume", 1)):
            def g(repo, n, e=exc):
                raise e
            r, st = run_items(g)
            self.assertEqual(r["items"], [], type(exc).__name__)
            self.assertEqual(len(r["lines"]), 1, type(exc).__name__)
            self.assertIn("NOT CHECKED", r["lines"][0]["line"])

    def test_15_the_line_names_the_exception_class(self):
        for exc, cls in ((KeyError(), "KeyError"), (KeyError(""), "KeyError"), (KeyError("k"), "KeyError"), (ValueError("boom"), "ValueError"),
                         (OSError("disk"), "OSError"), (RuntimeError(), "RuntimeError"), (subprocess.TimeoutExpired("dume", 1), "TimeoutExpired")):
            def g(repo, n, e=exc):
                raise e
            r, st = run_items(g)
            self.assertEqual(len(r["lines"]), 1, repr(exc))
            self.assertIn("(%s: " % cls, r["lines"][0]["line"], repr(exc))
        r, st = run_items(lambda repo, n: (_ for _ in ()).throw(ValueError("boom")))
        self.assertIn("(ValueError: boom)", r["lines"][0]["line"])
        r, st = run_items(lambda repo, n: None)
        self.assertIn("(no pr detail for this PR)", r["lines"][0]["line"])      # our own NotChecked keeps its plain text

    def test_12_empty_pr_detail_gives_a_line_at_once(self):
        for rep in (None, {}, ""):
            r, st = run_items(lambda repo, n, rep=rep: rep)
            self.assertTrue(r["lines"], "reply %r: no NOT CHECKED line (state=%r)" % (rep, st))
            self.assertEqual(st, {})

    def test_13_answer_for_another_pr_makes_no_conflict_item(self):
        r, st = run_items(lambda repo, n: good(mergeable=False), prs=[pull("unknown", n=7)])
        self.assertEqual([i["payload"]["number"] for i in r["items"]], [])
        self.assertTrue(r["lines"])

    def test_14_a_real_conflict_is_still_an_item(self):
        r, st = run_items(lambda repo, n: good(mergeable=False), prs=[pull("unknown", n=2500)])
        self.assertEqual([i["payload"]["number"] for i in r["items"]], [2500])


class MainFlag(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="d2b-")
        self.addCleanup(d.cleanup)
        self.base = [x for n in ("ledger", "drift-log", "shadow", "state") for x in ("--" + n, os.path.join(d.name, n))]
        self.env = {"BIFROST_GH_TOKEN": "tok-fixture"}

    def http(self, method, url, headers, data=None):
        if "/pulls?state=open" in url.split("api.github.com", 1)[1]:
            return 200, None, [pull("unknown")]
        return 200, None, []

    def run_main(self, factory, err=None):
        if err is not None:
            with contextlib.redirect_stderr(err):
                return self.run_main(factory)
        return hourly.main(["--repos", REPO] + self.base + ["--dume-conflicts"], http=self.http, env=self.env, now=lambda: T0, make_dume_transport=factory)

    def test_30_factory_raises_gives_a_line_and_a_return_code(self):
        def f():
            raise RuntimeError("no dume cli")
        err = io.StringIO()
        self.assertEqual(self.run_main(f, err), 2)
        self.assertIn("NOT CHECKED: the Dum-E transport could not be made", err.getvalue())
        self.assertIn("RuntimeError: no dume cli", err.getvalue())

    def test_32_factory_raises_with_an_empty_message_still_names_the_class(self):
        def f():
            raise KeyError()
        err = io.StringIO()
        self.assertEqual(self.run_main(f, err), 2)
        self.assertIn("(KeyError: )", err.getvalue())

    def test_31_factory_returns_a_non_transport(self):
        for bad in (None, 5, "x"):
            err = io.StringIO()
            self.assertEqual(self.run_main(lambda b=bad: b, err), 2, repr(bad))
            self.assertIn("NOT CHECKED: the Dum-E transport could not be made", err.getvalue(), repr(bad))


if __name__ == "__main__":
    unittest.main()
