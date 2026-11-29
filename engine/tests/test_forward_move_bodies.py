"""Forward-move --bodies: a ticket at stage 0 takes T03 READY_CHECK_PASSED from its stored body (the seed_stage bodies file), then MERGED. No body or a body that fails the ready lint stays refused."""
import json
import os
import unittest
from pathlib import Path

from bifrost import back_move as bm
from bifrost import db, ledger, ready, seed_stage
from tests.test_back_move import TS, BackMove, count, state_of

FIX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FIX / "pass_five_ui.md").read_text()
BAD = (FIX / "fail_four.md").read_text()
DC = "old-merged: owner order 29-11 17:34, merged under the old ledger"


class Bodies(BackMove):
    def at_zero(self, *tickets):
        con = db.migrate(db.connect(self.path))
        for i, t in enumerate(tickets, 1):
            self.assertEqual(ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "c" + t, "event": {"type": "TICKET_CREATED"}, "actor": "dume", "role": "Dum-E", "ts": i})["status"], "accepted")
        con.close()

    def bodies_file(self, data):
        p = os.path.join(self.d, "bodies.json")
        json.dump(data, open(p, "w"))
        return p

    def go(self, bodies, apply=True, ticket="T1", to="5"):
        return bm.run(self.path, TS, ticket, to, apply=apply, done_check=DC, bodies=bodies)

    def test_zero_to_five_with_a_good_body_ready_then_merged(self):
        self.at_zero("T1")
        code, lines = self.go({"T1": GOOD})
        self.assertEqual(code, 0, lines)
        self.assertEqual(state_of(self.path), "5")
        con = db.connect(self.path)
        rows = con.execute("SELECT source, source_id, kind, stage, body FROM event_log WHERE source = 'forward-move' ORDER BY seq").fetchall()
        con.close()
        self.assertEqual([(r["kind"], r["stage"], r["source"]) for r in rows], [("READY_CHECK_PASSED", 1, "forward-move"), ("MERGED", 5, "forward-move")])
        self.assertEqual(rows[0]["source_id"], "T1:READY_CHECK_PASSED:%d" % TS)
        self.assertEqual(rows[1]["source_id"], "T1:MERGED:%d" % TS)
        ev = json.loads(rows[0]["body"])
        sid = rows[0]["source_id"]
        self.assertEqual(ev["evidence"], {"forward_move": sid, "done_check": DC})
        seeded = seed_stage._envelope("T1", "READY_CHECK_PASSED", 1, "1 Ready for Build", TS, GOOD)["event"]
        self.assertEqual(ev["body_hash"], seeded["body_hash"])
        self.assertEqual(ev["body_hash"], ready.five_items_hash(GOOD))
        self.assertEqual({k: v for k, v in ev.items() if k != "evidence"}, {k: v for k, v in seeded.items() if k != "evidence"})
        self.assertEqual(json.loads(rows[1]["body"])["evidence"]["done_check"], DC)

    def test_no_body_for_the_ticket_is_refused_listed_and_writes_nothing(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T9": GOOD})
        text = "\n".join(lines)
        self.assertEqual(code, 1, lines)
        self.assertIn("T03 READY_CHECK_PASSED", text)
        self.assertIn("no stored body for T1", text)
        self.assertEqual(self.raw(), raw)

    def test_a_body_that_fails_the_ready_lint_is_refused_and_writes_nothing(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T1": BAD})
        text = "\n".join(lines)
        self.assertEqual(code, 1, lines)
        self.assertIn("fails the ready lint", text)
        self.assertIn("T03 READY_CHECK_PASSED", text)
        self.assertEqual(self.raw(), raw)
        self.assertEqual(self.go({"T1": 5})[0], 1)      # not text: no body

    def test_two_tickets_one_with_a_body_one_without(self):
        self.at_zero("A1", "B0")
        p = self.bodies_file({"A1": GOOD})
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "B0,A1", "--to", "5", "--done-check", DC, "--bodies", p, "--apply")
        self.assertEqual((code, state_of(self.path, "B0"), state_of(self.path, "A1")), (1, "0", "5"))
        self.assertIn("no stored body for B0", out)
        self.assertIn("applied A1", out)

    def test_dry_run_leaves_the_bytes_unchanged_and_second_apply_is_nothing_to_do(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = self.go({"T1": GOOD}, apply=False)
        self.assertEqual(code, 0, lines)
        self.assertEqual((self.raw(), state_of(self.path)), (raw, "0"))
        self.assertIn("READY_CHECK_PASSED", lines[0])
        self.assertEqual(self.go({"T1": GOOD})[0], 0)
        n, raw = count(self.path), self.raw()
        code, lines = self.go({"T1": GOOD})
        self.assertEqual((code, count(self.path), self.raw()), (0, n, raw))
        self.assertIn("nothing to do", lines[0])

    def test_without_bodies_zero_to_five_is_refused_as_before(self):
        self.at_zero("T1")
        raw = self.raw()
        code, lines = bm.run(self.path, TS, "T1", "5", apply=True, done_check=DC)
        self.assertEqual(code, 1)
        self.assertIn("T03 READY_CHECK_PASSED", "\n".join(lines))
        self.assertNotIn("no stored body", "\n".join(lines))
        self.assertEqual(self.raw(), raw)
        self.assertIsNone(bm.plan(bm.load_rules(), "0", "5"))

    def test_other_verdict_rows_stay_refused_with_bodies(self):
        self.at_zero("T1")
        for to, row in (("2", "T07"), ("3", "T07"), ("4", "T07")):
            code, lines = self.go({"T1": GOOD}, to=to)
            self.assertEqual(code, 1, (to, lines))
            self.assertIn(row, "\n".join(lines))
            self.assertEqual(state_of(self.path), "0")

    def test_a_ticket_not_at_zero_gets_no_ready_step(self):
        self.ticket_at("1")
        self.assertEqual(bm.plan(bm.load_rules(), "1", "5", ready_ok=True), [("1", "MERGED", "5")])

    def test_cli_bad_bodies_file_is_exit_2(self):
        self.at_zero("T1")
        raw = self.raw()
        self.assertEqual(self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--done-check", DC, "--bodies", os.path.join(self.d, "none.json"), "--apply")[0], 2)
        self.assertEqual(self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "5", "--done-check", DC, "--bodies", self.bodies_file([1]), "--apply")[0], 2)
        self.assertEqual(self.raw(), raw)


if __name__ == "__main__":
    unittest.main()
