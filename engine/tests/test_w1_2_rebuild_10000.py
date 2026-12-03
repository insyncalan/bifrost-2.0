"""W1-2 regression: the rebuild of 10,000 events equals the live table.
100 tickets x 100 events go in through ledger.submit (the live path); ledger.recompute then replays every ticket's log from nothing through the engine and must find no difference.
To keep the run short, the engine answers for the live path are taken from one decide_batch call per ticket (the same engine, one node run per ticket instead of one per event);
the replay inside recompute is the real thing, and the shim refuses a call whose stored state or event is not the one the batch walked."""
import json
import unittest
from unittest import mock

from bifrost import db, decide, ledger

TICKETS, PER_TICKET = 100, 100


def script(n):
    """The 100 events of ticket n: created, ready, build entry, then rounds of build exit fail (stays in Build), build exit pass (to QA), QA failed (back to Build).
    A third of the tickets end in QA, a third in Ready to Merge (QA passed last), the rest in Build, so the live table holds more than one stage."""
    fail, ok = {"type": "BUILD_EXIT_CHECKED", "result": "fail"}, {"type": "BUILD_EXIT_CHECKED", "result": "pass"}
    evs, in_qa = [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}], False
    keep = PER_TICKET - 2 if n % 3 == 2 else PER_TICKET
    while len(evs) < keep:
        if in_qa:
            evs.append({"type": "QA_FAILED"})
        else:
            evs.append(ok if (len(evs) + n) % 2 else fail)
        in_qa = evs[-1] is ok if not in_qa else False
    if n % 3 == 2:
        if in_qa:
            evs[-1], in_qa = fail, False
        evs += [ok, {"type": "QA_PASSED"}]
    return evs


class Rebuild(unittest.TestCase):
    def test_the_rebuild_of_10000_events_equals_the_live_table(self):
        con = db.migrate(db.connect())
        answers = {}
        for n in range(TICKETS):
            evs = script(n)
            results, _ = decide.decide_batch(None, evs)
            prev = None
            for ev, r in zip(evs, results):
                self.assertTrue(r["ok"], f"ticket {n}: {ev} refused in the batch: {r}")
                answers[(db.canon(prev), db.canon(ev))] = r
                prev = r["state"]

        def quick(prev, ev):
            return answers[(db.canon(prev), db.canon(ev))]

        with mock.patch.object(ledger, "decide", quick):
            for n in range(TICKETS):
                for i, ev in enumerate(script(n)):
                    out = ledger.submit(con, {"ticket": f"T{n}", "source": "gh", "source_id": f"{n}-{i}", "event": ev, "actor": "builder-login", "role": "Builder", "ts": 1000 + i}, writer="Builder")
                    self.assertEqual(out["status"], "accepted", out)
        con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], sum(len(script(n)) for n in range(TICKETS)))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 10000)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], TICKETS)
        self.assertGreaterEqual(len({r[0] for r in con.execute("SELECT stage FROM ticket_state")}), 3)       # the tickets do not all end in one place
        self.assertEqual(ledger.recompute(con), [])


if __name__ == "__main__":
    unittest.main()
