"""Backfill WP (C14/C15): tools/backfill_gates.py writes the missing gate events of the stage-5 tickets from GitHub facts (a JSON fixture here, no network):
the merged PR whose ticket field names the row (PR number, head at merge, merge commit sha), the READ APPROVE on that head, the CI result (Tests) on that head.
Every event goes through ledger.submit; idempotent by source_id; a fact GitHub does not give stays "not checked": no event, never a pass by default."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import backfill_gates as b  # noqa: E402
from bifrost import db, ledger  # noqa: E402

HEAD, HEAD2, MERGE = "a" * 40, "b" * 40, "c" * 40
TS = 1_800_000_000
UP = [("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h0"}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGED", {})]


def seed(con, ticket, upto=6):
    for i, (typ, extra) in enumerate(UP[:upto]):
        r = ledger.submit(con, {"ticket": ticket, "source": "seed-stage", "source_id": f"{ticket}:{typ}", "actor": "seed-stage", "role": "Dum-E", "ts": TS + i, "event": {"type": typ, "evidence": {"seed": "x"}, **extra}})
        assert r["status"] == "accepted", r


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


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.path = os.path.join(self.d, "l.sqlite")
        self.con = db.migrate(db.connect(self.path))
        seed(self.con, "1500")

    def kinds(self, t="1500"):
        return [r["kind"] for r in self.con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]

    def go(self, prs, apply=False, extra=()):
        f = os.path.join(self.d, "gh.json")
        with open(f, "w") as fh:
            json.dump({"prs": prs}, fh)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = b.main(["--db", self.path, "--github-json", f, *(["--apply"] if apply else []), *extra])
        return code, json.loads(out.getvalue())


FULL = lambda: pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Hawkeye)")], checks=[run_(9)])      # noqa: E731


class Plan(Base):
    def test_full_facts_write_merged_read_and_ci(self):
        code, rep = self.go([FULL()], apply=True)
        self.assertEqual(code, 0, rep)
        self.assertEqual(self.kinds()[6:], ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"])
        m = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='MERGED' AND seq=7").fetchone()[0])
        self.assertEqual((m["pr"], m["head"], m["evidence"], m["result"]), (101, HEAD, MERGE, "pass"))
        r = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'").fetchone()[0])
        self.assertEqual((r["check"], r["head"], r["result"], r["run_id"], r["pr"]), ("read", HEAD, "pass", 7, 101))
        c = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='CI_RESULT'").fetchone()[0])
        self.assertEqual((c["check"], c["head"], c["result"], c["run_id"]), ("Tests", HEAD, "pass", 9))

    def test_the_stage_stays_5(self):
        self.go([FULL()], apply=True)
        self.assertEqual(ledger.load_state(self.con, "1500")["state"], "5")

    def test_dry_run_is_the_default_and_writes_nothing(self):
        code, rep = self.go([FULL()])
        self.assertEqual(code, 0)
        self.assertFalse(rep["applied"])
        self.assertEqual(rep["would_write"], 3)
        self.assertEqual(len(self.kinds()), 6)

    def test_running_twice_adds_nothing(self):
        self.go([FULL()], apply=True)
        n = len(self.kinds())
        code, rep = self.go([FULL()], apply=True)
        self.assertEqual((code, len(self.kinds()), rep["written"]["accepted"], rep["written"]["duplicate"]), (0, n, 0, 3))

    def test_times_are_the_github_times(self):
        self.go([FULL()], apply=True)
        t = self.con.execute("SELECT ts, time_dubai FROM event_log WHERE kind='MERGED' AND seq=7").fetchone()
        self.assertEqual(t["time_dubai"], "20-11-2026 14:00")


class NotChecked(Base):
    def test_no_read_comment_no_read_event(self):
        self.go([pr(checks=[run_(9)])], apply=True)
        self.assertEqual(self.kinds()[6:], ["MERGED", "CI_RESULT"])

    def test_approve_on_another_head_is_not_this_heads_approve(self):
        self.go([pr(comments=[cm(7, "READ 101 bbbbbbbb APPROVE (Hawkeye)")])], apply=True)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())

    def test_the_authors_own_approve_is_never_a_pass(self):
        code, rep = self.go([pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Parker)", who="author")], owner="Parker")], apply=True)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())
        self.assertIn("read: not checked", json.dumps(rep["tickets"]["1500"]["not_checked"]))

    def test_changes_after_approve_is_a_fail(self):
        self.go([pr(comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Hawkeye)", at="2026-11-20T09:00:00Z"), cm(8, "READ 101 aaaaaaaa CHANGES", at="2026-11-20T09:10:00Z")])], apply=True)
        r = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'").fetchone()[0])
        self.assertEqual(r["result"], "fail")

    def test_ci_on_another_head_or_name_or_running_is_not_ci_on_this_head(self):
        for runs in ([run_(9, head=HEAD2)], [run_(9, name="Lint")], [run_(9, status="in_progress", concl=None)]):
            with self.subTest(runs=runs):
                self.go([pr(checks=runs)], apply=True)
                self.assertNotIn("CI_RESULT", self.kinds())

    def test_a_red_ci_is_a_fail_not_a_pass(self):
        self.go([pr(checks=[run_(9, concl="failure")])], apply=True)
        c = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='CI_RESULT'").fetchone()[0])
        self.assertEqual(c["result"], "fail")

    def test_a_cancelled_ci_is_not_checked(self):
        self.go([pr(checks=[run_(9, concl="cancelled")])], apply=True)
        c = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='CI_RESULT'").fetchone()[0])
        self.assertEqual(c["result"], "not checked")

    def test_no_merged_pr_writes_nothing_and_lists_it(self):
        code, rep = self.go([pr(ticket="9999", title="x", head={"sha": HEAD, "ref": "other"})], apply=True)
        self.assertEqual(len(self.kinds()), 6)
        self.assertIn("PR none found", rep["tickets"]["1500"]["not_checked"][0])

    def test_an_unmerged_pr_is_no_merged_pr(self):
        code, rep = self.go([pr(merged=False, merge_commit_sha=None)], apply=True)
        self.assertEqual(len(self.kinds()), 6)

    def test_two_merged_prs_for_one_row_are_listed_not_guessed(self):          # same name as before (no test deleted); new body: both PRs are listed and both get their events, Wanda 30-11 20:56
        code, rep = self.go([pr(n=101), pr(n=102)], apply=True)
        self.assertEqual(len(self.kinds()), 8)
        self.assertEqual(self.kinds()[6:], ["MERGED", "MERGED"])
        t = rep["tickets"]["1500"]
        self.assertEqual(t["prs"], [101, 102])
        self.assertIsNone(t["pr"])                                      # no single PR is guessed for the row
        self.assertTrue(all(x.startswith("PR 10") for x in t["not_checked"]))     # every gap is listed under its own PR

    def test_a_pr_with_no_ticket_field_is_found_by_its_branch_row(self):
        p = pr(ticket=None)
        self.go([p], apply=True)
        self.assertIn("MERGED", self.kinds()[6:])

    def test_a_ticket_not_at_stage_5_is_left_alone(self):
        seed(self.con, "1600", upto=5)
        self.go([pr(n=201, ticket="1600")], apply=True)
        self.assertEqual(self.kinds("1600"), [u[0] for u in UP[:5]])

    def test_a_malformed_pr_is_listed_and_the_rest_go_on(self):
        seed(self.con, "1700")
        code, rep = self.go([{"number": "x", "merged": True}, pr(n=301, ticket="1700")], apply=True)
        self.assertIn("MERGED", self.kinds("1700")[6:])
        self.assertTrue(rep["bad_prs"])


class Name(Base):
    """Jarvis 16:04 (row 1824): all READs post under one login, so the reader is the name in the READ line text."""

    def read(self, body, **kw):
        code, rep = self.go([pr(comments=[cm(7, body)], **kw)], apply=True)
        return rep["tickets"]["1500"]["not_checked"], self.kinds()

    def read_ref(self, body):
        p = pr(comments=[cm(7, body)])
        p["head"]["ref"] = "parker-c14-x"
        code, rep = self.go([p], apply=True)
        return rep["tickets"]["1500"]["not_checked"], self.kinds()

    def test_a_name_different_from_the_owner_is_a_pass(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE (Hawkeye, 3 checks)", owner="Parker")
        self.assertIn("QA_CHECK_RESULT", k)
        r = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'").fetchone()[0])
        self.assertEqual(r["result"], "pass")

    def test_no_name_is_not_checked_never_a_pass(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE", owner="Parker")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("no name", json.dumps(nc))

    def test_the_login_is_not_the_name(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE", owner="Parker")           # comment login is "reader": not used
        self.assertNotIn("QA_CHECK_RESULT", k)

    def test_the_owner_name_is_not_a_non_author_read_with_the_reason(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE (Parker)", owner="Parker")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("equals the owner", json.dumps(nc))

    def test_the_owner_comes_from_the_branch_when_no_owner_field(self):
        nc, k = self.read_ref("READ 101 aaaaaaaa APPROVE (parker)")
        self.assertNotIn("QA_CHECK_RESULT", k)
        self.assertIn("equals the owner", json.dumps(nc))

    def test_signed_form_works(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE\nall good\nSigned Hawkeye", owner="Parker")
        self.assertIn("QA_CHECK_RESULT", k)

    def test_signed_owner_is_not_a_pass(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE\nSigned: PARKER", owner="Parker")
        self.assertNotIn("QA_CHECK_RESULT", k)

    def test_name_match_is_case_insensitive_and_whole_word(self):
        nc, k = self.read("READ 101 aaaaaaaa APPROVE (PARKER)", owner="parker")
        self.assertNotIn("QA_CHECK_RESULT", k)
        nc, k = self.read("READ 101 aaaaaaaa APPROVE (Parkerson)", owner="Parker")      # not the same word
        self.assertIn("QA_CHECK_RESULT", k)

    def test_changes_lines_are_unchanged_with_or_without_a_name(self):
        for body in ("READ 101 aaaaaaaa CHANGES", "READ 101 aaaaaaaa CHANGES (Parker)", "READ 101 aaaaaaaa CHANGES (Hawkeye)"):
            with self.subTest(body=body):
                self.setUp()
                self.read(body, owner="Parker")
                r = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'").fetchone()[0])
                self.assertEqual(r["result"], "fail")

HA, HB = "a" * 40, "d" * 40


def two(**kw):
    """PR 101 (head HA, merged 10:00) and PR 102 (head HB, merged 11:00) for row 1500."""
    a = pr(n=101, head=HA, comments=[cm(7, "READ 101 aaaaaaaa APPROVE (Hawkeye)")], checks=[run_(9, head=HA)], merge_commit_sha="1" * 40, merged_at="2026-11-20T10:00:00Z")
    b2 = pr(n=102, head=HB, comments=[cm(8, "READ 102 dddddddd APPROVE (Hawkeye)")], checks=[run_(10, head=HB)], merge_commit_sha="2" * 40, merged_at="2026-11-20T11:00:00Z")
    a.update(kw.get("a", {}))
    b2.update(kw.get("b", {}))
    return [a, b2]


class MultiPr(Base):
    """Wanda 30-11 20:56: a row with several merged PRs gets one event set (MERGED, read, CI) per PR, source_ids carry the PR number."""

    def sids(self):
        return [r[0] for r in self.con.execute("SELECT source_id FROM event_log WHERE source='backfill' ORDER BY seq")]

    def test_both_merged_events_with_distinct_source_ids_naming_each_pr(self):
        code, rep = self.go(two(), apply=True)
        self.assertEqual(code, 0, rep)
        m = [x for x in self.sids() if ":merged:" in x]
        self.assertEqual(len(set(m)), 2)
        self.assertTrue(any(x.startswith("pr:101:") for x in m) and any(x.startswith("pr:102:") for x in m))
        self.assertEqual(self.kinds()[6:].count("MERGED"), 2)

    def test_each_pr_has_its_own_read_and_ci_from_its_own_head(self):
        self.go(two(), apply=True)
        rows = [json.loads(r[0]) for r in self.con.execute("SELECT body FROM event_log WHERE kind IN ('QA_CHECK_RESULT','CI_RESULT') ORDER BY seq")]
        got = sorted((r["pr"], r["event"] if "event" in r else r.get("check"), r["head"], r["run_id"]) for r in rows)
        self.assertEqual(got, [(101, "Tests", HA, 9), (101, "read", HA, 7), (102, "Tests", HB, 10), (102, "read", HB, 8)])

    def test_a_read_on_pr_a_does_not_count_for_pr_b(self):
        a, b2 = two()
        a["comments"] = [cm(7, "READ 101 aaaaaaaa APPROVE (Hawkeye)")]
        b2["comments"] = [cm(8, "READ 101 aaaaaaaa APPROVE (Hawkeye)")]            # PR 102 holds only a READ for PR 101's head
        code, rep = self.go([a, b2], apply=True)
        reads = [json.loads(r[0]) for r in self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'")]
        self.assertEqual([(r["pr"], r["head"]) for r in reads], [(101, HA)])
        self.assertTrue(any(x.startswith("PR 102: read: not checked") for x in rep["tickets"]["1500"]["not_checked"]), rep["tickets"]["1500"]["not_checked"])

    def test_events_are_in_merged_at_order_whatever_the_input_order(self):
        a, b2 = two()
        self.go([b2, a], apply=True)
        self.assertEqual([x for x in self.sids() if ":merged:" in x][0][:7], "pr:101:")
        self.assertEqual(self.kinds()[6:], ["MERGED", "QA_CHECK_RESULT", "CI_RESULT", "MERGED", "QA_CHECK_RESULT", "CI_RESULT"])

    def test_same_merged_at_is_ordered_by_number(self):
        a, b2 = two(b={"merged_at": "2026-11-20T10:00:00Z"})
        code, rep = self.go([b2, a])
        self.assertEqual(rep["tickets"]["1500"]["prs"], [101, 102])

    def test_a_second_run_is_all_duplicate(self):
        self.go(two(), apply=True)
        n = len(self.kinds())
        code, rep = self.go(two(), apply=True)
        self.assertEqual((code, len(self.kinds()), rep["written"]["accepted"], rep["written"]["duplicate"]), (0, n, 0, 6))

    def test_one_pr_without_a_read_line_is_listed_with_its_number_the_other_still_writes_its_read(self):
        a, b2 = two()
        b2["comments"] = []
        code, rep = self.go([a, b2], apply=True)
        nc = rep["tickets"]["1500"]["not_checked"]
        self.assertTrue(any(x.startswith("PR 102: read: not checked") for x in nc), nc)
        self.assertFalse(any(x.startswith("PR 101: read") for x in nc), nc)
        reads = [json.loads(r[0])["pr"] for r in self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'")]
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
        self.assertEqual((code, rep["would_write"], len(rep["would_record"])), (0, 6, 6))
        self.assertEqual(len(self.kinds()), 6)

    def test_the_stage_stays_5_and_events_stay_github_facts_outside_the_pipeline(self):
        self.go(two(), apply=True)
        self.assertEqual(ledger.load_state(self.con, "1500")["state"], "5")
        n = self.con.execute("SELECT COUNT(*) FROM event_log WHERE source='backfill' AND outside_pipeline=1").fetchone()[0]
        self.assertEqual(n, 6)

    def test_three_prs_for_one_row_are_all_written(self):
        three = two() + [pr(n=103, head="e" * 40, merge_commit_sha="3" * 40, merged_at="2026-11-20T12:00:00Z")]
        code, rep = self.go(three, apply=True)
        self.assertEqual(rep["tickets"]["1500"]["prs"], [101, 102, 103])
        self.assertEqual(self.kinds()[6:].count("MERGED"), 3)


class NoCopy(Base):
    def sha(self):
        with open(self.path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    def test_the_tool_source_makes_no_ledger_copy(self):
        src = (Path(__file__).resolve().parents[2] / "tools" / "backfill_gates.py").read_text()
        for word in (".backup(", ":memory:", "_copy"):
            self.assertNotIn(word, src)

    def test_a_dry_run_leaves_the_ledger_file_unchanged(self):
        self.con.close()
        before = self.sha()
        code, rep = self.go([FULL()])
        self.assertEqual((code, rep["would_write"], self.sha()), (0, 3, before))

    def test_the_db_dry_run_plan_equals_the_kv_plan(self):
        prs = [FULL()]
        code, rep = self.go(prs)
        jobs, _ = b.plan_for(["1500"], prs)
        self.assertEqual(rep["would_record"], b.would_record_lines(jobs))
        self.assertEqual(len(rep["would_record"]), 3)

    def test_a_dry_run_says_refusals_are_only_known_on_apply(self):
        self.go([FULL()], apply=True)
        code, rep = self.go([pr(comments=[cm(7, "READ 101 aaaaaaaa CHANGES (Reader)")], checks=[run_(9)])])
        self.assertEqual((code, rep["not_checked"]), (1, [b.NOREFUSAL]))
        self.assertEqual([x["source_id"] for x in rep["would_refused"]], ["pr:101:read:aaaaaaaa:7"])
        self.assertNotIn("dry_run", rep)

    def count(self):
        return self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]

    def collide(self):
        """The read event of FULL() is already in the ledger under its id with other content (CHANGES instead of APPROVE)."""
        jobs, _ = b.plan_for(["1500"], [pr(comments=[cm(7, "READ 101 aaaaaaaa CHANGES (Reader)")], checks=[run_(9)])])
        e = [x for x in jobs[0][1] if x["event"]["type"] == "QA_CHECK_RESULT"][0]
        self.assertEqual(ledger.submit(self.con, e, now=e["ts"])["status"], "accepted")

    def test_apply_with_one_refused_envelope_writes_nothing(self):
        self.collide()
        n, rej = self.count(), self.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
        code, rep = self.go([FULL()], apply=True)
        self.assertEqual((code, rep["applied"]), (1, False))
        self.assertEqual([(x["ticket"], x["source_id"]) for x in rep["refused"]], [("1500", "pr:101:read:aaaaaaaa:7")])
        self.assertIn("other content", rep["refused"][0]["reason"])
        self.assertEqual((self.count(), self.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]), (n, rej))
        self.assertEqual(self.kinds()[6:], ["QA_CHECK_RESULT"])

    def test_apply_with_a_problem_envelope_writes_nothing(self):
        real = ledger._problem
        n = self.count()
        with mock.patch.object(ledger, "_problem", lambda e: "forced problem" if isinstance(e, dict) and e["event"]["type"] == "CI_RESULT" else real(e)):
            code, rep = self.go([FULL()], apply=True)
        self.assertEqual((code, rep["applied"], self.count()), (1, False, n))
        self.assertEqual([(x["source_id"], x["reason"]) for x in rep["refused"]], [("pr:101:ci:9", "forced problem")])

    def test_the_probe_a_new_pr_and_a_changed_pr_writes_nothing(self):
        def p102(verdict):
            return pr(102, head=HEAD2, merged_at="2026-11-20T11:00:00Z", comments=[cm(8, "READ 102 bbbbbbbb %s (Reader)" % verdict)], checks=[run_(10, head=HEAD2)])
        self.assertEqual(self.go([p102("APPROVE")], apply=True)[0], 0)
        self.assertEqual(self.count(), 9)
        code, rep = self.go([FULL(), p102("CHANGES")], apply=True)
        self.assertEqual((code, rep["applied"], self.count()), (1, False, 9))
        self.assertEqual([(x["ticket"], x["source_id"]) for x in rep["refused"]], [("1500", "pr:102:read:bbbbbbbb:8")])

    def test_a_duplicate_with_the_same_content_is_not_a_refusal_and_apply_still_works(self):
        self.assertEqual(self.go([FULL()], apply=True)[0], 0)
        n = self.count()
        code, rep = self.go([FULL()], apply=True)
        self.assertEqual((code, rep["applied"], rep["written"]["duplicate"], rep["written"]["accepted"], self.count()), (0, True, 3, 0, n))


class Engine(Base):
    """Row 1873: the pre-check asks the engine (decide_batch) per ticket, over the ticket's stored events then the planned ones, read-only."""
    def setUp(self):
        super().setUp()
        seed(self.con, "1501")
        seed(self.con, "1502")

    def count(self):
        return self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]

    def bad(self, t, sid):
        """An envelope the engine really refuses at stage 5: QA_PASSED has no row there and is no GitHub fact."""
        return {"ticket": t, "source": "backfill", "source_id": sid, "actor": "dume", "role": "Dum-E", "ts": TS + 500, "event": {"type": "QA_PASSED", "evidence": {"x": "y"}, "pr": 101}}

    def planned(self, bad_tickets):
        """The real plan for three tickets, with one engine-refused envelope added to each ticket of `bad_tickets`."""
        prs = [pr(101 + i, ticket=t, head=chr(ord("a") + i) * 40) for i, t in enumerate(("1500", "1501", "1502"))]
        jobs, rep = b.plan_for(["1500", "1501", "1502"], prs)
        return [(t, envs + ([self.bad(t, "bad:" + t)] if t in bad_tickets else [])) for t, envs in jobs], rep

    def go_planned(self, bad_tickets, apply=False):
        jobs, rep = self.planned(bad_tickets)
        f = os.path.join(self.d, "gh.json")
        with open(f, "w") as fh:
            json.dump({"prs": []}, fh)
        out = io.StringIO()
        with mock.patch.object(b, "plan", lambda con, prs, skip=(): (jobs, rep)), contextlib.redirect_stdout(out):
            code = b.main(["--db", self.path, "--github-json", f, *(["--apply"] if apply else [])])
        return code, json.loads(out.getvalue())

    def test_an_engine_refusal_under_apply_writes_nothing(self):
        self.con.close()
        self.con = db.connect(self.path)
        n = self.count()
        code, rep = self.go_planned(["1501"], apply=True)
        self.assertEqual((code, rep["applied"], self.count()), (1, False, n))
        self.assertEqual([(x["ticket"], x["source_id"]) for x in rep["refused"]], [("1501", "bad:1501")])
        self.assertIn("no row for state", rep["refused"][0]["reason"])

    def test_a_dry_run_with_would_refused_exits_1(self):
        n = self.count()
        code, rep = self.go_planned(["1501"])
        self.assertEqual((code, rep["applied"], self.count()), (1, False, n))
        self.assertEqual([(x["ticket"], x["source_id"]) for x in rep["would_refused"]], [("1501", "bad:1501")])
        self.assertIn("no row for state", rep["would_refused"][0]["reason"])

    def test_a_clean_dry_run_exits_0_and_names_only_the_expect_seq_gap(self):
        code, rep = self.go([FULL()])
        self.assertEqual((code, rep["would_refused"]), (0, []))
        self.assertEqual(rep["not_checked"], ["NOT CHECKED: an expect_seq conflict is only known at write time (--apply)"])
        self.assertEqual(rep["not_checked"], [b.NOREFUSAL])

    def test_refusals_are_per_ticket_and_all_listed(self):
        code, rep = self.go_planned(["1500", "1502"])
        self.assertEqual(code, 1)
        self.assertEqual([(x["ticket"], x["source_id"]) for x in rep["would_refused"]], [("1500", "bad:1500"), ("1502", "bad:1502")])

    def test_an_engine_that_cannot_run_is_not_checked_and_writes_nothing(self):
        self.con.close()
        self.con = db.connect(self.path)
        n = self.count()
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            code, rep = self.go([FULL()], apply=True)
        self.assertEqual((code, rep["applied"], self.count()), (2, False, n))
        self.assertTrue(rep["not_checked"][0].startswith("NOT CHECKED: the engine did not run"), rep)
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            code, rep = self.go([FULL()])
        self.assertEqual((code, self.count()), (2, n))


class Door(Base):
    def test_a_changed_fact_with_the_same_source_id_is_refused_not_overwritten(self):
        self.go([FULL()], apply=True)
        code, rep = self.go([pr(comments=[cm(7, "READ 101 aaaaaaaa CHANGES (Hawkeye)")], checks=[run_(9)])], apply=True)
        self.assertEqual(code, 1)
        self.assertEqual((rep["applied"], rep["dry_run"]["rejected"]), (False, 1))
        r = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind='QA_CHECK_RESULT'").fetchone()[0])
        self.assertEqual(r["result"], "pass")

    def test_the_events_are_flagged_as_github_facts_outside_the_pipeline(self):
        self.go([FULL()], apply=True)
        n = self.con.execute("SELECT COUNT(*) FROM event_log WHERE source='backfill' AND outside_pipeline=1").fetchone()[0]
        self.assertEqual(n, 3)

    def test_bad_input_exits_2_and_writes_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = b.main(["--db", self.path, "--github-json", os.path.join(self.d, "none.json")])
        self.assertEqual(code, 2)
        self.assertEqual(len(self.kinds()), 6)

    def test_skip_leaves_the_ticket_alone(self):
        code, rep = self.go([FULL()], apply=True, extra=["--skip", "1500"])
        self.assertEqual(len(self.kinds()), 6)

    def test_the_panel_shows_the_merged_pr_head_and_results(self):
        from bifrost import panel
        self.go([FULL()], apply=True)
        rows = panel.ticket_panel(self.path, "1500")
        got = [(r["event"], r["head"], r["result"]) for r in rows[6:]]
        self.assertEqual(got, [("MERGED", HEAD, "pass"), ("QA_CHECK_RESULT", HEAD, "pass"), ("CI_RESULT", HEAD, "pass")])


if __name__ == "__main__":
    unittest.main()
