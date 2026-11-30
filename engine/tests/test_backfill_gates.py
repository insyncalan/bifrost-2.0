"""Backfill WP (C14/C15): tools/backfill_gates.py writes the missing gate events of the stage-5 tickets from GitHub facts (a JSON fixture here, no network):
the merged PR whose ticket field names the row (PR number, head at merge, merge commit sha), the READ APPROVE on that head, the CI result (Tests) on that head.
Every event goes through ledger.submit; idempotent by source_id; a fact GitHub does not give stays "not checked": no event, never a pass by default."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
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

    def test_two_merged_prs_for_one_row_are_listed_not_guessed(self):
        code, rep = self.go([pr(n=101), pr(n=102)], apply=True)
        self.assertEqual(len(self.kinds()), 6)
        self.assertIn("more than one", rep["tickets"]["1500"]["not_checked"][0])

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
