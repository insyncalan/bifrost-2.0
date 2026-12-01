"""Backfill WP (C14/C15): tools/backfill_gates.py plans the missing gate events of the stage-5 tickets from GitHub facts (a JSON fixture here, no network):
the merged PR whose ticket field names the row (PR number, head at merge, merge commit sha), the READ APPROVE on that head, the CI result (Tests) on that head.
The one ledger is the live KV: the tool is --kv only and dry only (the events are listed, nothing is written); a fact GitHub does not give stays "not checked": no event, never a pass by default.
These tests run the plan on rows as the KV holds them (kv_plan / --kv main with a stub), no store of any kind is opened."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import backfill_gates as b  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

HEAD, HEAD2, MERGE = "a" * 40, "b" * 40, "c" * 40
TS = 1_800_000_000
ROWS = {"1500": {"stage": 7}}                                            # KV stage 7 = engine stage 5


def pr(n=101, ticket="1500", head=HEAD, comments=None, checks=None, **kw):
    row = ticket or "1500"
    p = {"number": n, "ticket": ticket, "title": "Row %s: x" % row, "head": {"sha": head, "ref": "row-%s" % row}, "user": {"login": "author"}, "merged": True,
         "merged_by": {"login": "mergify[bot]"}, "merge_commit_sha": MERGE, "merged_at": "2026-11-20T10:00:00Z", "comments": comments if comments is not None else [], "check_runs": checks if checks is not None else []}
    p.update(kw)
    return p


def cm(i, body, who="reader", at="2026-11-20T09:00:00Z"):
    return {"id": i, "user": {"login": who}, "body": body, "created_at": at}


def run_(i, head=HEAD, name="Tests", concl="success", at="2026-11-20T09:30:00Z", status="completed"):
    return {"id": i, "name": name, "head_sha": head, "status": status, "conclusion": concl, "completed_at": at, "html_url": "https://x/%d" % i}


class Stub:
    def __init__(self, rows):
        self._rows = rows
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.rows = {"1500": {"stage": 7}}

    def plan(self, prs, rows=None, ignore=()):
        return b.kv_plan(self.rows if rows is None else rows, prs, ignore)

    def envs(self, prs, t="1500"):
        """The planned envelopes of ticket t, in order."""
        return dict(self.plan(prs)[0]).get(t, [])

    def kinds(self, prs, t="1500"):
        return [e["event"]["type"] for e in self.envs(prs, t)]

    def ev(self, prs, kind, t="1500"):
        return [e["event"] for e in self.envs(prs, t) if e["event"]["type"] == kind][0]

    def go(self, prs, extra=(), rows=None):
        """b.main --kv on the stub rows -> (exit code, the report)."""
        f = os.path.join(self.d, "gh.json")
        with open(f, "w") as fh:
            json.dump({"prs": prs}, fh)
        out, err = io.StringIO(), io.StringIO()
        stub = Stub(self.rows if rows is None else rows)
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = b.main(["--kv", "--github-json", f, *extra])
        return code, json.loads(out.getvalue())


FULL = lambda: pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Zed)")], checks=[run_(9)])      # noqa: E731


class Plan(Base):
    def test_full_facts_write_merged_read_and_ci(self):
        code, rep = self.go([FULL()])
        self.assertEqual(code, 0, rep)
        self.assertEqual(self.kinds([FULL()]), ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"])
        m = self.ev([FULL()], "MERGED")
        self.assertEqual((m["pr"], m["head"], m["evidence"], m["result"]), (101, HEAD, MERGE, "pass"))
        r = self.ev([FULL()], "QA_CHECK_RESULT")
        self.assertEqual((r["check"], r["head"], r["result"], r["run_id"], r["pr"]), ("read", HEAD, "pass", 7, 101))
        c = self.ev([FULL()], "CI_RESULT")
        self.assertEqual((c["check"], c["head"], c["result"], c["run_id"]), ("Tests", HEAD, "pass", 9))

    def test_the_stage_stays_5(self):
        before = json.dumps(self.rows, sort_keys=True)
        self.go([FULL()])
        self.plan([FULL()])
        self.assertEqual(json.dumps(self.rows, sort_keys=True), before)
        self.assertEqual(b.kv_ledger.engine_stages_split(self.rows)[0]["1500"], 5)

    def test_dry_run_is_the_default_and_writes_nothing(self):
        code, rep = self.go([FULL()])
        self.assertEqual(code, 0)
        self.assertFalse(rep["applied"])
        self.assertEqual(len(rep["would_record"]), 3)
        self.assertEqual(self.rows, {"1500": {"stage": 7}})

    def test_running_twice_adds_nothing(self):                               # same ids and same content on a second plan: a duplicate in any ledger
        one = [(e["source"], e["source_id"], e["event"], e["ts"]) for e in self.envs([FULL()])]
        two = [(e["source"], e["source_id"], e["event"], e["ts"]) for e in self.envs([FULL()])]
        self.assertEqual((len(one), one), (3, two))
        self.assertEqual(len({x[1] for x in one}), 3)

    def test_times_are_the_github_times(self):
        t = self.envs([FULL()])[0]["ts"]
        self.assertEqual(t, int(datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc).timestamp()))
        self.assertIn("ts %d " % t, b.would_record_lines([("1500", self.envs([FULL()]))])[0])


class NotChecked(Base):
    def test_no_read_comment_no_read_event(self):
        self.assertEqual(self.kinds([pr(checks=[run_(9)])]), ["MERGED", "CI_RESULT"])

    def test_approve_on_another_head_is_not_this_heads_approve(self):
        self.assertNotIn("QA_CHECK_RESULT", self.kinds([pr(comments=[cm(7, "READ 101 bbbbbbbb APPROVE (Zed)")])]))

    def test_the_authors_own_approve_is_never_a_pass(self):
        prs = [pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Quinn)", who="author")], owner="Quinn")]
        code, rep = self.go(prs)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds(prs))
        self.assertIn("read: not checked", json.dumps(rep["tickets"]["1500"]["not_checked"]))

    def test_changes_after_approve_is_a_fail(self):
        prs = [pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Zed)", at="2026-11-20T09:00:00Z"), cm(8, "READ 101 aaaaaaaa CHANGES", at="2026-11-20T09:10:00Z")])]
        self.assertEqual(self.ev(prs, "QA_CHECK_RESULT")["result"], "fail")

    def test_ci_on_another_head_or_name_or_running_is_not_ci_on_this_head(self):
        for runs in ([run_(9, head=HEAD2)], [run_(9, name="Lint")], [run_(9, status="in_progress", concl=None)]):
            with self.subTest(runs=runs):
                self.assertNotIn("CI_RESULT", self.kinds([pr(checks=runs)]))

    def test_a_red_ci_is_a_fail_not_a_pass(self):
        self.assertEqual(self.ev([pr(checks=[run_(9, concl="failure")])], "CI_RESULT")["result"], "fail")

    def test_a_cancelled_ci_is_not_checked(self):
        self.assertEqual(self.ev([pr(checks=[run_(9, concl="cancelled")])], "CI_RESULT")["result"], "not checked")

    def test_no_merged_pr_writes_nothing_and_lists_it(self):
        prs = [pr(ticket="9999", title="x", head={"sha": HEAD, "ref": "other"})]
        code, rep = self.go(prs)
        self.assertEqual(self.kinds(prs), [])
        self.assertIn("PR none found", rep["tickets"]["1500"]["not_checked"][0])

    def test_an_unmerged_pr_is_no_merged_pr(self):
        self.assertEqual(self.kinds([pr(merged=False, merge_commit_sha=None)]), [])

    def test_two_merged_prs_for_one_row_are_listed_not_guessed(self):          # same name as before (no test deleted); both PRs are listed and both get their events
        prs = [pr(n=101), pr(n=102)]
        code, rep = self.go(prs)
        self.assertEqual(len(self.envs(prs)), 2)
        self.assertEqual(self.kinds(prs), ["MERGED", "MERGED"])
        t = rep["tickets"]["1500"]
        self.assertEqual(t["prs"], [101, 102])
        self.assertIsNone(t["pr"])                                      # no single PR is guessed for the row
        self.assertTrue(all(x.startswith("PR 10") for x in t["not_checked"]))     # every gap is listed under its own PR

    def test_a_pr_with_no_ticket_field_is_found_by_its_branch_row(self):
        self.assertIn("MERGED", self.kinds([pr(ticket=None)]))

    def test_a_ticket_not_at_stage_5_is_left_alone(self):
        rows = {"1500": {"stage": 7}, "1600": {"stage": 6}}
        jobs, rep, _ = self.plan([pr(n=201, ticket="1600")], rows)
        self.assertEqual(dict(jobs).get("1600", []), [])
        self.assertEqual(rep["not_at_stage_5"], ["1600"])

    def test_a_malformed_pr_is_listed_and_the_rest_go_on(self):
        rows = {"1500": {"stage": 7}, "1700": {"stage": 7}}
        prs = [{"number": "x", "merged": True}, pr(n=301, ticket="1700")]
        jobs, rep, _ = self.plan(prs, rows)
        self.assertIn("MERGED", [e["event"]["type"] for e in dict(jobs)["1700"]])
        self.assertTrue(rep["bad_prs"])


class Name(Base):
    """All READs post under one login, so the reader is the name in the READ line text."""

    def read(self, body, **kw):
        prs = [pr(comments=[cm(7, body)], **kw)]
        code, rep = self.go(prs)
        return rep["tickets"]["1500"]["not_checked"], self.kinds(prs), prs

    def read_ref(self, body):
        p = pr(comments=[cm(7, body)])
        p["head"]["ref"] = "quinn-c14-x"
        code, rep = self.go([p])
        return rep["tickets"]["1500"]["not_checked"], self.kinds([p])

    def test_a_name_different_from_the_owner_is_a_pass(self):
        nc, k, prs = self.read("READ 101 aaaaaaaa APPROVE (Zed, 3 checks)", owner="Quinn")
        self.assertIn("QA_CHECK_RESULT", k)
        self.assertEqual(self.ev(prs, "QA_CHECK_RESULT")["result"], "pass")

    def test_no_name_is_not_checked_never_a_pass(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE", owner="Quinn")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("no name", json.dumps(nc))

    def test_the_login_is_not_the_name(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE", owner="Quinn")           # the comment login is not used
        self.assertNotIn("QA_CHECK_RESULT", k)

    def test_the_owner_name_is_not_a_non_author_read_with_the_reason(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE (Quinn)", owner="Quinn")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("equals the owner", json.dumps(nc))

    def test_the_owner_comes_from_the_branch_when_no_owner_field(self):
        nc, k = self.read_ref("READ 101 aaaaaaaa APPROVE (quinn)")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("equals the owner", json.dumps(nc))

    def test_signed_form_works(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE\nall good\nSigned Zed", owner="Quinn")
        self.assertIn("QA_CHECK_RESULT", k)

    def test_signed_owner_is_not_a_pass(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE\nSigned: QUINN", owner="Quinn")
        self.assertNotIn("QA_CHECK_RESULT", k)

    def test_name_match_is_case_insensitive_and_whole_word(self):
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE (QUINN)", owner="quinn")
        self.assertNotIn("QA_CHECK_RESULT", k)
        nc, k, _ = self.read("READ 101 aaaaaaaa APPROVE (Quinnson)", owner="Quinn")      # not the same word
        self.assertIn("QA_CHECK_RESULT", k)

    def test_changes_lines_are_unchanged_with_or_without_a_name(self):
        for body in ("READ 101 aaaaaaaa CHANGES", "READ 101 aaaaaaaa CHANGES (Quinn)", "READ 101 aaaaaaaa CHANGES (Zed)"):
            with self.subTest(body=body):
                nc, k, prs = self.read(body, owner="Quinn")
                self.assertEqual(self.ev(prs, "QA_CHECK_RESULT")["result"], "fail")

HA, HB = "a" * 40, "d" * 40


def two(**kw):
    """PR 101 (head HA, merged 10:00) and PR 102 (head HB, merged 11:00) for row 1500."""
    a = pr(n=101, head=HA, comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Zed)")], checks=[run_(9, head=HA)], merge_commit_sha="1" * 40, merged_at="2026-11-20T10:00:00Z")
    b2 = pr(n=102, head=HB, comments=[cm(8, "READ 102 dddddddd APPROVE (Zed)")], checks=[run_(10, head=HB)], merge_commit_sha="2" * 40, merged_at="2026-11-20T11:00:00Z")
    a.update(kw.get("a", {}))
    b2.update(kw.get("b", {}))
    return [a, b2]


class MultiPr(Base):
    """A row with several merged PRs gets one event set (MERGED, read, CI) per PR, source_ids carry the PR number."""

    def sids(self, prs):
        return [e["source_id"] for e in self.envs(prs)]

    def test_both_merged_events_with_distinct_source_ids_naming_each_pr(self):
        prs = two()
        code, rep = self.go(prs)
        self.assertEqual(code, 0, rep)
        m = [x for x in self.sids(prs) if ":merged:" in x]
        self.assertEqual(len(set(m)), 2)
        self.assertTrue(any(x.startswith("pr:101:") for x in m) and any(x.startswith("pr:102:") for x in m))
        self.assertEqual(self.kinds(prs).count("MERGED"), 2)

    def test_each_pr_has_its_own_read_and_ci_from_its_own_head(self):
        rows = [e["event"] for e in self.envs(two()) if e["event"]["type"] in ("QA_CHECK_RESULT", "CI_RESULT")]
        got = sorted((r["pr"], r["event"] if "event" in r else r.get("check"), r["head"], r["run_id"]) for r in rows)
        self.assertEqual(got, [(101, "Tests", HA, 9), (101, "read", HA, 7), (102, "Tests", HB, 10), (102, "read", HB, 8)])

    def test_a_read_on_pr_a_does_not_count_for_pr_b(self):
        a, b2 = two()
        a["comments"] = [cm(7, "READ 101 aaaaaaaa APPROVE (Zed)")]
        b2["comments"] = [cm(8, "READ 101 aaaaaaaa APPROVE (Zed)")]            # PR 102 holds only a READ for PR 101's head
        code, rep = self.go([a, b2])
        reads = [e["event"] for e in self.envs([a, b2]) if e["event"]["type"] == "QA_CHECK_RESULT"]
        self.assertEqual([(r["pr"], r["head"]) for r in reads], [(101, HA)])
        self.assertTrue(any(x.startswith("PR 102: read: not checked") for x in rep["tickets"]["1500"]["not_checked"]), rep["tickets"]["1500"]["not_checked"])

    def test_events_are_in_merged_at_order_whatever_the_input_order(self):
        a, b2 = two()
        self.assertEqual([x for x in self.sids([b2, a]) if ":merged:" in x][0][:7], "pr:101:")
        self.assertEqual(self.kinds([b2, a]), ["MERGED", "QA_CHECK_RESULT", "CI_RESULT", "MERGED", "QA_CHECK_RESULT", "CI_RESULT"])

    def test_same_merged_at_is_ordered_by_number(self):
        a, b2 = two(b={"merged_at": "2026-11-20T10:00:00Z"})
        code, rep = self.go([b2, a])
        self.assertEqual(rep["tickets"]["1500"]["prs"], [101, 102])

    def test_a_second_run_is_all_duplicate(self):                           # the second plan carries the same ids and contents as the first
        first = [(e["source_id"], e["event"], e["ts"]) for e in self.envs(two())]
        second = [(e["source_id"], e["event"], e["ts"]) for e in self.envs(two())]
        self.assertEqual((len(first), first), (6, second))

    def test_one_pr_without_a_read_line_is_listed_with_its_number_the_other_still_writes_its_read(self):
        a, b2 = two()
        b2["comments"] = []
        code, rep = self.go([a, b2])
        nc = rep["tickets"]["1500"]["not_checked"]
        self.assertTrue(any(x.startswith("PR 102: read: not checked") for x in nc), nc)
        self.assertFalse(any(x.startswith("PR 101: read") for x in nc), nc)
        reads = [e["event"]["pr"] for e in self.envs([a, b2]) if e["event"]["type"] == "QA_CHECK_RESULT"]
        self.assertEqual(reads, [101])

    def test_every_not_checked_line_is_prefixed_with_its_pr(self):
        a, b2 = two(a={"comments": [], "check_runs": []})
        code, rep = self.go([a, b2])
        nc = rep["tickets"]["1500"]["not_checked"]
        self.assertTrue(nc and all(x.startswith(("PR 101: ", "PR 102: ")) for x in nc), nc)

    def test_report_keys_for_two_prs(self):
        code, rep = self.go(two())
        t = rep["tickets"]["1500"]
        self.assertEqual((t["pr"], t["prs"], t["events"]), (None, [101, 102], ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"] * 2))

    def test_a_single_pr_row_is_unchanged(self):
        code, rep = self.go([FULL()])
        t = rep["tickets"]["1500"]
        self.assertEqual((t["pr"], t["prs"], t["events"], t["not_checked"]), (101, [101], ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"], []))

    def test_a_no_pr_row_is_unchanged(self):
        code, rep = self.go([])
        t = rep["tickets"]["1500"]
        self.assertEqual((t["pr"], t["prs"], t["events"]), (None, [], []))
        self.assertIn("PR none found", t["not_checked"][0])

    def test_dry_run_counts_both_prs_and_writes_nothing(self):
        code, rep = self.go(two())
        self.assertEqual((code, len(rep["would_record"]), len(rep["tickets"]["1500"]["events"])), (0, 6, 6))
        self.assertEqual(self.rows, {"1500": {"stage": 7}})

    def test_the_stage_stays_5_and_events_stay_github_facts_outside_the_pipeline(self):
        before = json.dumps(self.rows, sort_keys=True)
        self.go(two())
        self.assertEqual(json.dumps(self.rows, sort_keys=True), before)
        envs = self.envs(two())
        self.assertEqual((len(envs), sum(1 for e in envs if e["source"] == "backfill" and e["event"]["github_fact"] is True)), (6, 6))

    def test_three_prs_for_one_row_are_all_written(self):
        three = two() + [pr(n=103, head="e" * 40, merge_commit_sha="3" * 40, merged_at="2026-11-20T12:00:00Z")]
        code, rep = self.go(three)
        self.assertEqual(rep["tickets"]["1500"]["prs"], [101, 102, 103])
        self.assertEqual(self.kinds(three).count("MERGED"), 3)


class NoCopy(Base):
    def test_the_tool_source_makes_no_ledger_copy(self):
        src = (Path(__file__).resolve().parents[2] / "tools" / "backfill_gates.py").read_text()
        for word in (".backup(", ":memory:", "_copy"):
            self.assertNotIn(word, src)

    def test_the_kv_dry_run_plan_equals_the_pure_plan(self):                 # was test_the_db_dry_run_plan_equals_the_kv_plan: the db side is gone
        prs = [FULL()]
        code, rep = self.go(prs)
        jobs, _ = b.plan_for(["1500"], prs)
        self.assertEqual(rep["would_record"], b.would_record_lines(jobs))
        self.assertEqual(len(rep["would_record"]), 3)


class Engine(Base):
    def test_a_clean_dry_run_exits_0_and_names_nothing_unchecked(self):         # was test_a_clean_dry_run_exits_0_and_names_only_the_expect_seq_gap: the expect_seq gap belonged to the sqlite apply path
        code, rep = self.go([FULL()])
        self.assertEqual((code, rep["not_checked"]), (0, []))
        self.assertNotIn("would_refused", rep)


class Door(Base):
    def test_the_events_are_flagged_as_github_facts_outside_the_pipeline(self):
        envs = self.envs([FULL()])
        self.assertEqual((len(envs), sum(1 for e in envs if e["source"] == "backfill" and e["event"]["github_fact"] is True)), (3, 3))

    def test_bad_input_exits_2_and_writes_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = b.main(["--kv", "--github-json", os.path.join(self.d, "none.json")])
        self.assertEqual(code, 2)
        self.assertEqual(self.rows, {"1500": {"stage": 7}})

    def test_skip_leaves_the_ticket_alone(self):
        code, rep = self.go([FULL()], extra=["--skip", "1500"])
        self.assertEqual(self.kinds([FULL()]), ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"])
        self.assertEqual((rep["would_record"], rep["tickets"]["1500"]["not_checked"]), ([], ["skipped by --skip"]))


class NoSqliteMode(unittest.TestCase):
    """New: the tool has no sqlite mode; --db is refused, --kv is required, the source names no sqlite."""

    def run_main(self, args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                rc = b.main(args)
            except SystemExit as e:
                rc = e.code
        return rc, err.getvalue()

    def test_db_without_kv_is_refused_with_the_usage_line(self):
        rc, err = self.run_main(["--db", "x.sqlite", "--github-json", "gh.json"])
        self.assertEqual(rc, 2)
        self.assertIn("--kv is required (this tool has no sqlite mode)", err)

    def test_the_tool_source_has_no_sqlite(self):
        src = (Path(__file__).resolve().parents[2] / "tools" / "backfill_gates.py").read_text()
        self.assertNotIn("sqlite3", src)
        self.assertNotIn("ledger.submit(", src)


if __name__ == "__main__":
    unittest.main()
