"""Box 9.5 (docs/bifrost-2.0-build-plan-24-11.md:167): "Facts only: a failed check is recorded "not checked", never "no change"."
The three failed-check sites of Lang's tick read (Lang-tick-9.5-3c02ec9-26-11.md, F1) that had no test failing when broken (mutants G1, G2, G4 survived the whole suite):
scheduler.py:301 (a look whose log could not be stored: "the check could not be recorded"), cli.py:141 (setpr without --keeper: "Keeper data not given (--keeper FILE), NOT CHECKED")
and core.mjs:659 (a branch whose last push is not known: "not checked: the branch, no push time"; Lang read it at :661 on 3c02ec9). Each test drives the site to its failure, asserts
the exact 'not checked' words, and that nothing else is written (no zero log, no decision, no event of the command).
[added 26-11 11:24 Dubai, Lang tick read 9.5 on 6a3ee89 (Lang-tick-9.5-6a3ee89-26-11.md F1, skeptic upheld): a fourth site, cli.py:151-152 on 6a3ee89 and 14777f2
(setpr of a PR the Keeper data does not hold: "PR %d is not in the Keeper data (open_prs/closed_prs): NOT CHECKED"); its mutant M9b2 survived Lang's whole suite, where
test_cli_4_1_to_4_3's tower oracle is skipped. Line numbers: cli.py:141 above is :148 on 14777f2, core.mjs:659 is :664/:667; the tests find the sites by their words.]"""
import json
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
DECISIONS = ("STAGE_RETURN", "BUILD_NOT_CHECKED", "BUILD_STAYS", "BUILD_KEPT", "BUILDER_RELEASED")
SAID_OF_A_CHECK_THAT_RAN = re.compile(r"(?i:no change|unchanged|nothing (?:has )?changed|not changed|no activity|already applied|dry run|imported)|\bOK\b")
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


class Building(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        t = XT(2)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        self.since, self.first = t.s["stage_since"], len(t.log)
        self.total = self.count()

    def count(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def events(self, by=None):
        q = "SELECT signed_by, event FROM events WHERE seq>? ORDER BY seq"
        return [(b, json.loads(e)) for b, e in self.con.execute(q, (self.first,)) if by is None or b == by]

    def snapshot(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])

    def look_at(self, h, look):
        scheduler.run_once(self.con, self.since + h * H, XE)
        return scheduler.collect_logs(self.con, self.since + h * H, look, XE)

    def no_decision_and_clean_report(self):
        self.assertEqual([e["kind"] for _, e in self.events() if e["kind"] in DECISIONS], [])
        lines = [x for _, _, x in scheduler.report_lines(self.con)]
        for x in lines:
            self.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(x), x)
        self.assertEqual((self.snapshot()["context"]["stage"], self.con.execute("SELECT stage FROM tickets").fetchone()[0]), (2, 2))

    # ------------------------------------------------------------ scheduler.py:301

    def test_scheduler_301_a_log_that_could_not_be_stored_is_not_checked_never_a_zero_log(self):
        real, calls = ledger.submit, []

        def chokes_once(con, env, *a, **k):
            calls.append(env["event"])
            if len(calls) == 1:
                raise RuntimeError("the machine choked on the log")
            return real(con, env, *a, **k)
        scheduler.run_once(self.con, self.since + 1 * H, XE)
        before = self.count()
        with mock.patch.object(ledger, "submit", side_effect=chokes_once):
            res = scheduler.collect_logs(self.con, self.since + 2 * H, lambda _: dict(ZERO), XE)
        self.assertEqual(calls, [dict(ZERO, kind="BUILD_LOG"), {"kind": "BUILD_LOG", "taken": False, "reason": "the check could not be recorded: the machine choked on the log"}])
        self.assertEqual((res["accepted"], res["rejected"], self.count() - before), (1, 0, 1))
        self.assertEqual([e for b, e in self.events("CI")], [{"kind": "BUILD_LOG", "taken": False, "reason": "the check could not be recorded: the machine choked on the log"}])
        self.assertEqual([(l["taken"], l["text"], l["reason"], l["delta"]) for l in self.snapshot()["context"]["build_logs"]],
                         [(False, "not checked", "the check could not be recorded: the machine choked on the log", None)])
        self.assertNotIn("No activity", json.dumps(self.snapshot()))
        self.no_decision_and_clean_report()

    def test_scheduler_301_when_the_second_write_fails_too_nothing_is_written(self):
        scheduler.run_once(self.con, self.since + 1 * H, XE)
        before = self.count()
        with mock.patch.object(ledger, "submit", side_effect=RuntimeError("the xstate worker died")) as m:
            with self.assertRaises(RuntimeError):
                scheduler.collect_logs(self.con, self.since + 2 * H, lambda _: dict(ZERO), XE)
        self.assertEqual([c.args[1]["event"] for c in m.call_args_list],
                         [dict(ZERO, kind="BUILD_LOG"), {"kind": "BUILD_LOG", "taken": False, "reason": "the check could not be recorded: the xstate worker died"}])
        self.assertEqual((self.count(), self.snapshot()["context"].get("build_logs") or []), (before, []))

    # ------------------------------------------------------------ core.mjs:659

    def test_core_659_a_branch_with_no_push_time_is_not_checked_never_no_activity(self):
        scheduler.run_once(self.con, self.since + 2 * H, XE)      # the timers of the sweep first (DEEP_DIVE, STALLED, CHASE): not the site
        before = self.count()
        res = scheduler.collect_logs(self.con, self.since + 2 * H, lambda _: dict(ZERO, branch_exists=True), XE)
        self.assertEqual((res["accepted"], self.count() - before), (1, 1))
        self.assertEqual([e for _, e in self.events("CI")], [dict(ZERO, branch_exists=True, kind="BUILD_LOG")])
        logs = self.snapshot()["context"]["build_logs"]
        self.assertEqual([(l["taken"], l["unknown"], l["text"], l["branch_ts"]) for l in logs], [(True, True, "not checked: the branch, no push time", None)])
        self.assertNotIn("No activity", json.dumps(self.snapshot()))
        self.no_decision_and_clean_report()

    def test_core_659_the_same_log_with_a_push_time_is_no_activity(self):
        """The control: the words above come from the missing push time alone."""
        self.look_at(2, lambda _: dict(ZERO, branch_exists=True, branch_ts=self.since - H))
        self.assertEqual([(l["unknown"], l["text"]) for l in self.snapshot()["context"]["build_logs"]], [(False, "No activity")])


# ---------------------------------------------------------------- cli.py:141

class Cli(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        r = ledger.submit(self.con, {"ticket": "1500", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
        assert r["status"] == "accepted", r

    def test_cli_141_setpr_without_keeper_data_is_not_checked_exit_1_nothing_written(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                lines = []
                rc = cli.main(["setpr", "1500", "1600", "--by", "w", "--why", "t", *apply], con=self.con, engine=XE, out=lines.append, now=1000)
                self.assertEqual((rc, lines), (1, ["REFUSED: row 1500: Keeper data not given (--keeper FILE), NOT CHECKED"]))
                self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    # ------------------------------------------------------------ cli.py:151-152 (Lang tick read 6a3ee89, 9.5 NO; skeptic Lang-tick-skeptic-6a3ee89-26-11.md:13-22)

    def keeper(self, open_prs, closed_prs):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"open_prs": open_prs, "closed_prs": closed_prs}, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_cli_152_setpr_of_a_pr_the_keeper_data_does_not_hold_is_not_checked_exit_1_nothing_written(self):
        """The Keeper data is read and holds other PRs, never 1600 (not open, not closed): the PR was not checked. Exit 1, the exact NOT CHECKED line,
        no event, the row's pr unchanged; never 'OK row 1500 setpr: pr None -> 1600' (Lang's mutant: the missing PR taken as a merged PR that names the row)."""
        other = {"title": "Row 1500: other", "body": "", "merged_at": "2026-11-25T10:00:00Z"}
        for open_prs, closed_prs in (({}, {}), ({"1601": other}, {}), ({}, {"1602": other}), ({"1601": other}, {"1602": other})):
            for apply in ((), ("--apply",)):
                with self.subTest(open_prs=sorted(open_prs), closed_prs=sorted(closed_prs), apply=apply):
                    lines = []
                    rc = cli.main(["setpr", "1500", "1600", "--by", "w", "--reason", "t", "--keeper", self.keeper(open_prs, closed_prs), *apply],
                                  con=self.con, engine=XE, out=lines.append, now=1000)
                    self.assertEqual((rc, lines), (1, ["REFUSED: row 1500: PR 1600 is not in the Keeper data (open_prs/closed_prs): NOT CHECKED"]))
                    self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 1)
                    self.assertIsNone(view(ledger.load_state(self.con, "1500"))["ledger_pr"])
                    for x in lines:
                        self.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(x), x)

    def test_cli_152_the_same_command_with_the_pr_in_the_keeper_data_is_written(self):
        """The control: the refusal above comes from the missing PR alone; the same command with PR 1600 merged in closed_prs writes PR_SET."""
        merged = {"title": "Row 1500: done", "body": "", "merged_at": "2026-11-25T10:00:00Z"}
        lines = []
        rc = cli.main(["setpr", "1500", "1600", "--by", "w", "--reason", "t", "--keeper", self.keeper({}, {"1600": merged}), "--apply"],
                      con=self.con, engine=XE, out=lines.append, now=1000)
        self.assertEqual((rc, lines), (0, ["OK row 1500 setpr: pr None -> 1600"]))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 2)
        self.assertEqual(view(ledger.load_state(self.con, "1500"))["ledger_pr"], 1600)


if __name__ == "__main__":
    unittest.main()
