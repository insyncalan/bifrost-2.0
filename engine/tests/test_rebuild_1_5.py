"""Item 1.5: drop `tickets`, replay `events`, compare. Zero mismatches on fixture data, over several seeds, and the compare is
shown to be able to fail (a damaged live table gives mismatches), so "zero" means something."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, replay  # noqa: E402
import fixtures  # noqa: E402


def loaded(seed, tickets=20, per_ticket=130):
    con = db.migrate(db.connect())
    events = fixtures.make_events(seed=seed, tickets=tickets, per_ticket=per_ticket)
    for e in events:
        db.append_event(con, **e)
    return con, len(events)


class Rebuild(unittest.TestCase):
    def test_zero_mismatches_over_five_seeds(self):
        for seed in (1, 2, 3, 4, 5):
            with self.subTest(seed=seed):
                con, n = loaded(seed)
                live = replay.table_rows(con)
                self.assertEqual(len(live), 20)
                self.assertGreaterEqual(n, 2000)
                replay.rebuild(con)
                self.assertEqual(replay.mismatches(live, replay.table_rows(con)), [])

    def test_the_table_really_was_dropped_and_made_again(self):
        con, _ = loaded(7)
        con.execute("DELETE FROM tickets")                              # the live table is empty ...
        self.assertEqual(replay.table_rows(con), [])
        replay.rebuild(con)                                             # ... and the rebuild fills it from the events alone
        self.assertEqual(len(replay.table_rows(con)), 20)

    def test_the_compare_can_fail(self):                                # mutation check of the test itself
        con, _ = loaded(8)
        live = replay.table_rows(con)
        damaged = json.loads(json.dumps(live))
        damaged[0]["stage"] = (damaged[0]["stage"] + 1) % 9
        damaged[1]["version"] += 1
        damaged.pop()                                                   # one ticket missing
        found = replay.mismatches(damaged, replay.table_rows(con))
        self.assertGreaterEqual(len(found), 3, found)

    def test_a_damaged_live_row_is_caught_by_the_rebuild(self):
        con, _ = loaded(9)
        live_before = replay.table_rows(con)
        con.execute("UPDATE tickets SET stage = (stage + 1) % 9 WHERE ticket = 'T1000'")    # a writer typing a stage in
        damaged = replay.table_rows(con)
        self.assertNotEqual(damaged, live_before)
        replay.rebuild(con)
        self.assertEqual(replay.mismatches(live_before, replay.table_rows(con)), [])        # the events win: the typed stage is gone

    def test_replay_does_not_read_a_clock(self):                        # same events in a database made at another moment: same rows
        a, _ = loaded(10)
        import time
        real = time.time
        time.time = lambda: 0.0
        try:
            b, _ = loaded(10)
        finally:
            time.time = real
        self.assertEqual(replay.table_rows(a), replay.table_rows(b))

    def test_replay_order_is_the_seq_not_the_ts(self):                  # a late-written event with an old ts still folds in seq order
        con = db.migrate(db.connect())
        db.append_event(con, ticket="T1", event={"kind": "SET", "set": {"x": 1}}, signed_by="FDE", order_ref="o1", ts=100)
        db.append_event(con, ticket="T1", event={"kind": "SET", "set": {"x": 2}}, signed_by="FDE", order_ref="o2", ts=50)
        live = replay.table_rows(con)
        self.assertEqual(json.loads(live[0]["snapshot"])["x"], 2)
        replay.rebuild(con)
        self.assertEqual(replay.mismatches(live, replay.table_rows(con)), [])


if __name__ == "__main__":
    unittest.main()
