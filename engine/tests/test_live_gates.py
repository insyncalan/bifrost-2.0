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
        for b in ("> READ 12 aaaaaaaa APPROVE (Reader, x)", "ok\nREAD 12 aaaaaaaa APPROVE (Reader, x)"):
            self.assertEqual(self.rg([comment(b)]), "wait", b)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE")]), NC)      # a READ line with no reader name exists but cannot count

    def test_the_named_reader_must_not_be_the_owner_the_author_or_a_repost_and_is_then_not_checked(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Owner-x, x)", login="Owner-x")]), NC)      # the row's owner
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Builder, x)", login="Reader")]), NC)      # the PR author named in the line
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (repost, x)", login="Reader")]), NC)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Builder, x)")], r=row(stage=3)), NC)      # not wait: the line exists but does not count

    def test_a_relay_login_counts_for_a_real_named_reader(self):
        # CHANGED (was test_a_shared_commenter_login_counts_when_the_named_reader_is_not_the_author, any login): the ruling: the commenter login must equal the named reader OR be in RELAY_LOGINS
        for relay in ("dume", "Dume", "insyncalan"):
            self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login=relay)]), "pass", relay)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa CHANGES (Someone, x)", login="dume")]), "fail")
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)", login="reader")]), "pass")      # login equals the named reader

    def test_a_login_that_is_not_the_named_reader_and_not_a_relay_does_not_count(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login="shared-bot")]), NC)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login="shared-bot")], r=row(stage=3)), NC)      # not wait: the line exists but does not count

    def test_a_relay_login_does_not_help_when_the_named_reader_is_the_owner_or_the_author(self):
        for who in ("Owner-x", "Builder", "owner-x", "BUILDER"):
            self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (%s, x)" % who, login="dume")]), NC, who)
            self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (%s, x)" % who, login=who)]), NC, who)

    def test_a_commenter_that_is_the_owner_or_the_author_never_counts_even_for_another_named_reader(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login="Builder")]), NC)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Someone, x)", login="Owner-x")]), NC)

    def test_a_line_with_an_unreadable_or_future_time_is_not_checked(self):
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=None)]), NC)
        self.assertEqual(self.rg([comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at="2099-01-01T00:00:00Z")]), NC)


class ReadRecord(unittest.TestCase):
    """the row's read_record (read_record_write.py) and the comments are both used only on the exact head; the newest by time wins."""
    def rec(self, **kw):
        return dict(dict(sha8="aaaaaaaa", head=HEAD, verdict="APPROVE", by="Reader", commenter="dume", at=100), **kw)

    def rg(self, rr, reads=(), **kw):
        o = lg.open_gates(row(read_record=rr, **kw), facts(reads=list(reads)), NOW)
        return o["gates"]["read"]

    T_OLD, T_NEW = "2020-01-01T00:00:00Z", "2030-01-01T00:00:00Z"       # epoch 1577836800 and 1893456000

    def test_approve_on_this_head_is_pass_changes_is_fail(self):
        self.assertEqual(self.rg(self.rec()), "pass")
        self.assertEqual(self.rg(self.rec(verdict="CHANGES")), "fail")

    def test_the_newer_of_record_and_comment_wins_in_both_orders(self):
        old_changes = comment("READ 12 aaaaaaaa CHANGES (Reader, x)", at=self.T_OLD)
        self.assertEqual(self.rg(self.rec(at=1893456000), [old_changes]), "pass")      # fresh record APPROVE, older CHANGES comment
        new_changes = comment("READ 12 aaaaaaaa CHANGES (Reader, x)", at=self.T_NEW)
        self.assertEqual(self.rg(self.rec(at=1577836800), [new_changes]), "fail")      # older record APPROVE, newer CHANGES comment
        self.assertEqual(self.rg(self.rec(verdict="CHANGES", at=1577836800), [comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=self.T_NEW)]), "pass")
        self.assertEqual(self.rg(self.rec(verdict="CHANGES", at=1893456000), [comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=self.T_OLD)]), "fail")

    def test_equal_time_changes_wins_whichever_is_the_record(self):
        self.assertEqual(self.rg(self.rec(at=1577836800), [comment("READ 12 aaaaaaaa CHANGES (Reader, x)", at=self.T_OLD)]), "fail")
        self.assertEqual(self.rg(self.rec(verdict="CHANGES", at=1577836800), [comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=self.T_OLD)]), "fail")

    def test_a_record_of_another_head_alone_is_fail_stale(self):
        o = lg.open_gates(row(read_record=self.rec(sha8="bbbbbbbb")), facts(reads=[]), NOW)
        self.assertEqual(o["gates"]["read"], "fail")
        self.assertIn("stale (head moved)", o["basis"]["read"])

    def test_an_old_head_record_never_beats_a_fresh_comment_on_the_head(self):
        self.assertEqual(self.rg(self.rec(sha8="bbbbbbbb", verdict="CHANGES", at=1893456000), [comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=self.T_OLD)]), "pass")
        self.assertEqual(self.rg(self.rec(sha8="bbbbbbbb", verdict="APPROVE", at=1893456000), [comment("READ 12 aaaaaaaa CHANGES (Reader, x)", at=self.T_OLD)]), "fail")

    def test_a_record_that_names_another_pr_is_not_used(self):
        self.assertEqual(self.rg(self.rec(pr=99, verdict="CHANGES")), "wait")
        self.assertEqual(self.rg(self.rec(pr="12", verdict="CHANGES")), "fail")

    def test_absent_or_unusable_record_goes_to_the_comment_path(self):
        c = [comment("READ 12 aaaaaaaa APPROVE (Reader, x)")]
        for rr in (None, {}, "x", dict(sha8="")):
            self.assertEqual(self.rg(rr, c), "pass", rr)
        self.assertEqual(self.rg(None), "wait")

    def test_a_record_without_a_verdict_is_not_checked(self):
        self.assertEqual(self.rg(self.rec(verdict="MAYBE")), NC)

    def test_a_record_needs_neither_owner_nor_author_but_a_comment_does(self):
        f = facts(reads=[])
        del f["pr_author"]
        self.assertEqual(lg.open_gates(row(owner=None, read_record=self.rec()), f, NOW)["gates"]["read"], "pass")
        c = comment("READ 12 aaaaaaaa APPROVE (Reader, x)", at=self.T_NEW)
        self.assertEqual(lg.open_gates(row(owner=None, read_record=self.rec(at=1577836800)), facts(reads=[c]), NOW)["gates"]["read"], "pass")      # the uncounted comment leaves the record
        self.assertEqual(lg.open_gates(row(owner=None, read_record=self.rec(verdict="CHANGES", at=1577836800)), facts(reads=[c]), NOW)["gates"]["read"], "fail")

    def test_record_approve_gives_merge_pass(self):
        self.assertEqual(lg.open_gates(row(read_record=self.rec()), facts(reads=[]), NOW)["gates"]["merge"], "pass")


class Retraction(unittest.TestCase):
    """'READ <PR> <sha8> RETRACTED (Name, ...)' on the exact head cancels that reader's older APPROVE."""
    T1, T2, T3 = "2030-01-01T00:00:00Z", "2031-01-01T00:00:00Z", "2032-01-01T00:00:00Z"

    def appr(self, at, who="Reader", login=None, verdict="APPROVE", sha="aaaaaaaa", cid=1):
        return comment("READ 12 %s %s (%s, x)" % (sha, verdict, who), login=login or who, at=at, cid=cid)

    def retr(self, at, who="Reader", login=None, sha="aaaaaaaa", cid=2):
        return comment("READ 12 %s RETRACTED (%s, x)" % (sha, who), login=login or who, at=at, cid=cid)

    def rg(self, reads, **kw):
        o = lg.open_gates(row(**kw), facts(reads=reads), NOW)
        return o["gates"]["read"], o["gates"]["merge"], o["basis"]["read"]

    def test_parse_retraction(self):
        self.assertEqual(lg.parse_retraction("READ 12 aaaaaaaa RETRACTED (Reader, x) why"), dict(pr="12", sha8="aaaaaaaa", by="Reader"))
        self.assertIsNone(lg.parse_retraction("READ 12 aaaaaaaa RETRACTED")["by"])
        for t in ("> READ 12 aaaaaaaa RETRACTED (R)", "ok\nREAD 12 aaaaaaaa RETRACTED (R)", "READ 12 aaaa RETRACTED (R)", "READ 12 aaaaaaaa APPROVE (R)", None, 5):
            self.assertIsNone(lg.parse_retraction(t), t)

    def test_approve_then_retracted_by_the_same_reader_is_not_checked_and_merge_does_not_pass(self):
        v = self.rg([self.appr(self.T1), self.retr(self.T2)])
        self.assertEqual(v[:2], (NC, "wait"))
        self.assertIn("retracted", v[2])

    def test_a_relay_login_can_retract_for_the_named_reader(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2, login="dume")])[0], NC)

    def test_a_retraction_by_another_reader_leaves_the_approve(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2, who="Other")])[0], "pass")

    def test_a_retraction_from_a_login_that_is_neither_the_named_reader_nor_a_relay_is_ignored(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2, login="stranger")])[0], "pass")

    def test_a_retraction_older_than_the_approve_leaves_it(self):
        self.assertEqual(self.rg([self.retr(self.T1), self.appr(self.T2)])[0], "pass")

    def test_retracted_then_a_fresh_approve_is_pass(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2), self.appr(self.T3, cid=3)])[0], "pass")

    def test_a_changes_after_the_retraction_counts(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2), self.appr(self.T3, verdict="CHANGES", cid=3)])[0], "fail")

    def test_a_retraction_on_another_head_is_ignored(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T2, sha="bbbbbbbb")])[0], "pass")

    def test_equal_time_the_retraction_wins(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.retr(self.T1)])[0], NC)
        self.assertEqual(self.rg([self.retr(self.T1), self.appr(self.T1)])[0], NC)

    def test_a_retraction_of_another_pr_or_a_future_one_is_ignored(self):
        other_pr = comment("READ 99 aaaaaaaa RETRACTED (Reader, x)", login="Reader", at=self.T2)
        self.assertEqual(self.rg([self.appr(self.T1), other_pr])[0], "pass")
        self.assertEqual(self.rg([self.appr(self.T1), self.retr("2099-01-01T00:00:00Z")])[0], "pass")

    def test_a_retraction_cancels_a_record_approve_of_the_same_reader(self):
        rr = dict(sha8="aaaaaaaa", head=HEAD, verdict="APPROVE", by="Reader", commenter="dume", at=1577836800)
        self.assertEqual(self.rg([self.retr(self.T1)], read_record=rr)[0], NC)
        self.assertEqual(self.rg([self.retr(self.T1, who="Other")], read_record=rr)[0], "pass")

    def test_other_readers_approve_survives_the_retraction_of_the_first(self):
        self.assertEqual(self.rg([self.appr(self.T1), self.appr(self.T1, who="Second", cid=3), self.retr(self.T2)])[0], "pass")

    def test_a_retraction_leaves_a_comment_changes_standing(self):
        self.assertEqual(self.rg([self.appr(self.T1, verdict="CHANGES"), self.retr(self.T2)])[0], "fail")
        self.assertEqual(self.rg([self.appr(self.T1, verdict="CHANGES"), self.retr(self.T1)])[0], "fail")      # equal time too

    def test_a_retraction_leaves_a_read_record_changes_standing(self):
        rr = dict(sha8="aaaaaaaa", verdict="CHANGES", by="Reader", commenter="dume", at=1577836800)
        self.assertEqual(self.rg([self.retr(self.T1)], read_record=rr)[0], "fail")

    def test_a_relay_retraction_naming_the_changes_reader_leaves_it_standing(self):
        self.assertEqual(self.rg([self.appr(self.T1, verdict="CHANGES"), self.retr(self.T2, login="dume")])[0], "fail")

    def test_changes_then_retraction_then_a_fresh_approve_by_the_same_reader_is_pass(self):
        self.assertEqual(self.rg([self.appr(self.T1, verdict="CHANGES"), self.retr(self.T2), self.appr(self.T3, cid=3)])[0], "pass")

    def test_the_retracted_line_alone_is_no_read(self):
        self.assertEqual(self.rg([self.retr(self.T1)])[0], "wait")


class FutureChecks(unittest.TestCase):
    def test_a_future_failed_run_does_not_beat_the_earlier_success(self):
        c = runs(["Tests passed", "success", NOW - 50], ["Tests passed", "failure", NOW + 500])
        self.assertEqual(lg.open_gates(row(), facts(checks=c), NOW)["gates"]["ci"], "pass")

    def test_a_future_failed_status_does_not_beat_the_earlier_success(self):
        c = runs(statuses=[["argos", "success", NOW - 50], ["argos", "failure", NOW + 500]])
        self.assertEqual(lg.open_gates(row(), facts(checks=c), NOW)["gates"]["argos"], "pass")


class RecordTime(unittest.TestCase):
    def rec(self, **kw):
        return dict(dict(sha8="aaaaaaaa", head=HEAD, verdict="APPROVE", by="Reader", commenter="dume", at=100), **kw)

    def test_a_record_on_the_head_with_an_unreadable_at_is_not_used_alone_not_checked(self):
        for at in ("junk", None, "", [], True):
            o = lg.open_gates(row(read_record=self.rec(at=at)), facts(reads=[]), NOW)
            self.assertEqual((o["gates"]["read"], o["gates"]["merge"]), (NC, "wait"), at)

    def test_it_does_not_order_against_a_comment_the_comment_decides(self):
        c = [comment("READ 12 aaaaaaaa CHANGES (Reader, x)")]
        self.assertEqual(lg.open_gates(row(read_record=self.rec(at="junk")), facts(reads=c), NOW)["gates"]["read"], "fail")


class MergeGate(unittest.TestCase):
    def mg(self, ms="CLEAN", ci="success", reads=None, **kw):
        c = runs(["Tests passed", ci, 5]) if ci else runs()
        return g(facts(merge_state=ms, checks=c, **({} if reads is None else dict(reads=reads))), gate="merge", **kw)

    def test_pass_only_with_ci_read_and_clean(self):
        self.assertEqual(self.mg(), "pass")
        self.assertNotEqual(self.mg(ci="queued"), "pass")
        self.assertNotEqual(self.mg(ci=None), "pass")
        self.assertNotEqual(self.mg(reads=[]), "pass")
        for ms in ("BLOCKED", "UNKNOWN", "UNSTABLE", "DRAFT", "HAS_HOOKS"):      # GitHub's other mergeStateStatus values: not mergeable yet, not proven bad = wait
            self.assertEqual(self.mg(ms), "wait", ms)
        self.assertEqual(self.mg("UNSTABLE", ci="failure"), "fail")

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

    def test_unchanged_ignores_at_under_ten_minutes(self):
        # CHANGED (was test_unchanged_ignores_at, +500 only): the rule now is: unchanged and `at` under 600 s old = no change; from 600 s the same facts rewrite `at` so the feed's 1800 s limit is not hit by a quiet PR
        new, _ = lg.live_gates_patch(row(), facts(), NOW)
        self.assertEqual(lg.live_gates_patch(row(live_gates=new), facts(), NOW + 599), (None, ["already recorded: no change"]))
        again, notes = lg.live_gates_patch(row(live_gates=new), facts(), NOW + 600)
        self.assertEqual((notes, again["at"], again["gates"]), ([], NOW + 600, new["gates"]))
        for bad in (None, "x", True, NOW + 100):      # an `at` that is not a time before now is rewritten
            self.assertIsNotNone(lg.live_gates_patch(row(live_gates=dict(new, at=bad)), facts(), NOW)[0], bad)

    def test_now_that_is_not_a_finite_number_is_not_checked_not_a_crash(self):
        for n in (float("nan"), float("inf"), float("-inf"), "x", True):
            new, notes = lg.live_gates_patch(row(), facts(), n)
            self.assertEqual((new, notes[0][:13]), (None, "NOT CHECKED: "), n)
            self.assertEqual(lg.open_gates(row(), facts(), n)["gates"], {k: NC for k in lg.GATE_IDS}, n)

    def test_a_row_pr_none_text_is_not_the_pr_of_facts_without_one(self):
        f = facts()
        del f["pr"]
        for r in (row(pr="None"), row(pr="")):
            self.assertEqual(lg.open_gates(r, f, NOW)["gates"], {k: NC for k in lg.GATE_IDS})
        self.assertTrue(lg.live_gates_patch(row(pr="None"), f, NOW)[1][0].startswith("REFUSED: "))
        self.assertTrue(lg.live_gates_patch(row(), dict(f, pr=None), NOW)[1][0].startswith("REFUSED: "))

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
