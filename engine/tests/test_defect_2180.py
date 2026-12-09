"""Row 2180: the QA gates take a main-added test as the PR's (AP1), send the old head to QA (AP2), treat a declared Out file as in scope (AP3), miss risk paths, a binary
diff and an empty diff (AP4), and let a parse error exit 1 or a bad PR url / number through (AP5). Stubs and temp repos only: no real row, no network (the "origin" is a bare temp repo)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import exit_check, qa, qa_feed  # noqa: E402
import exit_tick  # noqa: E402
import exit_tick_kv  # noqa: E402
import qa_scope  # noqa: E402

H1, H2 = "a" * 40, "b" * 40
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def write(repo, rel, text):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(text)


class A1StaleBase(unittest.TestCase):
    def run_main(self, base_is_true):
        with tempfile.TemporaryDirectory() as d:
            origin, repo = os.path.join(d, "o.git"), os.path.join(d, "r")
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
            subprocess.run(["git", "clone", "-q", origin, repo], check=True, capture_output=True)
            git(repo, "checkout", "-qb", "main")
            write(repo, "engine/tests/test_a.py", "def test_old():\n    pass\n")
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "c0"); git(repo, "push", "-q", "origin", "main")
            c0 = git(repo, "rev-parse", "HEAD")
            other = os.path.join(d, "o2")                                   # main moves on: someone else adds a test
            subprocess.run(["git", "clone", "-q", origin, other], check=True, capture_output=True)
            write(other, "engine/tests/test_a.py", "def test_old():\n    pass\n\n\ndef test_main_new():\n    pass\n")
            git(other, "add", "-A"); git(other, "commit", "-qm", "c1"); git(other, "push", "-q", "origin", "main")
            c1 = git(other, "rev-parse", "HEAD")
            git(repo, "checkout", "-qb", "pr", c0)
            write(repo, "engine/tests/test_b.py", "def test_pr():\n    pass\n")
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "pr")
            git(repo, "fetch", "-q", "origin"); git(repo, "merge", "-q", "--no-edit", c1)
            head = git(repo, "rev-parse", "HEAD")
            git(repo, "update-ref", "refs/remotes/origin/main", c0)         # the clone's origin/main is stale
            named = ["tests/test_a.py::test_main_new"]
            f = {"ticket": "1", "head": head, "base_sha": c1 if base_is_true else c0, "named_tests": named, "tests_in_change": named,
                 "ready_for_qa": {"head": head, "pr": 9, "ticket": "1"}, "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}
            fp = os.path.join(d, "facts.json")
            with open(fp, "w") as fh:
                json.dump(f, fh)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = exit_check.main([fp, "--repo", repo])
            return code, out.getvalue(), err.getvalue()

    def test_a_stale_base_is_not_checked(self):
        code, out, err = self.run_main(base_is_true=False)
        self.assertEqual(code, 2)                                           # 1 stale base: NOT CHECKED, 0 passes
        self.assertEqual(out, "")
        self.assertIn("not checked", err.lower())

    def test_the_right_base_still_runs_and_a_main_added_test_is_not_the_prs(self):
        code, out, _ = self.run_main(base_is_true=True)
        self.assertEqual(code, 1)
        self.assertIn("tests_first", out)


class FakeKV:
    def __init__(self, rows):
        self.r = rows

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None


def ready(head, pr=7, t="1"):
    return {"name": "READY_FOR_QA", "ticket": t, "head_sha": head, "actor": "b", "time": "t",
            "evidence": "https://github.com/insyncalan/bifrost-2.0/pull/%d" % pr, "event_id": "github:pr:%d:ready:%s:t" % (pr, head)}


class A2MovedHead(unittest.TestCase):
    def test_the_qa_move_refuses_a_moved_head(self):
        kv = FakeKV({"1": {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H2}}})
        tickets, revs, lines = exit_tick_kv.kv_tickets(kv, {"1": ready(H1)})
        self.assertIsNone(tickets["1"]["ready_for_qa"])                     # 1 moved head: no signal, so 0 moves
        self.assertEqual(len([x for x in lines if "NOT CHECKED: ticket 1" in x and "head" in x]), 1)

    def test_the_row_head_equal_to_the_event_head_still_gives_the_signal(self):
        kv = FakeKV({"1": {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H1}}})
        tickets, _, lines = exit_tick_kv.kv_tickets(kv, {"1": ready(H1)})
        self.assertEqual(tickets["1"]["ready_for_qa"]["head"], H1)
        self.assertEqual(lines, [])


def body(scope_lines):
    return "## Scope in and out\n" + scope_lines + "\n\n## Numbered points\n\n| AP1 | x |\n"


class A3OutMarkers(unittest.TestCase):
    def test_every_out_marker_ends_the_in_list(self):
        cases = {"Out:": "In: tools/b.py\nOut: docs/out.md", "inline ; Out:": "In: tools/b.py; Out: docs/out.md", "**Out:**": "In: tools/b.py\n**Out:** docs/out.md",
                 "- Out:": "In: tools/b.py\n- Out: docs/out.md", "Out of scope:": "In: tools/b.py\nOut of scope: docs/out.md"}
        for name, text in cases.items():
            with self.subTest(marker=name):
                paths, _ = qa_scope.in_paths(body(text))
                self.assertEqual(paths, ["tools/b.py"])                     # 5 markers, 5 files not in scope


H = "c" * 40


def row(**kw):
    r = {"row": 1, "stage": 3, "pr": 12, "gh_state": {"head_sha": H}}
    r.update(kw)
    return r


def feed_facts():
    return {"start": {"repo": "/r", "head": H, "base": "d" * 40}, "named": {"body": "## Five items\nSize: S\nSplit: one piece\nRisk: none\n", "added": []}}


class A4Risk(unittest.TestCase):
    def test_risk_paths_binary_and_empty_diff(self):
        for p, kind in (("web/App.tsx", "visible UI"), ("web/a.vue", "visible UI"), ("web/a.svelte", "visible UI"), ("web/a.htm", "visible UI"), ("web/a.scss", "visible UI"),
                        ("engine/oauth.py", "security"), ("engine/password.py", "security")):
            with self.subTest(path=p):
                self.assertEqual(qa.computed(1, [p])["risk"], [kind])
        need, _ = qa_feed.need_of("1", row(), feed_facts(), lambda r, b, h: "-\t-\timg/a.png\n", lambda r, h: "d" * 40)
        self.assertTrue(need["read"])                                       # a binary file is a read-needed change
        with self.assertRaises(qa_feed.Cannot):
            qa_feed.need_of("1", row(), feed_facts(), lambda r, b, h: "", lambda r, h: "d" * 40)
        need, _ = qa_feed.need_of("1", row(), feed_facts(), lambda r, b, h: "3\t1\tdocs/a.md\n", lambda r, h: "d" * 40)
        self.assertFalse(need["read"])                                      # control: a small text diff stays S, no read


class A5Parse(unittest.TestCase):
    def main_rc(self, **over):
        f = {"ticket": "1", "head": H1, "named_tests": ["tests/t.py::test_a"], "tests_in_change": ["tests/t.py::test_a"], "tests_changed": ["tests/t.py::test_a"],
             "ready_for_qa": {"head": H1, "pr": 9, "ticket": "1"}, "pre_ci": {"head": H1, "result": "pass"}, "scan": {"head": H1, "result": "clean"}}
        f.update(over)
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "f.json")
            with open(fp, "w") as fh:
                json.dump(f, fh)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return exit_check.main([fp])

    def test_parse_errors_are_rc_2_and_the_url_is_anchored(self):
        self.assertEqual(self.main_rc(), 0)                                 # control
        self.assertEqual(self.main_rc(ready_for_qa="x"), 2)
        self.assertEqual(self.main_rc(ready_for_qa=[1]), 2)
        self.assertEqual(self.main_rc(named_tests=[1]), 2)
        ev = ready(H1)
        for url in ("http://evil.example/zzz/pull/5", "https://evil.example/zzz/pull/5", "https://github.com/o/r/pull/٥", "xhttps://github.com/o/r/pull/5"):
            with self.subTest(url=url):
                e = dict(ev, evidence=url, event_id="github:pr:5:ready:%s:t" % H1)
                self.assertIsNone(exit_tick._signal_of(e, "1")[0])
        good = dict(ev, evidence="https://github.com/o/r/pull/5", event_id="github:pr:5:ready:%s:t" % H1)
        self.assertEqual(exit_tick._signal_of(good, "1")[0]["pr"], 5)
        big = "9" * 5000
        e = dict(ev, evidence="https://github.com/o/r/pull/" + big, event_id="github:pr:%s:ready:%s:t" % (big, H1))
        sig, why = exit_tick._signal_of(e, "1")                             # the 5000-digit run line is refused alone, no raise
        self.assertIsNone(sig)
        self.assertIsInstance(why, str)
        self.assertEqual(exit_tick._signal_of(good, "2")[0]["ticket"], "2")  # the next run line is read as before


class Parker2180(unittest.TestCase):
    """Row 2180 Parker READ CHANGES 08-12 14:56: pins for the mutants that stayed green, and the fail-closed limits."""

    def rc_of(self, patch=None, text=None):
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "f.json")
            with open(fp, "w") as fh:
                fh.write(text if text is not None else json.dumps({"ticket": "1"}))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                if patch is None:
                    code = exit_check.main([fp])
                else:
                    with unittest.mock.patch.object(exit_check, "exit_check", side_effect=patch):
                        code = exit_check.main([fp])
            return code, out.getvalue()

    def test_a_keyerror_is_rc_2_not_a_traceback(self):
        self.assertEqual(self.rc_of(patch=KeyError("k")), (2, ""))

    def test_a_recursionerror_is_rc_2_not_a_traceback(self):
        self.assertEqual(self.rc_of(patch=RecursionError("deep")), (2, ""))
        self.assertEqual(self.rc_of(text="[" * 200000), (2, ""))           # a 200000-deep json raises it for real

    def test_a_nul_separated_numstat_reads_a_binary_file_after_a_text_file(self):
        nul = "1\t1\tdocs/a.md\0-\t-\timg/a.png\0"                         # git diff -z: one run, no newline: splitlines() sees one text record
        need, _ = qa_feed.need_of("1", row(), feed_facts(), lambda r, b, h: nul, lambda r, h: "d" * 40)
        self.assertTrue(need["read"])
        nul = "1\t1\tdocs/a.md\0" + "2\t2\tdocs/b.md\0"
        need, _ = qa_feed.need_of("1", row(), feed_facts(), lambda r, b, h: nul, lambda r, h: "d" * 40)
        self.assertFalse(need["read"])                                      # control: no binary file

    def test_the_out_marker_is_guarded_in_the_middle_of_a_word_or_path(self):
        paths, _ = qa_scope.in_paths(body("In: tools/b.py x/Out: a/c.py"))
        self.assertEqual(paths, ["tools/b.py", "x/Out", "a/c.py"])          # 'x/Out:' is part of a path, not a marker
        paths, _ = qa_scope.in_paths(body("In: tools/b.py\nLayout: tools/c.py"))
        self.assertEqual(paths, ["tools/b.py", "tools/c.py"])               # 'Layout:' is not 'Out:'

    def test_the_kept_in_text_stops_exactly_before_the_marker(self):
        self.assertEqual(qa_scope.body_in_text(body("In: tools/b.py **Out:** docs/o.md")), " tools/b.py ")      # the '**' prefix is cut with the marker
        self.assertEqual(qa_scope.body_in_text(body("In: tools/b.py\n\t- Out: docs/o.md")), " tools/b.py ")     # so is the whitespace and '- ' prefix
        self.assertEqual(qa_scope.body_in_text(body("In: tools/b.py\nOut of scope: docs/o.md")), " tools/b.py ")

    def test_the_out_marker_is_case_insensitive(self):
        for text in ("In: tools/b.py (out: docs/o.md)", "In: tools/b.py\nOUT: docs/o.md", "In: tools/b.py\nOut Of Scope: docs/o.md", "In: tools/b.py; OUT OF SCOPE: docs/o.md"):
            with self.subTest(text=text):
                paths, _ = qa_scope.in_paths(body(text))
                self.assertEqual(paths, ["tools/b.py"])

    def test_a_row_without_a_readable_head_does_not_move(self):
        for name, gs in (("missing", {}), ("empty", {"head_sha": ""}), ("short", {"head_sha": H1[:8]}), ("int", {"head_sha": 5}),
                         ("uppercase", {"head_sha": H1.upper()}), ("none", {"head_sha": None})):
            with self.subTest(gh_state=name):
                kv = FakeKV({"1": {"stage": 2, "stage_numbering": 2, "gh_state": gs}})
                tickets, _, lines = exit_tick_kv.kv_tickets(kv, {"1": ready(H1)})
                self.assertIsNone(tickets["1"]["ready_for_qa"])
                self.assertEqual(len([x for x in lines if "NOT CHECKED: ticket 1" in x]), 1)
        for name, row_ in (("no gh_state", {"stage": 2, "stage_numbering": 2}), ("non-dict gh_state", {"stage": 2, "stage_numbering": 2, "gh_state": 5}),
                           ("list gh_state", {"stage": 2, "stage_numbering": 2, "gh_state": []})):
            with self.subTest(row=name):
                tickets, _, lines = exit_tick_kv.kv_tickets(FakeKV({"1": row_}), {"1": ready(H1)})
                self.assertIsNone(tickets["1"]["ready_for_qa"])
                self.assertEqual(len([x for x in lines if "NOT CHECKED: ticket 1" in x]), 1)


if __name__ == "__main__":
    unittest.main()
