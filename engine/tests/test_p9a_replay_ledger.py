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

    def test_refused_lines_are_recorded_once_across_passes(self):
        """Spec change (P9a-05b): replaces the old gap pin test_known_gap_refused_lines_are_recorded_again. A collector line that is not an envelope is refused on record
        at the first pass only; a second pass adds no row to `rejected` (nor to the event_log)."""
        g = self.gw("one")
        _, first = feed(g)
        n1 = g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
        self.assertEqual(n1, first.count("rejected"))
        self.assertEqual(n1, 7)
        feed(g)
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], n1)

    def test_other_content_refused_again_is_a_new_row(self):
        g = self.gw("one")
        feed(g)
        n1 = g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
        for body in ("one", "two"):
            self.assertEqual(g.take_in({"source": "github", "source_id": "p9a-x", "body": body}), "rejected")
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], n1 + 2)
        self.assertEqual(g.take_in({"source": "github", "source_id": "p9a-x", "body": "one"}), "rejected")
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], n1 + 2)
    def test_same_content_refused_for_another_reason_is_a_new_row(self):
        from bifrost import dume
        env = {"source": "github", "source_id": "p9a-y", "body": "x"}
        g = self.gw("one")
        self.assertEqual(g.take_in(env), "rejected")
        other = dume.Gateway(g.path, writer="someone-else", now=lambda: T0, backup=False, catch_up=False)
        self.addCleanup(other.close)
        self.assertEqual(other.take_in(env), "rejected")
        self.assertEqual(g.con.execute("SELECT COUNT(DISTINCT reason) FROM rejected").fetchone()[0], 2)
        self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
