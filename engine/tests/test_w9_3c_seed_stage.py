"""W9-3c: the cutover tickets are put at their true stage by a separate command: legal steps only, dry run by default, a ticket not at Backlog refused, what cannot be proved stays at Backlog and is listed."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from bifrost import cutover, db, ledger, seed_stage

GOOD = (Path(__file__).resolve().parent / "fixtures" / "ready" / "pass_five_ui.md").read_text()
BAD = (Path(__file__).resolve().parent / "fixtures" / "ready" / "fail_four.md").read_text()
ROWS = [{"ticket": str(t), "title": f"row {t}", "old_merged": t == 109} for t in range(101, 110)]
# old board names, read on purpose: seed_stage still accepts "6 Merge ready", "7 Merged", "8 Released" and "1 Not started" next to the live names, so the fixtures below keep them
STATUS = {"101": "8 Released", "102": "7 Merged", "103": "6 Merge ready", "104": "3 PR open", "105": "3 PR open", "106": "1 Not started", "107": "1 Not started", "108": "0 Ticket review", "109": "7 Merged"}
ITEMS = [{"type": "Issue", "content": {"number": int(t), "type": "Issue", "repository": "insyncalan/clark-plan"}, "status": s} for t, s in STATUS.items()]
PRS = {"104": {"draft": True}, "105": {"draft": False}}
BODIES = {"101": GOOD, "102": GOOD, "103": GOOD, "104": GOOD, "105": GOOD, "106": GOOD, "107": BAD}      # every ticket that takes a ready step needs its stored body: the ready event carries its hash (no body = not checked)
LINT = {"106": {"pass": True, "codes": [], "stamp": "current"}, "107": {"pass": True, "codes": [], "stamp": "current"}}      # the board lint verdict file (made on the tower, not here)
WANT = {"101": 6, "102": 5, "103": 4, "104": 2, "105": 3, "106": 1, "107": 0, "108": 0, "109": 0}


def fixture(d, prs=PRS):
    path = os.path.join(d, "l.sqlite")
    con = db.migrate(db.connect(path))
    cutover.run(con, ROWS, 1000)
    con.close()
    for name, data in (("items.json", ITEMS), ("prs.json", prs), ("bodies.json", BODIES), ("lint.json", LINT)):
        json.dump(data, open(os.path.join(d, name), "w"))
    return path


def cli(d, *extra):
    args = ["--db", os.path.join(d, "l.sqlite"), "--items", os.path.join(d, "items.json"), "--prs", os.path.join(d, "prs.json"), "--bodies", os.path.join(d, "bodies.json"), "--lint", os.path.join(d, "lint.json"), "--ts", "2000", *extra]
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = seed_stage.main(args)
    return code, json.loads(out.getvalue())


def stages(path):
    con = db.connect(path)
    got = {r["ticket"]: r["stage"] for r in con.execute("SELECT ticket, stage FROM ticket_state")}
    n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
    con.close()
    return got, n


class SeedStage(unittest.TestCase):
    def test_an_item_of_another_repo_or_a_pull_request_with_a_plan_number_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            for number, kind, repo in ((101, "PullRequest", "insyncalan/clark"), (103, "Issue", "insyncalan/clark"), (106, "PullRequest", "insyncalan/clark")):      # after the real item: a last-wins read would take it
                ITEMS_EXTRA = {"type": kind, "content": {"number": number, "type": kind, "repository": repo}, "status": "0 Ticket review"}
                items = json.load(open(os.path.join(d, "items.json")))
                json.dump(items + [ITEMS_EXTRA], open(os.path.join(d, "items.json"), "w"))
            self.assertEqual(sorted(seed_stage.load_items(json.load(open(os.path.join(d, "items.json"))))), sorted(STATUS))
            code, rep = cli(d, "--apply")
            got, _ = stages(path)
            self.assertEqual((code, {t: got[t] for t in WANT}), (0, WANT))

    def test_a_dry_run_is_the_default_counts_the_moves_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            before = stages(path)
            code, rep = cli(d)
            self.assertEqual((code, rep["applied"], rep["moves"]), (0, False, 6))
            self.assertEqual(rep["dry_run"]["stages"], {"0": 3, "1": 1, "2": 1, "3": 1, "4": 1, "5": 1, "6": 1})
            self.assertEqual(stages(path), before)

    def test_apply_puts_each_ticket_at_its_true_stage_by_legal_steps(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            code, rep = cli(d, "--apply")
            self.assertEqual((code, rep["applied"], rep["written"]["refused"]), (0, True, []))
            got, _ = stages(path)
            self.assertEqual({t: got[t] for t in WANT}, WANT)
            con = db.connect(path)
            kinds = [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = '101' ORDER BY seq")]
            self.assertEqual(kinds, ["TICKET_CREATED", *seed_stage.CHAIN[6]])
            self.assertEqual(ledger.recompute(con), [])      # the daily replay of every ticket gives the same states: every step was a row of the list

    def test_what_cannot_be_proved_or_was_old_merged_stays_at_backlog_and_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            fixture(d, prs={"104": {"draft": True}})        # no PR fact for 105
            code, rep = cli(d)
            kept = dict(map(tuple, rep["kept"]))
            self.assertEqual(sorted(kept), ["105", "107", "108", "109"])
            self.assertIn("no PR state", kept["105"])
            self.assertIn("the ready lint fails", kept["107"])
            self.assertIn("old_merged", kept["109"])
            self.assertEqual(rep["moves"], 5)

    def test_a_skipped_ticket_stays_at_backlog_and_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            code, rep = cli(d, "--skip", "101, 103", "--apply")
            kept = dict(map(tuple, rep["kept"]))
            self.assertIn("skipped", kept["101"] + kept["103"])
            got, _ = stages(path)
            self.assertEqual((got["101"], got["103"], got["102"], rep["moves"]), (0, 0, 5, 4))

    def test_a_ticket_that_is_not_at_backlog_is_refused_and_a_second_apply_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            cli(d, "--apply")
            before = stages(path)
            code, rep = cli(d, "--apply")
            refused = dict(map(tuple, rep["not_at_backlog"]))
            self.assertEqual(sorted(refused), ["101", "102", "103", "104", "105", "106"])
            self.assertIn("not 0 Backlog", refused["101"])
            self.assertEqual((code, rep["moves"], stages(path)), (0, 0, before))

    def test_a_bad_input_writes_nothing_and_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            before = stages(path)
            open(os.path.join(d, "items.json"), "w").write("{not json")
            code, rep = cli(d, "--apply")
            self.assertEqual((code, rep["applied"], stages(path)), (2, False, before))


class StageOneNeedsLintAndStamp(unittest.TestCase):
    """A ticket at '1 Not started' goes to stage 1 only if the ready lint passes AND the board lint verdict passes AND the REVIEW stamp is current."""

    def go(self, verdict, body=GOOD, lint=True):
        return seed_stage.target("1460", "1 Not started", {}, {"1460": body}, {"1460": verdict} if lint else {})

    def test_lint_passes_and_stamp_current_gives_stage_1(self):
        self.assertEqual(self.go({"pass": True, "codes": [], "stamp": "current"}), (1, ""))

    def test_1460_case_lint_fails_L8_and_no_stamp_stays_at_backlog(self):
        stage, why = self.go({"pass": False, "codes": ["L8"], "stamp": "none"})
        self.assertIsNone(stage)
        self.assertIn("the board lint fails (L8)", why)

    def test_lint_passes_but_no_stamp_stays_at_backlog(self):
        stage, why = self.go({"pass": True, "codes": [], "stamp": "none"})
        self.assertIsNone(stage)
        self.assertIn("no REVIEW stamp", why)

    def test_lint_passes_but_stamp_is_for_an_old_body_stays_at_backlog(self):
        stage, why = self.go({"pass": True, "codes": [], "stamp": "stale"})
        self.assertIsNone(stage)
        self.assertIn("the REVIEW stamp is stale (the body changed after it)", why)

    def test_a_missing_verdict_stays_at_backlog(self):
        stage, why = self.go(None, lint=False)
        self.assertIsNone(stage)
        self.assertIn("no board lint verdict given", why)

    def test_bad_types_stay_at_backlog(self):
        for v in ({"pass": "true", "codes": [], "stamp": "current"}, {"pass": 1, "codes": [], "stamp": "current"},
                  {"pass": True, "codes": [], "stamp": "fresh"}, {"pass": True, "codes": [], "stamp": None}, {"pass": True, "codes": []}, "ok", None):
            self.assertIsNone(self.go(v)[0], v)

    def test_the_ready_lint_still_has_to_pass(self):
        self.assertIsNone(self.go({"pass": True, "codes": [], "stamp": "current"}, body=BAD)[0])

    def test_cli_without_a_lint_file_keeps_stage_1_tickets_at_backlog(self):
        with tempfile.TemporaryDirectory() as d:
            fixture(d)
            code, rep = cli(d)
            self.assertEqual(rep["moves"], 6)
            args = ["--db", os.path.join(d, "l.sqlite"), "--items", os.path.join(d, "items.json"), "--prs", os.path.join(d, "prs.json"), "--bodies", os.path.join(d, "bodies.json"), "--ts", "2000"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                seed_stage.main(args)
            rep = json.loads(out.getvalue())
            self.assertEqual(rep["moves"], 5)
            self.assertIn("no board lint verdict given", dict(map(tuple, rep["kept"]))["106"])


class LiveBoardNames(unittest.TestCase):
    """The live board spells its Status values as the stage list of rules/transitions.json ('1 Ready for Build', '3 QA', '5 Merged'); the old plain names still work."""
    LIVE = {"2 Build": 2, "3 QA": 3, "4 Ready to Merge": 4, "5 Merged": 5, "6 Released": 6}
    # old board names, read on purpose (see seed_stage.DIRECT): no rename
    OLD = {"3 PR open": None, "6 Merge ready": 4, "7 Merged": 5, "8 Released": 6}
    OK = {"pass": True, "codes": [], "stamp": "current"}

    def test_each_live_name_maps_to_its_stage(self):
        for name, stage in self.LIVE.items():
            self.assertEqual(seed_stage.target("1", name, {}, {}), (stage, ""), name)      # red first

    def test_1_ready_for_build_needs_the_same_proof_as_1_not_started(self):
        self.assertEqual(seed_stage.target("1", "1 Ready for Build", {}, {"1": GOOD}, {"1": self.OK}), (1, ""))      # red first
        self.assertEqual(seed_stage.target("1", "1 Not started", {}, {"1": GOOD}, {"1": self.OK}), (1, ""))      # regression pin
        for body, lint in ((None, {"1": self.OK}), (BAD, {"1": self.OK}), (GOOD, {}), (GOOD, {"1": dict(self.OK, stamp="stale")}), (GOOD, {"1": dict(self.OK, stamp="none")}), (GOOD, {"1": dict(self.OK, **{"pass": False})})):
            bodies = {} if body is None else {"1": body}
            stage, why = seed_stage.target("1", "1 Ready for Build", {}, bodies, lint)
            self.assertIsNone(stage)
            self.assertTrue(why.startswith("1 Ready for Build: "), why)      # red first

    def test_0_backlog_stays_at_backlog_and_is_listed(self):
        stage, why = seed_stage.target("1", "0 Backlog", {}, {})
        self.assertIsNone(stage)
        self.assertIn("0 Backlog", why)      # regression pin (also true before)

    def test_the_old_names_still_work(self):      # regression pin
        for name, stage in self.OLD.items():
            if stage:
                self.assertEqual(seed_stage.target("1", name, {}, {}), (stage, ""), name)
        self.assertEqual(seed_stage.target("1", "3 PR open", {"1": {"draft": True}}, {}), (2, ""))
        self.assertEqual(seed_stage.target("1", "3 PR open", {"1": {"draft": False}}, {}), (3, ""))
        self.assertIsNone(seed_stage.target("1", "0 Ticket review", {}, {})[0])

    def test_an_unknown_or_malformed_name_has_no_stage(self):      # regression pin: the existing message
        for name in ("4 Rework", "9 Done", "Merged", "5", "", "7 Released", "5 merged", "3 qa", "5  Merged", " 5 Merged", "5 Merged ", "5 Merged\n", "Ready for Build", "1 Ready For Build"):
            self.assertEqual(seed_stage.target("1", name, {}, {}), (None, f"board status {name!r} has no stage"), name)

    def test_cli_moves_live_named_rows_and_lists_an_unknown_one(self):
        with tempfile.TemporaryDirectory() as d:
            path = fixture(d)
            live = {"101": "6 Released", "102": "5 Merged", "103": "4 Ready to Merge", "104": "2 Build", "105": "3 QA", "106": "1 Ready for Build", "107": "1 Ready for Build", "108": "4 Rework", "109": "0 Backlog"}
            items = [dict(i, status=live[str(i["content"]["number"])]) for i in ITEMS]
            json.dump(items, open(os.path.join(d, "items.json"), "w"))
            code, rep = cli(d, "--apply")
            got, _ = stages(path)
            self.assertEqual((code, {t: got[t] for t in WANT}), (0, WANT))      # red first
            self.assertIn("board status '4 Rework' has no stage", dict(map(tuple, rep["kept"]))["108"])


if __name__ == "__main__":
    unittest.main()
