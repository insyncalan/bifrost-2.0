"""P6 (plan, "P6 QA"): computed size and risk with RISK_RAISED, which checks a ticket needs, results kept per head with the newest run winning, a computed merge of
main, and the QA verdict. One test per done box, plus the paths the engine depends on. Facts come from fixtures: event bodies and a scratch git repository."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A, B, C = "a" * 40, "b" * 40, "c" * 40
QA = {"state": "3", "work": "active", "done_check_failed": False}


def res(check, result="pass", head=A, run=1, at="2026-11-27T02:00:00+04:00", **more):
    return dict({"kind": "QA_CHECK_RESULT", "check": check, "head": head, "result": result, "run_id": run, "finished_at": at}, **more)


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def engine(body):
    from bifrost import decider
    return decider.decide(QA, dict({k: v for k, v in body.items() if k != "kind"}, type=body["kind"]))


class Entry(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def test_html_change_on_a_ticket_declared_none_raises_the_risk_and_needs_read_and_by_eye(self):
        got = self.qa.entry("1712", {"size": "S", "risk": "none"}, self.qa.computed(12, ["src/page.html", "tests/test_page.py"]), head=A, ts=T0)
        self.assertEqual((got["raised"], got["risk"], got["required"]["read"], got["required"]["by_eye"]), (True, ["visible UI"], True, True))
        kinds = [e["event"]["kind"] for e in got["envelopes"]]
        self.assertEqual(kinds[0], "RISK_RAISED")
        self.assertEqual(sorted(e["event"]["check"] for e in got["envelopes"][1:]), ["by_eye", "ci", "mac", "read", "scope", "test_honesty"])
        self.assertEqual({e["head"] for e in got["envelopes"]}, {A})
        self.assertEqual(engine(got["envelopes"][0]["event"])["effects"], {"read_required": True, "by_eye_required": True})

    def test_s_ticket_with_risk_none_gets_no_read(self):
        got = self.qa.entry("1712", {"size": "S", "risk": "none"}, self.qa.computed(40, ["src/calc.py", "tests/test_calc.py"]), head=A, ts=T0)
        self.assertEqual((got["raised"], got["required"]["read"], got["required"]["by_eye"]), (False, False, False))
        self.assertEqual(sorted(e["event"]["check"] for e in got["envelopes"]), ["ci", "mac", "scope", "test_honesty"])
        self.assertNotIn("RISK_RAISED", [e["event"]["kind"] for e in got["envelopes"]])

    def test_computed_size_over_the_declared_one_and_a_declared_m_both_need_the_read(self):
        big = self.qa.entry("1712", {"size": "S", "risk": "none"}, self.qa.computed(self.qa.load()["size"]["S"] + 1, ["src/calc.py"]), head=A, ts=T0)
        self.assertEqual((big["size"], big["raised"], big["required"]["read"], big["required"]["by_eye"]), ("M", True, True, True))      # raised: both become required (design)
        m = self.qa.entry("1712", {"size": "M", "risk": "none"}, self.qa.computed(10, ["src/calc.py"]), head=A, ts=T0)
        self.assertEqual((m["size"], m["raised"], m["required"]["read"], m["required"]["by_eye"]), ("M", False, True, False))
        self.assertEqual([self.qa.computed(n, [])["size"] for n in (399, 400, 800, 801)], ["S", "M", "M", "L"])      # the bands: at most 399, at most 800
        with self.assertRaises(ValueError):                                                      # a ticket with no declared size or risk was never Ready
            self.qa.entry("1712", {"size": None, "risk": "none"}, self.qa.computed(10, ["src/calc.py"]), head=A, ts=T0)


    def test_risk_is_read_from_path_tokens_not_from_letters_inside_a_word(self):
        """The ruling on the path list: feedback.py holds "db" and author.md holds "auth", neither is a risk; engine .mjs is not visible UI."""
        risk = lambda *paths: self.qa.computed(1, list(paths))["risk"]
        self.assertEqual(risk("src/feedback.py", "docs/author.md", "engine/xstate/decide.mjs"), [])
        self.assertEqual(risk("engine/bifrost/db.py"), ["data"])
        self.assertEqual(risk("src/ledger_rows.py", "data/app.sqlite", "migrations/0002.sql"), ["data"])
        self.assertEqual(risk("src/auth/login.py"), ["security"])
        self.assertEqual(risk("conf/api-token.txt", "SECRETS/x", "src/Page.HTML"), ["security", "visible UI"])


class Results(unittest.TestCase):
    def setUp(self):
        from bifrost import build, qa
        self.qa, self.build = qa, build
        self.need = {"test_honesty": True, "scope": True, "ci": True, "read": True, "by_eye": False}

    def test_a_late_result_from_an_older_run_does_not_overwrite_a_newer_one_on_the_same_head(self):
        new = res("ci", "pass", run=8, at="2026-11-27T02:10:00+04:00")
        old = res("ci", "fail", run=7, at="2026-11-27T02:05:00+04:00")
        got = self.qa.results([new, old])                                                         # the older run's line arrives last
        self.assertEqual((got[A]["ci"]["result"], got[A]["ci"]["run_id"]), ("pass", 8))
        got = self.qa.results([new, res("ci", "not checked", run=9, at="2026-11-27T02:20:00+04:00")])      # a cancelled run is not a result
        self.assertEqual(got[A]["ci"]["result"], "pass")
        self.assertEqual(self.qa.results([old, new])[A]["ci"]["run_id"], 8)

    def test_a_computed_merge_of_main_reruns_ci_and_needs_no_new_read(self):
        d = tempfile.TemporaryDirectory(prefix="p6-")
        self.addCleanup(d.cleanup)
        repo = d.name
        git(repo, "init", "-q", "-b", "main")
        Path(repo, "a.txt").write_text("one\n")
        git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "base")
        git(repo, "checkout", "-q", "-b", "row-1712")
        Path(repo, "b.txt").write_text("work\n")
        git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "work")
        old = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "main")
        Path(repo, "c.txt").write_text("main\n")
        git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "main moves")
        git(repo, "checkout", "-q", "row-1712")
        git(repo, "merge", "-q", "--no-ff", "-m", "Merge main into row 1712", "main")
        merged = git(repo, "rev-parse", "HEAD")
        self.assertTrue(self.qa.is_merge_of_main(repo, old, merged, "main"))
        events = [res(c, head=old) for c in ("test_honesty", "scope", "ci", "read")] + [{"kind": "HEAD_CHANGED", "head": merged, "merge_of_main": True, "from": old}]
        got = self.qa.results(events)
        self.assertEqual(sorted(got[merged]), ["read"])                                           # the read stands; CI and the scripts run again on the new head
        self.assertEqual((got[merged]["read"]["result"], got[merged]["read"]["carried_from"]), ("pass", old))
        self.assertIsNone(self.qa.verdict("1712", self.need, got, merged, ts=T0))                 # not passed until CI is green on the merge head
        Path(repo, "b.txt").write_text("work\nand a change smuggled into the merge\n")            # a merge commit that is not what git computes
        git(repo, "commit", "-q", "--amend", "-a", "--no-edit")
        self.assertFalse(self.qa.is_merge_of_main(repo, old, git(repo, "rev-parse", "HEAD"), "main"))
        plain = self.qa.results(events[:4] + [{"kind": "HEAD_CHANGED", "head": B, "merge_of_main": False, "from": old}])
        self.assertEqual(plain.get(B, {}), {})                                                    # any other new head: every check again, the read too

    def test_qa_passed_only_when_every_blocking_result_is_on_the_same_head(self):
        on_a = [res(c) for c in ("test_honesty", "scope", "ci")]
        got = self.qa.results(on_a + [res("read", head=B)])                                       # the read is of another head
        self.assertIsNone(self.qa.verdict("1712", self.need, got, A, ts=T0))
        got = self.qa.results(on_a + [res("read")])
        env = self.qa.verdict("1712", self.need, got, A, ts=T0)
        self.assertEqual((env["event"]["kind"], env["head"], sorted(env["event"]["checks"])), ("QA_PASSED", A, ["ci", "read", "scope", "test_honesty"]))
        self.assertEqual(engine(env["event"])["state"]["state"], "4")
        self.assertIsNone(self.qa.verdict("1712", dict(self.need, by_eye=True), got, A, ts=T0))  # a required by-eye with no result

    def test_a_fail_sends_it_back_and_a_mac_result_never_blocks(self):
        base = [res(c) for c in ("test_honesty", "scope", "read")]
        env = self.qa.verdict("1712", self.need, self.qa.results(base + [res("ci", "fail")]), A, ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["failed"]), ("QA_FAILED", ["ci"]))
        self.assertEqual(engine(env["event"])["state"]["state"], "2")
        env = self.qa.verdict("1712", self.need, self.qa.results(base + [res("ci"), res("mac", "fail")]), A, ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["tech_debt"]), ("QA_PASSED", [{"check": "mac", "result": "fail", "release": "Tech Debt - Priority", "ledger_release": "none"}]))
        env = self.qa.verdict("1712", self.need, self.qa.results(base + [res("ci")]), A, ts=T0)  # no Mac result at all: recorded as not run, still passes
        self.assertEqual((env["event"]["kind"], env["event"]["tech_debt"][0]["result"]), ("QA_PASSED", "not run"))

    def test_an_extra_file_found_by_the_scope_script_makes_the_read_required(self):
        need = dict(self.need, read=False)
        got = self.qa.results([res("test_honesty"), res("ci"), res("scope", extra_files=["src/other.py"])])
        self.assertIsNone(self.qa.verdict("1712", need, got, A, ts=T0))
        self.assertEqual(self.qa.verdict("1712", need, self.qa.results([res("test_honesty"), res("ci"), res("scope")]), A, ts=T0)["event"]["kind"], "QA_PASSED")

    def test_a_merge_of_main_never_overwrites_a_decided_read_on_the_new_head(self):
        got = self.qa.results([res("read", "pass", head=A), res("read", "fail", head=B, at="2026-11-27T03:00:00+04:00"),
                               {"kind": "HEAD_CHANGED", "head": B, "merge_of_main": True, "from": A}])
        self.assertEqual(got[B]["read"]["result"], "fail")


class ReviewFindings(unittest.TestCase):
    """One test per finding the builder's review proved on the merged P6 (27-11)."""
    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def test_a_required_list_that_is_empty_or_short_never_gives_qa_passed(self):
        need = {"test_honesty": False, "scope": False, "ci": False, "read": False, "by_eye": False}
        self.assertIsNone(self.qa.verdict("1712", need, {}, A, ts=T0))                            # no result at all: nothing passed, whatever the list says
        got = self.qa.results([res(c) for c in ("test_honesty", "scope", "ci")])
        for need in ({}, {"test_honesty": True, "scope": True, "ci": True}, {"test_honesty": True, "scope": True, "ci": True, "read": True, "by_eye": None},
                     {"test_honesty": True, "scope": True, "ci": True, "read": "no", "by_eye": False}):
            with self.assertRaises(ValueError, msg=need):                                         # read and by_eye are said, true or false, never left out
                self.qa.verdict("1712", need, got, A, ts=T0)
        rules = dict(self.qa.load(), blocking=[])
        with self.assertRaises(ValueError):
            self.qa.verdict("1712", {"read": False, "by_eye": False}, {}, A, ts=T0, rules=rules)

    def test_newest_run_order_with_a_tie_string_run_ids_and_a_time_that_is_not_a_number(self):
        at = "2026-11-27T02:00:00+04:00"
        for order in (("pass", "fail"), ("fail", "pass")):                                        # same time, same run: the fail counts, whichever came first
            got = self.qa.results([res("ci", r, run=5, at=at) for r in order])
            self.assertEqual(got[A]["ci"]["result"], "fail", order)
        for order in ((("9", "fail"), ("10", "pass")), (("10", "pass"), ("9", "fail"))):          # run ids as text are numbers: 10 is newer than 9
            got = self.qa.results([res("ci", r, run=run, at=at) for run, r in order])
            self.assertEqual((got[A]["ci"]["result"], got[A]["ci"]["run_id"]), ("pass", "10"), order)
        got = self.qa.results([res("ci", "pass", run=1, at=float("nan")), res("ci", "fail", run=2, at=at)])
        self.assertEqual(got[A]["ci"]["result"], "fail")                                          # a time that is not a number never locks a result in
        self.assertEqual(self.qa.results([None, "x", res("ci")])[A]["ci"]["result"], "pass")      # a line that is not an event body is skipped

    def test_a_failed_read_is_not_carried_over_a_merge_of_main(self):
        got = self.qa.results([res("read", "fail"), {"kind": "HEAD_CHANGED", "head": B, "merge_of_main": True, "from": A}])
        self.assertEqual(got.get(B, {}), {})                                                      # only an APPROVE stands on the merge head


if __name__ == "__main__":
    unittest.main()
