"""Row 2134: the sweep stage 5 rung done_check_passes has a gather ('donecheck', stored comments injected, no gh call) and a verify branch.
A newest line 'APPROVE-DONECHECK <id> ...' gives pass, 'NOT-COMPLETE-DONECHECK <id> ...' gives fail; no matching line, another ticket's id or a sha-first line is NOT CHECKED."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import sweep_runner  # noqa: E402

NOW = 5000000
SHA = "0123abcd"


def v2(old):
    """Row 2157: the old test shape {ticket: [bodies]} in the versioned file format, every comment by the approved author."""
    return {"version": 2, "comments": {t: [{"author": "insyncalan", "created_at": "2026-12-07T10:%02d:00Z" % (i % 60), "body": b} for i, b in enumerate(bs)] for t, bs in old.items()}}


def run_rung(ticket, comments):
    """The real sweep_runner.run over the real sweep.json, stage 5 hour 0, with the real default gather and verify."""
    facts = []
    gather = sweep_tick.default_gather({}, facts, comments=v2(comments))
    tickets = {ticket: {"stage": 5, "events": [{"event": "MERGED", "ts": NOW}], "entered": NOW, "closed_by_hand": False}}
    return sweep_runner.run(tickets, NOW, gather, sweep_tick.default_verify), facts


def result_of(rep, ticket):
    items = [i for i in rep["items"] if i["ticket"] == ticket and i["rung"] is not None]
    return items[0]["result"] if items else None


class Defect2134(unittest.TestCase):
    def test_stage_5_hour_0_rung_gathers_donecheck(self):
        rung = [r for r in sweep_runner.load()["rungs"] if r["stage"] == 5 and r["hour"] == 0]
        self.assertEqual(len(rung), 1)
        self.assertEqual((rung[0]["gather"], rung[0]["verify"]), ("donecheck", "done_check_passes"))

    def test_stage_5_gather_reads_stored_comments(self):
        calls = []
        g = sweep_tick.default_gather({}, [], comments=v2({"2134": ["x", "APPROVE-DONECHECK 2134 %s by Romanoff" % SHA]}), run=lambda *a, **k: calls.append(a))
        data = g("donecheck", "2134")
        self.assertIsNotNone(data)
        self.assertEqual(calls, [])                                  # no gh or git call
        self.assertIsNone(g("donecheck", "9999"))                    # a ticket with no stored copy is not read

    def test_approve_donecheck_gives_pass(self):
        rep, _ = run_rung("2134", {"2134": ["noise", "APPROVE-DONECHECK 2134 %s by Romanoff" % SHA]})
        self.assertEqual(result_of(rep, "2134"), "pass")
        self.assertEqual(rep["not_checked"], [])

    def test_not_complete_donecheck_gives_fail(self):
        rep, _ = run_rung("2134", {"2134": ["NOT-COMPLETE-DONECHECK 2134 %s by Romanoff" % SHA]})
        self.assertEqual(result_of(rep, "2134"), "fail")

    def test_newest_line_wins(self):
        a, n = "APPROVE-DONECHECK 2134 %s by Romanoff" % SHA, "NOT-COMPLETE-DONECHECK 2134 %s by Romanoff" % SHA
        self.assertEqual(result_of(run_rung("2134", {"2134": [a, n]})[0], "2134"), "fail")
        self.assertEqual(result_of(run_rung("2134", {"2134": [n, a]})[0], "2134"), "pass")

    def test_no_donecheck_line_is_not_checked(self):
        for comments in ({"2134": ["looks fine", "VERIFIED 2134"]}, {"2134": []}, {"2134": ["APPROVE-DONECHECK 2135 %s by Romanoff" % SHA]},
                         {"2134": ["%s APPROVE-DONECHECK 2134 by Romanoff" % SHA]}, {}):
            rep, _ = run_rung("2134", comments)
            self.assertEqual(result_of(rep, "2134"), "not checked", comments)
            self.assertEqual(len(rep["not_checked"]), 1, comments)

    def test_1458_and_2118_read_pass(self):
        # synthetic fixture in the real comment form; no network, no live copy
        stored = {
            "1458": ["noise", "APPROVE-DONECHECK 1458 7e8a6ec0 by Romanoff (head 7e8a6ec0, 5 of 5 done)"],
            "2118": ["APPROVE-DONECHECK 2118 5d1c9f20 by Romanoff (the done list is met)"],
        }
        for t in ("1458", "2118"):
            rep, _ = run_rung(t, stored)
            self.assertEqual(result_of(rep, t), "pass", t)
            self.assertEqual(rep["not_checked"], [], t)

    def test_id_must_be_the_first_token_after_the_verb(self):
        for line in ("APPROVE-DONECHECK 1458.5", "APPROVE-DONECHECK 1458-x", "APPROVE-DONECHECK 2118 not 1458", "APPROVE-DONECHECK v1.1458",
                     "NOT-COMPLETE-DONECHECK 2118 not 1458", "APPROVE-DONECHECK 14580 by Romanoff"):
            rep, _ = run_rung("1458", {"1458": [line]})
            self.assertEqual(result_of(rep, "1458"), "not checked", line)
        for line, want in (("APPROVE-DONECHECK 1458 by Romanoff", "pass"), ("APPROVE-DONECHECK 1458 %s by Romanoff" % SHA, "pass"), ("  APPROVE-DONECHECK   1458 by Romanoff", "pass"),
                           ("NOT-COMPLETE-DONECHECK 1458 %s by Romanoff" % SHA, "fail")):
            self.assertEqual(result_of(run_rung("1458", {"1458": [line]})[0], "1458"), want, line)
        # a '#1458' id: the old pattern did not match it either, and the new one does not (the bare id is the form)
        self.assertEqual(result_of(run_rung("1458", {"1458": ["APPROVE-DONECHECK #1458 %s" % SHA]})[0], "1458"), "not checked")

    def test_a_verdict_line_without_by_name_is_not_checked(self):
        # row 2157: the two old pass lines without `by <name>` (bare id; indented bare id) no longer pass
        for line in ("APPROVE-DONECHECK 1458", "  APPROVE-DONECHECK   1458", "NOT-COMPLETE-DONECHECK 1458 %s" % SHA):
            self.assertEqual(result_of(run_rung("1458", {"1458": [line]})[0], "1458"), "not checked", line)

    def test_install_doc_matches_the_missing_default_path(self):
        doc = (ROOT / "docs" / "sweep-tick-install.md").read_text()
        line = [x for x in doc.splitlines() if "default `STATE/issue-comments.json`" in x][0]
        self.assertNotIn("a missing or bad file is one", line)      # the code gives rc 0 for a missing default path: the doc must say so
        self.assertIn("default path missing", line)

    def test_missing_comments_file_has_its_own_not_checked_line(self):
        import tempfile
        with tempfile.TemporaryDirectory() as sd:
            open(os.path.join(sd, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
            for args, rc in (([], 0), (["--comments", sd + "/nope.json"], 2)):
                lines = []
                got = sweep_tick.main(["--state-dir", sd] + args, opener=lambda by: _Kv(), out=lines.append, now=NOW, env={}, events={})
                path = args[1] if args else sd + "/issue-comments.json"
                self.assertIn("NOT CHECKED: --comments %s: missing" % path, lines)
                self.assertEqual(got, rc)      # named file missing = 2; the default path missing = the line only (dry, no crash)


class _Kv:
    def rows(self):
        return {}

    def failed_lines(self):
        return []

    def get(self, t):
        return None

    def close(self):
        pass


if __name__ == "__main__":
    unittest.main()
