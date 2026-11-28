"""P8-06 / P8-07 / P8-08 pins (28-11): the per-row ancestry check, the done_check at MERGED and the Released-with-P0 path, on the REAL cut_run.py, the REAL
cut_plan.git_is_ancestor (scratch git repo) and the REAL decider. Fakes: only the done_check runner (an exit code) and, in one test, the ancestor answer.
Exact asserts on every event field (the older tests assert only the event type and the ticket).
Run: cd engine && python3 -B -W ignore -m unittest tests.test_p8_06_07_08_pins_28_11"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT))
import cut_plan  # noqa: E402
import cut_run  # noqa: E402
from bifrost import decider  # noqa: E402

MERGE = "b" * 40
TAG = "c" * 40
S5 = {"state": "5", "work": "active", "done_check_failed": False}


class DoneCheckAtMerged(unittest.TestCase):
    def test_p8_07_the_failed_event_names_the_ticket_and_the_merge_sha_and_nothing_else(self):
        for code in (1, 2, 4, 255, -1):
            got = cut_run.merge_done_check("1712", MERGE, lambda sha, c=code: c)
            self.assertEqual(got, {"result": "fail", "event": {"type": "MERGE_DONE_CHECK_FAILED", "ticket": "1712", "merge_sha": MERGE}}, "exit %d" % code)

    def test_p8_07_done_check_runs_once_on_the_merge_sha_it_was_given_not_on_the_ticket(self):
        seen = []
        got = cut_run.merge_done_check("1712", MERGE, lambda sha: seen.append(sha) or 0)
        self.assertEqual((seen, got), ([MERGE], {"result": "pass", "event": None}))

    def test_p8_07_a_runner_that_raises_is_not_checked_whatever_the_error_class(self):
        for exc in (RuntimeError("x"), OSError("y"), KeyError("z"), ValueError("w")):
            def boom(sha, e=exc):
                raise e
            self.assertEqual(cut_run.merge_done_check("1712", MERGE, boom), {"result": "not checked", "event": None}, repr(exc))

    def test_p8_07_exit_0_and_3_make_no_event_so_the_row_stays_clean_in_the_decider(self):
        for code, result in ((0, "pass"), (3, "not checked")):
            got = cut_run.merge_done_check("1712", MERGE, lambda sha, c=code: c)
            self.assertEqual((got["result"], got["event"]), (result, None))


class ReleasedWithP0(unittest.TestCase):
    def test_p8_08_the_real_chain_failed_done_check_then_inside_the_tag_is_released_with_a_p0_ticket(self):
        ev = cut_run.merge_done_check("1712", MERGE, lambda sha: 1)["event"]
        failed = decider.decide(S5, ev)
        self.assertEqual((failed["ok"], failed["state"]["state"], failed["state"]["done_check_failed"]), (True, "5", True))
        rel = cut_run.release_events([{"ticket": "1712", "merge_sha": MERGE}], TAG, lambda m, t: True)[0]
        done = decider.decide(failed["state"], rel)
        self.assertEqual((done["state"]["state"], done["state"]["done_check_failed"], done["row"]), ("6", True, "T32"))
        clean = decider.decide(S5, rel)                                     # no failed done check: plain Released row T31, not the P0 row T32
        self.assertEqual((clean["state"]["state"], clean["row"]), ("6", "T31"))

    def test_p8_08_a_failed_done_check_outside_the_tag_stays_merged_and_gets_no_released_row(self):
        failed = decider.decide(S5, cut_run.merge_done_check("1712", MERGE, lambda sha: 1)["event"])["state"]
        late = cut_run.release_events([{"ticket": "1712", "merge_sha": MERGE}], TAG, lambda m, t: False)[0]
        got = decider.decide(failed, late)
        self.assertEqual((got["state"]["state"], got["state"]["done_check_failed"]), ("5", True))
        self.assertNotEqual(got["row"], "T32")


class ReleasedCheckPerRow(unittest.TestCase):
    def test_p8_06_the_event_carries_every_field_and_the_ancestor_is_asked_merge_sha_first_tag_second(self):
        asked = []
        def anc(merge_sha, tag_sha):
            asked.append((merge_sha, tag_sha))
            return merge_sha != "m2"
        rows = [{"ticket": "1", "merge_sha": "m1"}, {"ticket": "2", "merge_sha": "m2"}, {"ticket": "3", "merge_sha": "m3"}]
        got = cut_run.release_events(rows, TAG, anc)
        self.assertEqual(asked, [("m1", TAG), ("m2", TAG), ("m3", TAG)])
        self.assertEqual(got, [{"type": "RELEASE_CHECK_PASSED", "ticket": "1", "merge_sha": "m1", "tag_sha": TAG},
                               {"type": "RELEASE_CHECK_FAILED", "ticket": "2", "merge_sha": "m2", "tag_sha": TAG},
                               {"type": "RELEASE_CHECK_PASSED", "ticket": "3", "merge_sha": "m3", "tag_sha": TAG}])

    def test_p8_06_a_git_error_stops_the_check_with_no_event_not_checked_is_never_a_pass(self):
        def anc(m, t):
            if m == "m2":
                raise cut_plan.GitError("git exit 128")
            return True
        with self.assertRaises(cut_plan.GitError):
            cut_run.release_events([{"ticket": "1", "merge_sha": "m1"}, {"ticket": "2", "merge_sha": "m2"}], TAG, anc)
        self.assertEqual(cut_run.release_events([], TAG, anc), [])

    def test_p8_06_real_git_before_the_tag_passes_the_tag_itself_passes_after_the_tag_fails(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("config", "user.email", "t@example.invalid")
            git("config", "user.name", "t")
            shas = []
            for name in ("one", "two", "three"):
                Path(d, name).write_text(name)
                git("add", name)
                git("commit", "-q", "-m", name)
                shas.append(git("rev-parse", "HEAD"))
            tag_sha = shas[1]
            rows = [{"ticket": "a", "merge_sha": shas[0]}, {"ticket": "b", "merge_sha": shas[1]}, {"ticket": "c", "merge_sha": shas[2]}]
            got = cut_run.release_events(rows, tag_sha, cut_plan.git_is_ancestor(d))
            self.assertEqual([(e["ticket"], e["type"]) for e in got],
                             [("a", "RELEASE_CHECK_PASSED"), ("b", "RELEASE_CHECK_PASSED"), ("c", "RELEASE_CHECK_FAILED")])
            self.assertTrue(all(e["tag_sha"] == tag_sha for e in got))
            self.assertEqual([e["merge_sha"] for e in got], shas)
            with self.assertRaises(cut_plan.GitError):                       # an unknown merge sha is NOT CHECKED, not a fail
                cut_run.release_events([{"ticket": "x", "merge_sha": "f" * 40}], tag_sha, cut_plan.git_is_ancestor(d))


if __name__ == "__main__":
    unittest.main()
