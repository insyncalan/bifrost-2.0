"""P5-05 gaps: the five measures by script every 2 hours. The row's first tests pin the shape of the five measures on one branch, that a merge of main is not
movement, one sweep through the command and the 2-hour rungs at hours 2 to 8. They leave open: how lines are counted (insertions plus deletions, against the merge
base), that the last commit time and head are the branch tip's, counting from the last logged head, a tests count passed through as given, the exact refusal texts
for a bad name, a path that is not a repository, that measuring touches nothing in the clone, what progress_measure reads from the ledger (the branch recorded,
the default name, the last logged head) and the hours between two rungs, where nothing is measured."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
H = 3600


def git(repo, *args, at=T0):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % at, GIT_COMMITTER_DATE="%d +0000" % at)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Fixture(unittest.TestCase):
    def setUp(self):
        from bifrost import build, dume, sweep
        self.build, self.dume, self.sweep = build, dume, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p505-")
        self.addCleanup(self.dir.cleanup)
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\ntwo\n")
        Path(self.repo, "b.txt").write_text("keep\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "row-1712")

    def work(self, text, name="a.txt", at=T0, msg="work"):
        Path(self.repo, name).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg, at=at)
        return git(self.repo, "rev-parse", "HEAD")

    def measure(self, **kw):
        return self.build.measures(self.repo, "row-1712", self.base, tests_passing=kw.pop("tests_passing", 0), **kw)


class Lines(Fixture):
    def test_a_changed_line_counts_as_one_insertion_and_one_deletion(self):
        self.work("ONE\ntwo\n")
        self.assertEqual(self.measure()["lines_changed"], 2)

    def test_a_deletion_only_change_counts_its_lines(self):
        self.work("", name="a.txt")
        self.assertEqual(self.measure()["lines_changed"], 2)           # "one" and "two" removed

    def test_lines_are_against_the_base_not_the_sum_of_commits(self):
        self.work("one\ntwo\nthree\n")
        self.work("one\ntwo\n", msg="undo")                              # back to the base text: two commits, no net change
        got = self.measure()
        self.assertEqual((got["commits"], got["lines_changed"]), (2, 0))

    def test_what_main_gained_after_the_branch_left_it_is_not_lines_of_the_branch(self):
        self.work("one\ntwo\nthree\n")
        git(self.repo, "checkout", "-q", "main")
        Path(self.repo, "m.txt").write_text("m1\nm2\nm3\nm4\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "main moves")
        self.assertEqual(self.measure()["lines_changed"], 1)


class Tip(Fixture):
    def test_the_last_commit_time_and_head_are_the_branch_tip(self):
        self.work("one\ntwo\nthree\n", at=T0 + 500)
        tip = self.work("one\ntwo\nthree\nfour\n", at=T0 + 900)
        got = self.measure()
        self.assertEqual((got["last_commit_ts"], got["head"]), (T0 + 900, tip))

    def test_the_last_commit_time_is_the_committer_date_not_the_author_date(self):
        Path(self.repo, "a.txt").write_text("x\n")
        git(self.repo, "add", "-A")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                   GIT_AUTHOR_DATE="%d +0000" % (T0 + 100), GIT_COMMITTER_DATE="%d +0000" % (T0 + 700))
        subprocess.run(["git", "-C", self.repo, "commit", "-q", "-m", "dates differ"], check=True, capture_output=True, env=env)
        self.assertEqual(self.measure()["last_commit_ts"], T0 + 700)

    def test_commits_count_from_the_last_logged_head(self):
        first = self.work("1\n", msg="c1")
        self.work("2\n", msg="c2")
        self.work("3\n", msg="c3")
        self.assertEqual(self.measure()["commits"], 3)
        self.assertEqual(self.measure(last_head=first)["commits"], 2)
        tip = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.measure(last_head=tip)["commits"], 0)

    def test_the_tests_count_is_passed_through_as_given(self):
        self.assertEqual(self.measure(tests_passing=0)["tests_passing"], 0)             # 0 is a number, not "not measured"
        self.assertIsNone(self.measure(tests_passing=None)["tests_passing"])             # the caller did not run them: stays None for the sweep
        self.assertEqual(self.measure(tests_passing=7)["tests_passing"], 7)

    def test_a_branch_not_in_this_clone_is_exactly_one_unmeasured_answer(self):
        got = self.build.measures(self.repo, "row-4040", self.base, tests_passing=5)
        self.assertEqual(got, {"branch_exists": False, "tests_passing": None, "commits": 0, "lines_changed": 0, "last_commit_ts": None, "head": None})

    def test_only_a_local_branch_counts_as_the_branch(self):
        git(self.repo, "tag", "row-5050")                                                # a tag of that name is not a branch
        self.assertFalse(self.build.measures(self.repo, "row-5050", self.base, tests_passing=1)["branch_exists"])


class Refusals(Fixture):
    def test_a_bad_branch_name_is_refused_with_its_text(self):
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(self.repo, "--upload-pack=x", self.base, tests_passing=0)
        self.assertEqual(str(c.exception), "not a branch name or sha: '--upload-pack=x'")

    def test_two_dots_in_a_name_are_refused(self):
        for bad in ("row..1712", "a/../b"):
            with self.subTest(bad):
                with self.assertRaises(RuntimeError) as c:
                    self.build.measures(self.repo, bad, self.base, tests_passing=0)
                self.assertEqual(str(c.exception), "not a branch name or sha: %r" % bad)

    def test_a_bad_last_head_is_refused_and_a_long_name_is_cut_in_the_message(self):
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(self.repo, "row-1712", self.base, tests_passing=0, last_head="-x")
        self.assertEqual(str(c.exception), "not a branch name or sha: '-x'")
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(self.repo, "-" + "z" * 100, self.base, tests_passing=0)
        self.assertEqual(str(c.exception), "not a branch name or sha: %r" % ("-" + "z" * 39))

    def test_a_non_string_name_is_refused(self):
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(self.repo, None, self.base, tests_passing=0)
        self.assertEqual(str(c.exception), "not a branch name or sha: 'None'")

    def test_a_folder_that_is_not_a_repository_is_an_error_not_a_missing_branch(self):
        nowhere = os.path.join(self.dir.name, "plain")
        os.mkdir(nowhere)
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(nowhere, "row-1712", self.base, tests_passing=0)
        self.assertTrue(str(c.exception).startswith("git rev-parse --verify failed (128): "), str(c.exception))

    def test_a_base_git_does_not_know_is_an_error(self):
        with self.assertRaises(RuntimeError) as c:
            self.build.measures(self.repo, "row-1712", "d" * 40, tests_passing=0)
        self.assertTrue(str(c.exception).startswith("git "), str(c.exception))


class Untouched(Fixture):
    def test_measuring_moves_no_ref_and_no_checkout(self):
        self.work("one\ntwo\nthree\n")
        git(self.repo, "checkout", "-q", "main")
        Path(self.repo, "scratch.txt").write_text("loose\n")                             # an untracked file of the clone
        before = (git(self.repo, "for-each-ref"), git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), git(self.repo, "status", "--porcelain"))
        self.measure(last_head=self.base)
        self.build.measures(self.repo, "row-9999", self.base, tests_passing=0)
        after = (git(self.repo, "for-each-ref"), git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), git(self.repo, "status", "--porcelain"))
        self.assertEqual(after, before)
        self.assertEqual(before[1], "main")


class FromTheLedger(Fixture):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.seq = T0, 0
        self.gw = self.dume.Gateway(self.path, now=lambda: self.now)
        self.addCleanup(self.gw.close)
        self.put("TICKET_CREATED", T0 - 10, 0)
        self.counts = []

    def put(self, kind, ts, stage, **body):
        self.seq += 1
        self.now = max(self.now, ts)
        got = self.gw.append({"ticket": "1712", "seq": self.seq, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "stage": stage,
                              "actor": "dume-bot", "role": "Engine", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)

    def fn(self, tests=lambda ticket: 4):
        return self.build.progress_measure(self.repo, self.path, tests_passing=tests)

    def test_only_the_build_progress_measure_is_taken_by_script(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        for name in ("merge_queue", "cut", "checks", "none", ""):
            self.assertIsNone(self.fn()("1712", name), name)

    def test_a_ticket_with_no_branch_created_is_not_measured(self):
        self.assertIsNone(self.fn()("1712", "build_progress"))
        self.assertIsNone(self.fn()("9999", "build_progress"))

    def test_the_branch_name_is_the_recorded_one_else_row_and_the_ticket(self):
        git(self.repo, "branch", "other-name")
        self.put("BRANCH_CREATED", T0, 2, branch="other-name", base=self.base)
        self.assertEqual(self.fn()("1712", "build_progress")["head"], self.base)
        self.assertTrue(self.fn()("1712", "build_progress")["branch_exists"])
        git(self.repo, "branch", "-D", "other-name")
        self.assertFalse(self.fn()("1712", "build_progress")["branch_exists"])           # the recorded name is the one looked for, not row-1712

    def test_the_base_is_the_one_recorded_and_the_tests_count_is_the_callers(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        self.work("one\ntwo\nthree\n")
        got = self.fn(tests=lambda ticket: 4 if ticket == "1712" else -1)("1712", "build_progress")
        self.assertEqual((got["tests_passing"], got["commits"], got["lines_changed"]), (4, 1, 1))
        self.assertIsNone(self.fn(tests=lambda ticket: None)("1712", "build_progress")["tests_passing"])

    def test_the_latest_branch_created_is_the_one_used(self):
        old = self.work("one\ntwo\nthree\n")
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        self.put("BRANCH_CREATED", T0 + H, 2, branch="row-1712", base=old)               # the branch was made again from a later base
        got = self.fn()("1712", "build_progress")
        self.assertEqual((got["commits"], got["lines_changed"]), (0, 0))

    def test_commits_count_from_the_head_of_the_last_logged_measure(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        first = self.work("1\n", msg="c1")
        self.work("2\n", msg="c2")
        self.assertEqual(self.fn()("1712", "build_progress")["commits"], 2)
        self.put("BUILD_PROGRESS_MEASURED", T0 + 2 * H, 2, measures={"head": first})
        self.assertEqual(self.fn()("1712", "build_progress")["commits"], 1)
        self.put("BUILD_PROGRESS_MEASURED", T0 + 4 * H, 2, measures=None)                # a log with no measures: counting restarts at the base
        self.assertEqual(self.fn()("1712", "build_progress")["commits"], 2)

    def test_a_measure_logged_before_the_branch_was_created_is_not_a_last_log(self):
        self.put("BUILD_PROGRESS_MEASURED", T0 - 5, 2, measures={"head": self.base})
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        first = self.work("1\n", msg="c1")
        self.put("BUILD_PROGRESS_MEASURED", T0 + H, 2, measures={"head": first})
        self.work("2\n", msg="c2")
        self.assertEqual(self.fn()("1712", "build_progress")["commits"], 1)

    def test_a_measure_logged_before_the_branch_was_created_does_not_move_the_count_from_even_when_its_head_is_a_branch_commit(self):
        early = self.work("1\n", msg="c1")
        self.put("BUILD_PROGRESS_MEASURED", T0 - 5, 2, measures={"head": early})
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        self.work("2\n", msg="c2")
        self.assertEqual(self.fn()("1712", "build_progress")["commits"], 2)              # counted from the recorded base, not from the early log's head

    def test_a_branch_created_with_no_name_is_looked_for_as_row_dash_the_ticket(self):
        tip = self.work("one\ntwo\nthree\n")
        self.put("BRANCH_CREATED", T0, 2, base=self.base)
        got = self.fn()("1712", "build_progress")
        self.assertEqual((got["branch_exists"], got["head"], got["commits"]), (True, tip, 1))
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "branch", "row_1712")
        git(self.repo, "branch", "-D", "row-1712")
        self.assertFalse(self.fn()("1712", "build_progress")["branch_exists"])           # row_1712 is not the default name

    def test_lines_are_against_the_merge_base_when_the_recorded_base_is_a_later_main(self):
        self.work("one\ntwo\nthree\n")
        git(self.repo, "checkout", "-q", "main")
        Path(self.repo, "m.txt").write_text("m1\nm2\nm3\nm4\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "main moves")
        later = git(self.repo, "rev-parse", "HEAD")
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=later)
        self.assertEqual(self.fn()("1712", "build_progress")["lines_changed"], 1)        # the branch's one line, not the four lines main has and the branch lacks


class BetweenRungs(Fixture):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.seq = T0, 0
        self.gw = self.dume.Gateway(self.path, now=lambda: self.now)
        self.addCleanup(self.gw.close)
        for kind, ts, stage, body in (("TICKET_CREATED", T0 - 10, 0, {}), ("BRANCH_CREATED", T0, 2, {"branch": "row-1712", "base": self.base})):
            self.seq += 1
            self.now = max(self.now, ts)
            self.gw.append({"ticket": "1712", "seq": self.seq, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "stage": stage,
                            "actor": "dume-bot", "role": "Engine", "ts": ts})

    def test_the_odd_hours_are_a_waiting_tick_with_nothing_measured(self):
        measure = self.build.progress_measure(self.repo, self.path, tests_passing=lambda ticket: self.fail("tests counted at an odd hour"))
        for hour in (1, 3, 5, 7):
            with self.subTest(hour):
                out = self.sweep.sweep(self.path, T0 + hour * H, measure=measure)
                got = [(e["event"]["kind"], e["event"].get("act"), e["event"].get("hour")) for e in out if e["ticket"] == "1712" and e["event"].get("hour") == hour]
                self.assertEqual(got, [("HOURLY_TICK", "waiting", hour)])                  # earlier rungs are made up as "missed" ticks, never measured now

    def test_the_even_hours_each_log_a_measure_with_the_branch_head(self):
        measure = self.build.progress_measure(self.repo, self.path, tests_passing=lambda ticket: 0)
        for hour in (0, 2):
            out = [e for e in self.sweep.sweep(self.path, T0 + hour * H, measure=measure) if e["event"]["kind"] == "BUILD_PROGRESS_MEASURED"]
            self.assertEqual(len(out), 1, hour)
            self.assertEqual((out[0]["event"]["hour"], out[0]["event"]["measures"]["head"], out[0]["event"]["measures"]["branch_exists"]), (hour, self.base, True))
            self.assertEqual(out[0]["ts"], T0 + hour * H)

    def test_a_measuring_script_that_fails_logs_not_checked_and_stops_nothing(self):
        def broken(ticket, name):
            raise RuntimeError("git went away")
        out = self.sweep.sweep(self.path, T0 + 4 * H, measure=broken)
        kinds = [e["event"]["kind"] for e in out if e["ticket"] == "1712"]
        self.assertNotIn("BUILD_STOPPED", kinds)
        self.assertNotIn("BUILD_REASSIGNED", kinds)
        logged = [e for e in out if e["event"]["kind"] == "BUILD_PROGRESS_MEASURED"]
        self.assertEqual([(e["result"], e["event"]["measures"]) for e in logged], [("not checked", None)])


if __name__ == "__main__":
    unittest.main()
