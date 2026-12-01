"""live_gates.open_gates: the six gate values of a stage 2 to 6 row from the facts of its OPEN PR (pure), one table per gate."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402

NC = "not checked"
HEAD = "a" * 40
OTHER = "b" * 40
NOW = 2100000000


def row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x"), **kw)


def comment(body, login="Reader", at="2033-05-18T03:00:00Z", cid=1):
    return dict(id=cid, user=dict(login=login), body=body, created_at=at)


def facts(**kw):
    f = dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_author="Builder",
             checks=dict(runs=[["Tests passed", "success", 5], ["Scan", "success", 5], ["bifrost-point-map", "success", 5]], statuses=[["argos", "success", 5]]),
             reads=[comment("READ 12 aaaaaaaa APPROVE (Reader, x) ok")])
    f.update(kw)
    return f


def runs(*r, statuses=()):
    return dict(runs=[list(x) for x in r], statuses=[list(x) for x in statuses])


def g(f, r=None, gate=None):
    out = lg.open_gates(r or row(), f, NOW)
    return out["gates"][gate] if gate else out


class AllGreen(unittest.TestCase):
    def test_every_gate_passes_with_evidence_and_every_gate_has_a_basis(self):
        o = g(facts())
        self.assertEqual(o["gates"], dict(ci_scan="pass", pointmap="pass", ci="pass", read="pass", merge="pass", argos="pass"))
        self.assertEqual(sorted(o["basis"]), sorted(o["gates"]))
        self.assertTrue(all(isinstance(v, str) and v and "\n" not in v for v in o["basis"].values()))


class CheckGates(unittest.TestCase):
    """ci = 'Tests passed', ci_scan = 'Scan', pointmap = 'bifrost-point-map', argos = status 'argos'."""
    def table(self, gate, name, key="runs"):
        for state, want in (("success", "pass"), ("failure", "fail"), ("queued", "wait"), ("in_progress", "wait"), ("cancelled", "fail"), ("skipped", NC), ("weird", NC)):
            c = runs([name, state, 5]) if key == "runs" else runs(statuses=[[name, state, 5]])
            self.assertEqual(g(facts(checks=c), gate=gate), want, (gate, state))
        self.assertEqual(g(facts(checks=runs(["other", "success", 5])), gate=gate), NC)      # absent
        self.assertEqual(g(facts(checks=None), gate=gate), NC)

    def test_ci(self):
        self.table("ci", "Tests passed")

    def test_ci_scan(self):
        self.table("ci_scan", "Scan")

    def test_pointmap(self):
        self.table("pointmap", "bifrost-point-map")

    def test_argos_is_a_status_not_a_run(self):
        for state, want in (("success", "pass"), ("failure", "fail"), ("error", "fail"), ("pending", "wait")):
            self.assertEqual(g(facts(checks=runs(statuses=[["argos", state, 5]])), gate="argos"), want, state)
        self.assertEqual(g(facts(checks=runs(["argos", "success", 5])), gate="argos"), NC)
        self.assertEqual(g(facts(checks=runs()), gate="argos"), NC)

    def test_the_newest_run_of_a_name_decides_whatever_the_given_order(self):
        self.assertEqual(g(facts(checks=runs(["Tests passed", "success", 9], ["Tests passed", "failure", 3])), gate="ci"), "pass")
        self.assertEqual(g(facts(checks=runs(["Tests passed", "failure", 9], ["Tests passed", "success", 3])), gate="ci"), "fail")

    def test_a_repeated_run_with_no_readable_ts_is_not_checked(self):
        self.assertEqual(g(facts(checks=runs(["Tests passed", "success", None], ["Tests passed", "failure", 3])), gate="ci"), NC)

    def test_bifrost_repo_ci_counts_as_tests_passed_only_for_that_repo(self):
        c = runs(["Bifrost CI", "success", 5])
        self.assertEqual(g(facts(checks=c, repo="insyncalan/bifrost-2.0"), gate="ci"), "pass")
        self.assertEqual(g(facts(checks=c), gate="ci"), NC)
        self.assertEqual(g(facts(checks=c, repo="x/y"), gate="ci"), NC)


class ReadGate(unittest.TestCase):
    def rg(self, reads, r=None, **kw):
        return g(facts(reads=reads, **kw), r, "read")

    def test_approve_pass_changes_fail(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)")]), "pass")
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa CHANGES (Reader, x)")]), "fail")

    def test_newest_read_on_this_head_decides(self):
        old = comment("READ 12 aaaaaaaa CHANGES (Reader, x)", at="2033-05-18T03:00:00Z", cid=1)
        new = comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at="2033-05-18T04:00:00Z", cid=2)
        self.assertEqual(self.rg([old, new]), "pass")
        self.assertEqual(self.rg([new, old]), "pass")
        self.assertEqual(self.rg([dict(new, created_at="2033-05-18T02:00:00Z"), old]), "fail")

    def test_equal_time_changes_wins(self):
        a = comment("READ 12 aaaaaaaa APPROVE (Reader, x)", cid=1)
        c = comment("READ 12 aaaaaaaa CHANGES (Other, x)", login="Other", cid=2)
        self.assertEqual(self.rg([a, c]), "fail")

    def test_a_read_of_another_head_is_fail_stale(self):
        o = lg.open_gates(row(), facts(reads=[comment("READ 12 bbbbbbbb APPROVE (Reader, x)")]), NOW)
        self.assertEqual(o["gates"]["read"], "fail")
        self.assertIn("stale (head moved)", o["basis"]["read"])

    def test_a_read_on_this_head_beats_an_older_one_on_another_head(self):
        self.assertEqual(self.rg([comment("READ 12 bbbbbbbb CHANGES (Reader, x)", cid=1), comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at="2033-05-18T04:00:00Z", cid=2)]), "pass")

    def test_no_read_is_wait_at_stage_3_and_4_else_not_checked(self):
        for st, want in ((2, NC), (3, "wait"), (4, "wait"), (5, NC), (6, NC)):
            self.assertEqual(self.rg([], row(stage=st)), want, st)
            self.assertEqual(self.rg([comment("looks fine")], row(stage=st)), want, st)

    def test_reads_missing_is_not_checked_whatever_the_stage(self):
        f = facts()
        del f["reads"]
        self.assertEqual(g(f, row(stage=3), "read"), NC)

    def test_a_read_of_another_pr_is_not_counted(self):
        self.assertEqual(self.rg([comment("READ 99 aaaaaaaa APPROVE (Reader, x)")]), "wait")

    def test_a_read_that_is_not_a_line_of_its_own_is_not_counted(self):
        for b in ("> READ 12 aaaaaaaa APPROVE (Reader, x)", "ok\nREAD 12 aaaaaaaa APPROVE (Reader, x)", "READ 12 aaaaaaaa APPROVE"):
            self.assertEqual(self.rg([comment(b)]), "wait", b)

    def test_the_reader_must_be_the_commenter_and_not_the_owner_or_the_author(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login="Reader")]), "wait")      # commenter is not the named reader
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Owner-x, x)", login="Owner-x")]), "wait")    # the row's owner
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Builder, x)", login="Builder")]), "wait")    # the PR author
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (repost, x)", login="repost")]), "wait")

    def test_an_unreadable_or_future_time_is_not_counted(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=None)]), "wait")
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at="2099-01-01T00:00:00Z")]), "wait")


class MergeGate(unittest.TestCase):
    def mg(self, ms="CLEAN", ci="success", reads=None, **kw):
        c = runs(["Tests passed", ci, 5]) if ci else runs()
        return g(facts(merge_state=ms, checks=c, **({} if reads is None else dict(reads=reads))), gate="merge", **kw)

    def test_pass_only_with_ci_read_and_clean(self):
        self.assertEqual(self.mg(), "pass")
        self.assertNotEqual(self.mg(ci="queued"), "pass")
        self.assertNotEqual(self.mg(ci=None), "pass")
        self.assertNotEqual(self.mg(reads=[]), "pass")
        for ms in ("BLOCKED", "UNKNOWN"):
            self.assertEqual(self.mg(ms), "wait", ms)

    def test_fail_on_dirty_behind_or_red_ci(self):
        self.assertEqual(self.mg("DIRTY"), "fail")
        self.assertEqual(self.mg("BEHIND"), "fail")
        self.assertEqual(self.mg(ci="failure"), "fail")
        self.assertEqual(self.mg("DIRTY", ci=None, reads=[]), "fail")

    def test_wait_when_ci_is_running_or_read_is_missing(self):
        self.assertEqual(self.mg(ci="in_progress"), "wait")
        self.assertEqual(self.mg(reads=[]), "wait")

    def test_merge_state_missing_or_unknown_word_is_not_checked(self):
        for ms in (None, "", "CLEANISH", "clean"):
            self.assertEqual(self.mg(ms), NC, ms)
        f = facts()
        del f["merge_state"]
        self.assertEqual(g(f, gate="merge"), NC)


class NotCheckedEverywhere(unittest.TestCase):
    ALL = {k: NC for k in lg.GATE_IDS}

    def test_facts_of_another_pr(self):
        o = g(facts(pr=13))
        self.assertEqual(o["gates"], self.ALL)
        self.assertIn("PR 13", o["basis"]["ci"])

    def test_pr_given_as_text_is_the_same_pr(self):
        self.assertEqual(g(facts(pr="12"), gate="ci"), "pass")

    def test_row_without_pr(self):
        for r in (row(pr=None), row(pr="")):
            self.assertEqual(g(facts(), r)["gates"], self.ALL)

    def test_missing_or_bad_facts(self):
        for f in (None, [], "x", {}):
            self.assertEqual(g(f)["gates"], self.ALL, f)

    def test_head_missing_or_not_a_full_sha(self):
        for h in (None, "", "aaaaaaaa", "A" * 40, "z" * 40, 5):
            self.assertEqual(g(facts(head_sha=h))["gates"], self.ALL, h)

    def test_every_not_checked_gate_says_why(self):
        o = g(facts(pr=13))
        self.assertTrue(all(v.startswith("not checked: ") for v in o["basis"].values()))

    def test_no_pass_without_evidence_for_any_row_stage_and_empty_facts(self):
        for st in (2, 3, 4, 5, 6):
            o = lg.open_gates(row(stage=st), dict(pr=12, head_sha=HEAD), NOW)
            self.assertNotIn("pass", o["gates"].values(), st)


class Stages(unittest.TestCase):
    def test_outside_2_to_6_is_empty(self):
        for st in (0, 1, 7, 8, None, "4", True, 4.5):
            self.assertEqual(lg.open_gates(row(stage=st), facts(), NOW), {}, st)
        self.assertEqual(lg.open_gates(None, facts(), NOW), {})

    def test_stages_2_to_6_are_computed(self):
        for st in (2, 3, 4, 5, 6):
            self.assertEqual(g(facts(), row(stage=st), "ci"), "pass", st)

    def test_the_facts_are_not_changed(self):
        f = facts()
        import copy
        c = copy.deepcopy(f)
        lg.open_gates(row(), f, NOW)
        self.assertEqual(f, c)


class Patch(unittest.TestCase):
    def test_new_record_has_pr_head_at_gates_basis(self):
        new, notes = lg.live_gates_patch(row(), facts(), NOW)
        self.assertEqual(notes, [])
        self.assertEqual((new["pr"], new["head_sha"], new["at"]), (12, HEAD, NOW))
        self.assertEqual(sorted(new), ["at", "basis", "gates", "head_sha", "pr"])

    def test_unchanged_ignores_at(self):
        new, _ = lg.live_gates_patch(row(), facts(), NOW)
        self.assertEqual(lg.live_gates_patch(row(live_gates=new), facts(), NOW + 500), (None, ["already recorded: no change"]))

    def test_a_changed_gate_is_a_change(self):
        new, _ = lg.live_gates_patch(row(), facts(), NOW)
        again, notes = lg.live_gates_patch(row(live_gates=new), facts(merge_state="DIRTY"), NOW + 5)
        self.assertEqual((notes, again["gates"]["merge"]), ([], "fail"))

    def test_refused_pr_and_stage_and_not_checked_row(self):
        self.assertTrue(lg.live_gates_patch(row(), facts(pr=13), NOW)[1][0].startswith("REFUSED: "))
        for st in (1, 7):
            self.assertTrue(lg.live_gates_patch(row(stage=st), facts(), NOW)[1][0].startswith("REFUSED: "), st)
        self.assertTrue(lg.live_gates_patch(row(pr=None), facts(), NOW)[1][0].startswith("NOT CHECKED: "))
        self.assertTrue(lg.live_gates_patch(None, facts(), NOW)[1][0].startswith("NOT CHECKED: "))


if __name__ == "__main__":
    unittest.main()
