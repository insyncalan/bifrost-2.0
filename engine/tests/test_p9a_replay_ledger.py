"""P9a-05: the recorded fixture stream replayed twice gives an identical ledger (plan row P9a-05).
The stream goes through the collector and bifrost.github_lines into a dume.Gateway ledger (fresh temp db each time, stand-in decider dume.fold: no node needed).
Compared: the whole event_log, the counts of applied and rejected, and the rejected rows. Replayed twice into ONE ledger: no new event the second time.
Run: cd engine && python3 -m unittest tests.test_p9a_replay_ledger"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIX = HERE / "fixtures" / "p9a_stream"
T0 = 1_795_780_000 + 10 ** 7      # after every fixture time (Nov 2026), so no fact is dated ahead


def stream():
    return [json.loads(p.read_text()) for p in sorted(FIX.glob("[0-9][0-9]_*.json"))] + [json.loads((FIX / "unlinked_revert.json").read_text())]


def lines():
    from bifrost.collector import Collector
    out = []
    c = Collector(out.append)
    for it in stream():
        c.ingest(it)
    return out


def feed(gw):
    """The stream into the ledger: each line as its envelope, taken in, then replayed. -> (replay counts, take_in answers)."""
    from bifrost import github_lines
    answers = [gw.take_in(env) for env in github_lines.handed_on(lines())]
    return gw.replay(), answers


def events(gw):
    return json.dumps([dict(r) for r in gw.con.execute("SELECT * FROM event_log ORDER BY id")], sort_keys=True, default=str)


def dump(gw):
    ev = [dict(r) for r in gw.con.execute("SELECT * FROM event_log ORDER BY id")]
    rej = [dict(r) for r in gw.con.execute("SELECT ts, ticket, reason, payload FROM rejected ORDER BY id")]
    ts = [dict(r) for r in gw.con.execute("SELECT * FROM ticket_state ORDER BY ticket")]
    return json.dumps({"event_log": ev, "rejected": rej, "ticket_state": ts}, sort_keys=True, default=str)


class ReplayLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def gw(self, name):
        from bifrost import dume
        g = dume.Gateway(os.path.join(self.tmp.name, name + ".db"), now=lambda: T0, backup=False)
        self.addCleanup(g.close)
        return g

    def test_two_fresh_ledgers_identical(self):
        a, b = self.gw("a"), self.gw("b")
        ra, _ = feed(a)
        rb, _ = feed(b)
        self.assertGreater(ra["applied"], 0)
        self.assertEqual(ra, rb)
        self.assertEqual(ra["rejected"], rb["rejected"])
        self.assertEqual(dump(a), dump(b))
        self.assertEqual(a.checksum(), b.checksum())

    def test_event_ids_are_the_source_ids_not_random(self):
        a = self.gw("a")
        feed(a)
        ids = [r[0] for r in a.con.execute("SELECT event_id FROM event_log ORDER BY id")]
        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [i for i in ids if i.startswith("github:")])
        self.assertEqual(ids, [e["source"] + ":" + e["source_id"] for e in
                               [{"source": "github", "source_id": i.split(":", 1)[1]} for i in ids]])

    def test_second_pass_into_one_ledger_adds_no_event(self):
        g = self.gw("one")
        _, first = feed(g)
        before = events(g)
        n = g.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        states = json.dumps([dict(r) for r in g.con.execute("SELECT * FROM ticket_state ORDER BY ticket")], sort_keys=True, default=str)
        self.assertGreater(n, 0)
        r2, second = feed(g)
        self.assertEqual((r2["applied"], r2["rejected"], r2["conflict"], r2["waiting"]), (0, 0, 0, 0))
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        self.assertEqual(events(g), before)
        self.assertEqual(states, json.dumps([dict(r) for r in g.con.execute("SELECT * FROM ticket_state ORDER BY ticket")], sort_keys=True, default=str))
        self.assertEqual(second.count("duplicate"), first.count("queued"))      # every fact taken in the first time is a duplicate the second time
        self.assertEqual(second.count("queued"), 0)

    def test_known_gap_refused_lines_are_recorded_again(self):
        """PINNED, not wanted: a collector line that is not an envelope (CI_RESULT, MERGIFY_RESULT, HEAD_CHANGED, ...) is refused on record at every pass, so `rejected` grows
        by the same number each time. The event_log does not.
        Follow-up plan row P9a-05b, owner Cap or Wanda: the rejected table grows 7 rows per replay pass (non-envelope lines refused each pass). If this test fails because the count stayed, the gap is closed: change it to equal."""
        g = self.gw("one")
        _, first = feed(g)
        n1 = g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
        self.assertEqual(n1, first.count("rejected"))
        feed(g)
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 2 * n1)


if __name__ == "__main__":
    unittest.main()
