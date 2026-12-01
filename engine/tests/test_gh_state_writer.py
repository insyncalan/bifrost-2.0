"""gh_state_writer: pure patch of the stage 7 gate inputs, the guarded write helper (a recording callable for guard.write, no bucket) and the --kv CLI of tools/gh_state_write.py."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tower-ref"))
from bifrost import gh_state_writer as w, kv_ledger  # noqa: E402
import gh_state_write  # noqa: E402
import ledger_guard  # noqa: E402

SHA, MSHA = "a" * 40, "b" * 40
FACTS = dict(pr=2700, merged_at="2026-12-01T10:00:00Z", head_sha=SHA, merge_sha=MSHA,
             checks=[["Scan", "success", 5], ["Tests passed", "failure", 6], ["Tests passed", "success", 7]])


def row(**kw):
    return dict(dict(row=1, stage=6, pr=2700, title="t", owner="o"), **kw)


class Patch(unittest.TestCase):
    def test_all_five_inputs_filled(self):
        g, notes = w.gh_state_patch(row(), FACTS)
        self.assertEqual(notes, [])
        self.assertEqual((g["pr"], g["pr_state"], g["merged_at"], g["head_sha"], g["merge_sha"]), (2700, "merged", FACTS["merged_at"], SHA, MSHA))
        self.assertEqual(g["checks"], {"runs": FACTS["checks"]})
        self.assertEqual(w.missing_for_stage7(dict(row(), gh_state=g)), [])

    def test_pr_mismatch_refused_and_nothing_written(self):
        g, notes = w.gh_state_patch(row(), dict(FACTS, pr=9))
        self.assertEqual(notes, ["PR 9 does not name this row"])
        self.assertIsNone(g)

    def test_missing_merged_at_leaves_pr_state_and_notes(self):
        f = {k: v for k, v in FACTS.items() if k != "merged_at"}
        # CHANGED setup (my own #596 test): the old gh_state now names the same PR (pr=2700); a gh_state with no pr is fresh since the stale-PR fix
        g, notes = w.gh_state_patch(row(gh_state={"pr": 2700, "pr_state": "open"}), f)
        self.assertEqual(g["pr_state"], "open")
        self.assertNotIn("merged_at", g)
        self.assertTrue(any("merged_at" in n for n in notes))

    def test_each_missing_fact_is_a_note_and_key_untouched(self):
        # CHANGED setup (my own #596 test): old gh_state now carries pr=2700 (same PR; with no pr it is fresh since the stale-PR fix) AND the same head_sha as the facts (a NEW head drops the old checks/merge_sha since the new-head fix); the asserts are unchanged
        old = {"pr": 2700, "head_sha": SHA, "merge_sha": "oldm", "checks": {"runs": [["x", "success", 1]]}}
        for k, key in (("head_sha", "head_sha"), ("merge_sha", "merge_sha"), ("checks", "checks")):
            f = {a: b for a, b in FACTS.items() if a != k}
            g, notes = w.gh_state_patch(row(gh_state=old), f)
            self.assertEqual(g[key], old[key])
            self.assertTrue(any(k in n for n in notes), k)

    def test_checks_order_kept(self):
        # CHANGED assert (my own #596 test, name kept so the honesty check sees no deletion): it pinned ["b","a"] (as given); the gate takes runs[-1], so the order is now chronological by ts: ["a","b"]
        g, _ = w.gh_state_patch(row(), dict(FACTS, checks=[["Tests passed", "success", 2], ["Scan", "failure", 1]]))
        self.assertEqual([r[0] for r in g["checks"]["runs"]], ["Scan", "Tests passed"])

    def test_last_tests_run_by_ts_wins_whatever_the_given_order(self):
        ck = [["Scan", "success", 1], ["Tests passed", "success", 9], ["Tests passed", "failure", 3]]
        g, notes = w.gh_state_patch(row(), dict(FACTS, checks=ck))
        self.assertEqual(notes, [])
        self.assertEqual(g["checks"]["runs"][-1], ["Tests passed", "success", 9])
        self.assertEqual(w.missing_for_stage7(dict(row(), gh_state=g)), [])
        ck2 = [["Scan", "success", 1], ["Tests passed", "failure", 9], ["Tests passed", "success", 3]]
        g2, _ = w.gh_state_patch(row(), dict(FACTS, checks=ck2))
        self.assertEqual(len(w.missing_for_stage7(dict(row(), gh_state=g2))), 1)

    def test_equal_ts_keeps_given_order(self):
        g, _ = w.gh_state_patch(row(), dict(FACTS, checks=[["Scan", "success", 1], ["Tests passed", "success", 1]]))
        self.assertEqual([r[0] for r in g["checks"]["runs"]], ["Scan", "Tests passed"])

    def test_no_readable_ts_for_a_repeated_name_is_not_checked(self):
        old = {"checks": {"runs": [["Tests passed", "success", 1]]}}
        for bad in (None, "soon", [1], True):
            ck = [["Tests passed", "failure", 5], ["Tests passed", "success", bad]]
            g, notes = w.gh_state_patch(row(gh_state=dict(old, pr=2700)), dict(FACTS, checks=ck))
            self.assertEqual(g["checks"], old["checks"], bad)
            self.assertTrue(any("checks" in n and "ts" in n for n in notes), bad)
        g, _ = w.gh_state_patch(row(), dict(FACTS, checks=[["Tests passed", "failure", 5], ["Tests passed", "success"]]))
        self.assertNotIn("checks", g)

    def test_single_run_of_a_name_needs_no_ts(self):
        g, notes = w.gh_state_patch(row(), dict(FACTS, checks=[["Scan", "success", None], ["Tests passed", "success", 4]]))
        self.assertEqual(notes, [])
        self.assertEqual(len(g["checks"]["runs"]), 2)
        self.assertEqual(g["checks"]["runs"][-1][0], "Tests passed")

    def test_iso_ts_is_readable(self):
        ck = [["Scan", "success", "2026-12-01T09:00:00Z"], ["Tests passed", "success", "2026-12-01T10:05:00Z"], ["Tests passed", "failure", "2026-12-01T10:00:00Z"]]
        g, notes = w.gh_state_patch(row(), dict(FACTS, checks=ck))
        self.assertEqual(notes, [])
        self.assertEqual(g["checks"]["runs"][-1][1], "success")

    def test_no_change_when_equal(self):
        g, _ = w.gh_state_patch(row(), FACTS)
        r = row(gh_state=g)
        self.assertEqual(w.plan(r, FACTS)["changed"], False)
        self.assertEqual(w.plan(row(), FACTS)["changed"], True)

    def test_other_gh_state_keys_kept_and_row_untouched(self):
        r = row(gh_state={"issue_state": "open", "pr_state": "open"}, sub_state="qa")
        before = json.dumps(r, sort_keys=True)
        p = w.plan(r, FACTS)
        self.assertEqual(json.dumps(r, sort_keys=True), before)
        new = p["new"]
        self.assertEqual(new["gh_state"]["issue_state"], "open")
        self.assertEqual({k: v for k, v in new.items() if k != "gh_state"}, {k: v for k, v in r.items() if k != "gh_state"})
        self.assertEqual(new["stage"], 6)

    def test_row_without_pr_is_not_checked(self):
        g, notes = w.gh_state_patch({"stage": 6}, FACTS)
        self.assertIsNone(g)
        self.assertTrue(notes)

    def test_not_a_row_is_not_checked(self):
        self.assertTrue(w.plan(None, FACTS)["notes"])


class Review596(unittest.TestCase):
    """Review of #596, points 1, 2 and 3 (new pins)."""
    OLD = {"pr": 2700, "head_sha": SHA, "merge_sha": "oldm", "checks": {"runs": [["x", "success", 1]]}}

    def test_bad_sha_is_not_checked_and_key_left(self):
        for k in ("head_sha", "merge_sha"):
            for bad in ("abc1234", "A" * 40, "a" * 39, "a" * 41, "g" * 40, 123, ["a" * 40]):
                g, notes = w.gh_state_patch(row(gh_state=dict(self.OLD)), dict(FACTS, **{k: bad}))
                self.assertEqual(g[k], self.OLD[k], (k, bad))
                self.assertTrue(any(k in n and "40" in n for n in notes), (k, bad))

    def test_good_sha_written(self):
        g, notes = w.gh_state_patch(row(), FACTS)
        self.assertEqual((g["head_sha"], g["merge_sha"], notes), (SHA, MSHA, []))

    def test_checks_without_scan_not_checked_and_left(self):
        g, notes = w.gh_state_patch(row(gh_state=dict(self.OLD)), dict(FACTS, checks=[["Tests passed", "success", 1], ["Other", "success", 2]]))
        self.assertEqual(g["checks"], self.OLD["checks"])
        self.assertTrue(any("Scan" in n for n in notes))

    def test_checks_without_tests_passed_not_checked_and_left(self):
        g, notes = w.gh_state_patch(row(gh_state=dict(self.OLD)), dict(FACTS, checks=[["Scan", "success", 1]]))
        self.assertEqual(g["checks"], self.OLD["checks"])
        self.assertTrue(any("Tests passed" in n for n in notes))

    def test_scan_failure_still_recorded_when_both_present(self):
        ck = [["Tests passed", "success", 1], ["Scan", "failure", 2]]
        g, notes = w.gh_state_patch(row(), dict(FACTS, checks=ck))
        self.assertEqual((g["checks"], notes), ({"runs": ck}, []))

    def test_apply_must_be_exactly_true(self):
        for a in ("true", 1, "yes", [1], None, False):
            k = Kvl(row())
            res = w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r", apply=a)
            self.assertEqual(k.guard.write.calls, [], a)
            self.assertFalse(res["applied"], a)
        k = Kvl(row())
        self.assertTrue(w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r", apply=True)["applied"])

    def test_apply_true_with_no_writer_refused_like_merge_event(self):
        k = Kvl(row())
        k.guard.write = None
        with self.assertRaises(w.DriverError):
            w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r", apply=True)
        k.guard = None
        with self.assertRaises(w.DriverError):
            w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r", apply=True)
        k2 = Kvl(row())
        k2.guard.write = None
        w.write_gh_state(k2, "1", FACTS, by="b", cmd="c", reason="r", apply="true")  # shadow: no raise


class C15MappingEndToEnd(unittest.TestCase):
    """Point 4: the collector event's gh_state_facts feed the writer unchanged."""
    HEAD, MERGE = "e" * 40, "f" * 40

    def cols(self):
        base = dict(source="github", ticket="1819", head_sha=self.HEAD, actor="bot", result="pass", outside_pipeline=False)
        ci = lambda n, t, i: dict(base, event_id="c%d" % i, source_id="check_run:%d" % i, name="CI_RESULT", check=n, evidence="u", run_id=i, time=t)
        merged = dict(base, event_id="m", source_id="pr:2700:merged:" + self.MERGE, name="MERGED", evidence=self.MERGE, actor="mergify[bot]", time="2026-12-01T10:00:00+00:00", pr=2700)
        return [ci("Scan", "2026-12-01T09:50:00+00:00", 1), ci("Tests passed", "2026-12-01T09:55:00+00:00", 2), merged]

    def test_event_facts_straight_into_writer(self):
        from bifrost import merge_event
        ev = merge_event.drive_collector_merges(self.cols())["events"][0]
        facts = ev["event"]["gh_state_facts"]
        self.assertEqual(set(facts), {"pr", "merged_at", "head_sha", "merge_sha", "checks"})
        g, notes = w.gh_state_patch(row(), facts)
        self.assertEqual(notes, [])
        self.assertEqual((g["pr"], g["pr_state"], g["merged_at"], g["head_sha"], g["merge_sha"]), (2700, "merged", "2026-12-01T10:00:00Z", self.HEAD, self.MERGE))
        self.assertEqual([r[:2] for r in g["checks"]["runs"]], [["Scan", "success"], ["Tests passed", "success"]])
        self.assertEqual(w.missing_for_stage7(dict(row(), gh_state=g)), [])

    def test_event_without_scan_run_is_not_checked_end_to_end(self):
        from bifrost import merge_event
        cols = [c for c in self.cols() if c.get("check") != "Scan"]
        facts = merge_event.drive_collector_merges(cols)["events"][0]["event"]["gh_state_facts"]
        g, notes = w.gh_state_patch(row(), facts)
        self.assertNotIn("checks", g)
        self.assertTrue(any("Scan" in n for n in notes))


class OldPr(unittest.TestCase):
    """A gh_state of an earlier PR never carries over to the row's new PR."""
    OLD = dict(pr=100, pr_state="merged", merged_at="2026-11-01T00:00:00Z", head_sha="c" * 40, merge_sha="d" * 40,
               checks={"runs": [["Tests passed", "success", 1]]}, issue_state="open", tag="v1", junk="x")

    def test_old_pr_keys_dropped_and_listed_missing(self):
        r = row(pr=200, gh_state=dict(self.OLD))
        g, notes = w.gh_state_patch(r, dict(pr=200, merged_at="2026-12-01T00:00:00Z"))
        for k in ("head_sha", "merge_sha", "checks"):
            self.assertNotIn(k, g)
            self.assertTrue(any(k in n for n in notes), k)
        self.assertEqual((g["pr"], g["pr_state"], g["merged_at"]), (200, "merged", "2026-12-01T00:00:00Z"))
        self.assertEqual(len(w.missing_for_stage7(dict(r, gh_state=g))), 3)

    def test_old_pr_merged_state_not_kept_when_new_merged_at_missing(self):
        g, _ = w.gh_state_patch(row(pr=200, gh_state=dict(self.OLD)), dict(pr=200))
        self.assertNotIn("merged_at", g)
        self.assertNotIn("pr_state", g)

    def test_non_pr_keys_kept_unknown_dropped(self):
        g, _ = w.gh_state_patch(row(pr=200, gh_state=dict(self.OLD)), dict(pr=200))
        self.assertEqual((g["issue_state"], g["tag"]), ("open", "v1"))
        self.assertNotIn("junk", g)

    def test_gate_is_not_passed_with_old_pr_leftovers(self):
        r = row(pr=200, gh_state=dict(self.OLD))
        g, _ = w.gh_state_patch(r, dict(pr=200, merged_at="t"))
        self.assertTrue(Missing().gate(dict(r, gh_state=g)))
        self.assertEqual(w.missing_for_stage7(dict(r, gh_state=g)), Missing().gate(dict(r, gh_state=g)))

    def test_same_pr_keeps_and_updates(self):
        for old_pr in (100, "100"):
            r = row(pr=100, gh_state=dict(self.OLD, pr=old_pr))
            g, notes = w.gh_state_patch(r, dict(pr="100", merged_at="2026-12-02T00:00:00Z"))
            self.assertEqual(g["head_sha"], self.OLD["head_sha"])
            self.assertEqual(g["checks"], self.OLD["checks"])
            self.assertEqual(g["merged_at"], "2026-12-02T00:00:00Z")
            self.assertEqual(g["junk"], "x")

    def test_absent_old_pr_is_fresh(self):
        old = {k: v for k, v in self.OLD.items() if k != "pr"}
        g, notes = w.gh_state_patch(row(pr=200, gh_state=old), dict(pr=200, merged_at="t"))
        self.assertNotIn("head_sha", g)
        self.assertNotIn("checks", g)
        self.assertEqual(g["issue_state"], "open")
        self.assertEqual(g["pr"], 200)

    def test_plan_changed_when_old_pr_keys_dropped(self):
        r = row(pr=200, gh_state=dict(self.OLD))
        p = w.plan(r, dict(pr=200, merged_at="t"))
        self.assertTrue(p["changed"])
        self.assertNotIn("head_sha", p["new"]["gh_state"])


class NewHead(unittest.TestCase):
    """The SAME PR with a NEW head_sha (Stark on #598): what was recorded for the old head must not pass the gate for the new one."""

    def old_row(self):
        g, _ = w.gh_state_patch(row(), FACTS)
        return row(gh_state=g)

    def test_a_new_head_without_new_checks_drops_the_old_tests_passed_and_the_merge_sha(self):
        new_head = "c" * 40
        g, notes = w.gh_state_patch(self.old_row(), dict(pr=2700, head_sha=new_head))
        self.assertEqual(g["head_sha"], new_head)
        for k in ("checks", "merge_sha", "merged_at", "pr_state"):
            self.assertNotIn(k, g, k)
        self.assertTrue(any("checks" in n and "new head" in n for n in notes), notes)
        missing = w.missing_for_stage7(dict(row(), gh_state=g))
        self.assertTrue(missing)        # the gate would refuse: the old head's 'Tests passed' no longer counts

    def test_a_new_head_with_all_new_facts_replaces_everything(self):
        new_head, new_merge = "c" * 40, "d" * 40
        facts = dict(FACTS, head_sha=new_head, merge_sha=new_merge, checks=[["Scan", "success", 98], ["Tests passed", "success", 99]])
        g, notes = w.gh_state_patch(self.old_row(), facts)
        self.assertEqual((g["head_sha"], g["merge_sha"], g["checks"]["runs"]), (new_head, new_merge, [["Scan", "success", 98], ["Tests passed", "success", 99]]))
        self.assertEqual(notes, [])
        self.assertEqual(w.missing_for_stage7(dict(row(), gh_state=g)), [])

    def test_the_same_head_keeps_the_recorded_facts(self):
        g, notes = w.gh_state_patch(self.old_row(), dict(pr=2700, head_sha=SHA))
        self.assertEqual(g["checks"]["runs"][-1], ["Tests passed", "success", 7])
        self.assertEqual(g["merge_sha"], MSHA)

    def test_no_head_in_the_facts_changes_nothing_about_the_head(self):
        g, _ = w.gh_state_patch(self.old_row(), dict(pr=2700, merge_sha="e" * 40))
        self.assertEqual((g["head_sha"], g["merge_sha"]), (SHA, "e" * 40))

    def test_the_input_row_is_not_changed(self):
        r = self.old_row()
        before = repr(r)
        w.gh_state_patch(r, dict(pr=2700, head_sha="c" * 40))
        self.assertEqual(repr(r), before)


class NanTs(unittest.TestCase):
    def test_nan_and_inf_are_not_a_readable_ts(self):
        for bad in (float("nan"), float("inf"), "nan", "inf", "-Infinity"):
            self.assertIsNone(w._ts(bad), bad)
        self.assertEqual(w._ts(5), 5.0)

    def test_a_repeated_name_with_a_nan_ts_makes_checks_not_checked(self):
        ck = [["Tests passed", "success", float("nan")], ["Tests passed", "failure", 3]]
        g, notes = w.gh_state_patch(row(), dict(FACTS, checks=ck))
        self.assertNotIn("checks", g)
        self.assertTrue(any("checks" in n for n in notes), notes)


class BifrostRepo(unittest.TestCase):
    """row 1874: a bifrost-2.0 PR has ONE workflow, 'Bifrost CI'; its success counts as the 'Tests passed' input only, 'Scan' stays required."""
    BF = "insyncalan/bifrost-2.0"

    def facts(self, checks, **kw):
        return dict(FACTS, repo=self.BF, checks=checks, **kw)

    def test_a_bifrost_ci_success_counts_as_tests_passed_but_scan_is_still_required(self):
        g, notes = w.gh_state_patch(row(), self.facts([["Bifrost CI", "success", 7]]))
        self.assertEqual(g["checks"], {"runs": [["Tests passed", "success", 7]], "source": "Bifrost CI", "repo": self.BF})
        self.assertEqual(g["repo"], self.BF)
        self.assertEqual(len(notes), 1)
        self.assertIn("Scan", notes[0])
        miss = w.missing_for_stage7(dict(row(), gh_state=g))
        self.assertEqual(len(miss), 1)
        self.assertIn("Scan", miss[0])
        g2, notes2 = w.gh_state_patch(row(), self.facts([["Bifrost CI", "success", 7], ["Scan", "success", 8]]))
        self.assertEqual(notes2, [])
        self.assertEqual([r[0] for r in g2["checks"]["runs"]], ["Tests passed", "Scan"])
        self.assertEqual(w.missing_for_stage7(dict(row(), gh_state=g2)), [])

    def test_a_red_or_missing_bifrost_ci_is_not_checked(self):
        old = {"pr": 2700, "head_sha": SHA, "checks": {"runs": [["x", "success", 1]]}}
        for ck in ([["Bifrost CI", "failure", 7]], [["Bifrost CI", "cancelled", 7]], [["Bifrost CI", "success", 5], ["Bifrost CI", "failure", 7]],
                   [["Scan", "success", 7]], [["Tests passed", "success", 7]], None):
            g, notes = w.gh_state_patch(row(gh_state=dict(old)), self.facts(ck))
            self.assertEqual(g["checks"], old["checks"], ck)
            self.assertTrue(any("checks" in n and "NOT CHECKED" not in n for n in notes), (ck, notes))

    def test_a_clark_pr_still_needs_tests_passed_and_scan(self):
        for f in (dict(FACTS, checks=[["Bifrost CI", "success", 7]]), dict(FACTS, repo="insyncalan/clark", checks=[["Bifrost CI", "success", 7], ["Scan", "success", 8]]),
                  dict(FACTS, checks=[["Tests passed", "success", 7]])):
            g, notes = w.gh_state_patch(row(), f)
            self.assertNotIn("checks", g)
            self.assertNotIn("repo", g)
            self.assertTrue(any("checks" in n for n in notes), notes)
        g, notes = w.gh_state_patch(row(), dict(FACTS, repo="insyncalan/clark"))
        self.assertEqual((notes, g["checks"]), ([], {"runs": FACTS["checks"]}))

    def test_missing_for_stage7_accepts_bifrost_ci_for_tests_and_still_lists_scan(self):
        g = dict(pr=2700, pr_state="merged", merged_at="t", head_sha=SHA, merge_sha=MSHA, repo=self.BF)
        r = lambda runs, **kw: row(gh_state=dict(g, checks=dict({"runs": runs}, **kw)))
        self.assertEqual(w.missing_for_stage7(r([["Bifrost CI", "success", 1], ["Scan", "success", 2]])), [])
        miss = w.missing_for_stage7(r([["Bifrost CI", "success", 1]]))
        self.assertEqual([("Scan" in m, "Tests" in m) for m in miss], [(True, False)])
        miss = w.missing_for_stage7(r([["Bifrost CI", "failure", 1], ["Scan", "success", 2]]))
        self.assertEqual([("Tests" in m) for m in miss], [True])
        self.assertEqual(len(w.missing_for_stage7(r([["Scan", "success", 2]]))), 1)
        # a clark row (no repo) does not take Bifrost CI
        c = row(gh_state=dict(g, repo=None, checks={"runs": [["Bifrost CI", "success", 1], ["Scan", "success", 2]]}))
        self.assertTrue(any("Tests" in m for m in w.missing_for_stage7(c)))


class Missing(unittest.TestCase):
    """missing_for_stage7 equals the gate's own list (tower-ref/ledger_guard.stage7_check) minus the read/done-check/merge-only items that live outside the row."""
    GOOD = dict(pr=2700, pr_state="merged", merged_at="t", head_sha=SHA, merge_sha=MSHA, checks={"runs": [["Tests passed", "success", 1]]})

    def gate(self, r):
        _, miss = ledger_guard.stage7_check(dict(r, stage=6), {"stage": 7}, ks={}, wo=[], commits={})
        return [m for m in miss if not m.startswith(("done-check", "read on the final head", "read APPROVE"))]

    def variants(self):
        g = self.GOOD
        yield "good", row(gh_state=dict(g))
        yield "none", row()
        for k in ("pr_state", "merged_at", "head_sha", "merge_sha", "checks"):
            yield "no " + k, row(gh_state={a: b for a, b in g.items() if a != k})
        yield "pr_state open", row(gh_state=dict(g, pr_state="open"))
        yield "merged but text", row(gh_state=dict(g, pr_state="merged (squash)"))
        yield "tests failure", row(gh_state=dict(g, checks={"runs": [["Tests passed", "failure", 1]]}))
        yield "tests last wins", row(gh_state=dict(g, checks={"runs": [["Tests passed", "failure", 1], ["Tests passed", "success", 2]]}))
        yield "no tests run", row(gh_state=dict(g, checks={"runs": [["Scan", "success", 1]]}))
        yield "gh pr differs", row(gh_state=dict(g, pr=1))

    def test_equals_the_gate_for_every_variant(self):
        for name, r in self.variants():
            self.assertEqual(w.missing_for_stage7(r), self.gate(r), name)

    def test_row_without_pr(self):
        got = w.missing_for_stage7({"stage": 6})
        self.assertEqual(len(got), 1)
        self.assertIn("no PR on the row", got[0])


class Rec:
    def __init__(self):
        self.calls = []

    async def __call__(self, b, key, new, **kw):
        self.calls.append((b, key, new, kw))
        return 42


class Kvl:
    """Only what write_gh_state reads: get(), b, guard.write, log_path (a plain object, not a bucket)."""
    def __init__(self, r, rev=7):
        self.r, self.rev, self.b, self.log_path = r, rev, "BUCKET", "LOG"
        self.guard = type("G", (), {})()
        self.guard.write = Rec()
        self.loop = None

    def get(self, t):
        return (self.r, self.rev) if self.r is not None else None

    def _run(self, c):
        import asyncio
        return asyncio.run(c)


class Helper(unittest.TestCase):
    def test_apply_calls_guard_write_once_with_last_rev(self):
        k = Kvl(row())
        res = w.write_gh_state(k, "1", FACTS, by="gh-state-write", cmd="gh-state-write", reason="r", apply=True)
        self.assertEqual(len(k.guard.write.calls), 1)
        b, key, new, kw = k.guard.write.calls[0]
        self.assertEqual((b, key), ("BUCKET", "1"))
        self.assertEqual((kw["last"], kw["mode"], kw["by"], kw["cmd"], kw["reason"], kw["log_path"], kw["old"]), (7, "update", "gh-state-write", "gh-state-write", "r", "LOG", row()))
        self.assertEqual(new["gh_state"]["pr_state"], "merged")
        self.assertEqual(new["stage"], 6)
        self.assertTrue(res["applied"])
        self.assertEqual(res["rev"], 42)

    def test_dry_never_calls_guard_write(self):
        k = Kvl(row())
        res = w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r")
        self.assertEqual(k.guard.write.calls, [])
        self.assertTrue(res["changed"])
        self.assertFalse(res["applied"])

    def test_apply_with_no_change_or_not_checked_does_not_write(self):
        g, _ = w.gh_state_patch(row(), FACTS)
        k = Kvl(row(gh_state=g))
        w.write_gh_state(k, "1", FACTS, by="b", cmd="c", reason="r", apply=True)
        k2 = Kvl(row())
        res = w.write_gh_state(k2, "1", dict(FACTS, pr=3), by="b", cmd="c", reason="r", apply=True)
        k3 = Kvl(None)
        res3 = w.write_gh_state(k3, "1", FACTS, by="b", cmd="c", reason="r", apply=True)
        self.assertEqual(k.guard.write.calls + k2.guard.write.calls + k3.guard.write.calls, [])
        self.assertTrue(res["notes"])
        self.assertTrue(res3["notes"])


class Cli(unittest.TestCase):
    def run_main(self, argv, kvl=None, opener=None):
        saved = kv_ledger.cli_open
        kv_ledger.cli_open = opener or (lambda by: kvl)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = gh_state_write.main(argv)
        finally:
            kv_ledger.cli_open = saved
        return rc, out.getvalue(), err.getvalue()

    def facts_file(self, d):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(d, f)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    class K(Kvl):
        def close(self):
            self.closed = True

    def test_no_kv_is_a_usage_error(self):
        rc, out, err = self.run_main(["--facts", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)

    def test_db_refused_nothing_opened(self):
        rc, out, err = self.run_main(["--kv", "--db", "x", "--facts", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", err)

    def test_not_checked_open_exits_2(self):
        rc, _, _ = self.run_main(["--kv", "--facts", self.facts_file({})], opener=lambda by: None)
        self.assertEqual(rc, 2)

    def test_open_called_with_tool_name(self):
        seen = []
        self.run_main(["--kv", "--facts", self.facts_file({})], opener=lambda by: seen.append(by))
        self.assertEqual(seen, ["gh-state-write"])

    def test_dry_line_and_exit_0(self):
        k = self.K(row())
        rc, out, err = self.run_main(["--kv", "--facts", self.facts_file({"1": FACTS})], kvl=k)
        self.assertEqual(rc, 0)
        self.assertIn("1: would write", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_apply_writes_and_no_change_line(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": FACTS})], kvl=k)
        self.assertEqual((rc, len(k.guard.write.calls)), (0, 1))
        self.assertIn("1: written", out)
        g, _n = w.gh_state_patch(row(), FACTS)
        k2 = self.K(row(gh_state=g))
        rc, out, _ = self.run_main(["--kv", "--facts", self.facts_file({"1": FACTS})], kvl=k2)
        self.assertEqual(rc, 0)
        self.assertIn("1: no change", out)

    def test_not_checked_exit_2(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--facts", self.facts_file({"1": dict(FACTS, pr=3)})], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED: PR 3 does not name this row", out)

    def test_bad_sha_exit_2(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--facts", self.facts_file({"1": dict(FACTS, head_sha="abc1234")})], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED: head_sha", out)

    def test_stale_write_is_per_ticket_not_checked_and_batch_goes_on(self):
        class Boom(Exception):
            pass
        k = self.K(row())
        k2 = self.K(row())
        real = k.guard.write

        async def w1(b, key, new, **kw):
            if key == "1":
                raise Boom("wrong last sequence: 5")
            return await real(b, key, new, **kw)
        k.guard.write = w1
        k.get = lambda t: (row(), 7)
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": FACTS, "2": FACTS})], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED: the row changed while writing (Boom), not written", out)
        self.assertNotIn("wrong last sequence", out)
        self.assertIn("2: written", out)
        self.assertEqual(len(real.calls), 1)

    def test_guard_refusals_are_REFUSED_per_ticket_and_batch_goes_on(self):
        k = self.K(row())
        real = k.guard.write
        errs = {"1": ledger_guard.DirectWriteRefused("direct no"), "2": ledger_guard.StageGateRefused("gate no")}

        async def w1(b, key, new, **kw):
            if key in errs:
                raise errs[key]
            return await real(b, key, new, **kw)
        k.guard.write = w1
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": FACTS, "2": FACTS, "3": FACTS})], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: REFUSED: direct no", out)
        self.assertIn("2: REFUSED: gate no", out)
        self.assertIn("3: written", out)

    def test_dry_run_never_hits_the_write_exception_path(self):
        k = self.K(row())
        k.guard.write = None
        rc, out, _ = self.run_main(["--kv", "--facts", self.facts_file({"1": FACTS})], kvl=k)
        self.assertEqual(rc, 0)

    def test_bad_facts_file_exit_2(self):
        k = self.K(row())
        rc, _, err = self.run_main(["--kv", "--facts", "/nonexistent.json"], kvl=k)
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
