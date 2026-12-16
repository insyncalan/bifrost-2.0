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

    def test_a_ticket_not_at_zero_gets_no_ready_step(self):
        self.ticket_at("1")
        self.assertEqual(bm.plan(bm.load_rules(), "1", "5", ready_ok=True), [("1", "MERGED", "5")])

if __name__ == "__main__":
    unittest.main()
