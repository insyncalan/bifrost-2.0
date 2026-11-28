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
STATUS = {"101": "8 Released", "102": "7 Merged", "103": "6 Merge ready", "104": "3 PR open", "105": "3 PR open", "106": "1 Not started", "107": "1 Not started", "108": "0 Ticket review", "109": "7 Merged"}
ITEMS = [{"type": "Issue", "content": {"number": int(t), "type": "Issue", "repository": "insyncalan/clark-plan"}, "status": s} for t, s in STATUS.items()]
PRS = {"104": {"draft": True}, "105": {"draft": False}}
BODIES = {"106": GOOD, "107": BAD}
WANT = {"101": 6, "102": 5, "103": 4, "104": 2, "105": 3, "106": 1, "107": 0, "108": 0, "109": 0}


def fixture(d, prs=PRS):
    path = os.path.join(d, "l.sqlite")
    con = db.migrate(db.connect(path))
    cutover.run(con, ROWS, 1000)
    con.close()
    for name, data in (("items.json", ITEMS), ("prs.json", prs), ("bodies.json", BODIES)):
        json.dump(data, open(os.path.join(d, name), "w"))
    return path


def cli(d, *extra):
    args = ["--db", os.path.join(d, "l.sqlite"), "--items", os.path.join(d, "items.json"), "--prs", os.path.join(d, "prs.json"), "--bodies", os.path.join(d, "bodies.json"), "--ts", "2000", *extra]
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
            self.assertIn("ready lint fails", kept["107"])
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


if __name__ == "__main__":
    unittest.main()
