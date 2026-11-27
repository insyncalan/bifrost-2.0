"""P7 D2, the real queued conflict: the raw Dum-E pr.get of a queued PR that cannot merge (live read of a real PR, fixture bytes kept as read) goes through the same chain the
adapter tests use: DumeGh (the gateway of the executor) reads it, collector.dume_pr_item makes the item, the collector gives ONE MERGE_CONFLICT, the merge path gives MERGE_FAILED,
the ledger gateway takes it once. The queue label is read from the fixture itself. Fixture only, no live call. Run: cd engine && python3 -m unittest tests.test_p7_d2_queued_conflict"""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from bifrost import collector, dume, gh_dume, merge_path
from bifrost.collector import Collector

FIX = Path(__file__).resolve().parent / "fixtures" / "p7_d2" / "pr_get_conflict_queued.out"
HEAD = "d5205b96c68e2872e740be3b29daed1dd4738d08"
T0 = 1795000000


def raw():
    return json.loads(FIX.read_bytes())


def facts(reply=None, times=1):
    out = []
    c = Collector(out.append)
    for _ in range(times):
        c.ingest(collector.dume_pr_item((reply or raw())["detail"]["pr"]))
    return out


def ledger(path, out):
    """Replay: the engine events of the collector facts go to the ledger gateway (ticket in stage 4 first), source_id of the fact."""
    gw = dume.Gateway(path, now=lambda: T0 + 1)
    try:
        for e in out:
            ev = {"kind": "TICKET_CREATED", "ticket": e["ticket"]}
            if gw.last_seq(e["ticket"]) == 0:
                gw.append({"ticket": e["ticket"], "seq": 1, "source": "engine", "source_id": "create-" + e["ticket"], "event": ev, "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": T0})
        for f, m in zip(out, merge_path.engine_events(out)):
            gw.append({"ticket": f["ticket"], "seq": gw.last_seq(f["ticket"]) + 1, "source": f["source"], "source_id": f["source_id"], "event": dict(m, kind=m["type"]),
                       "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": T0 + 2})
    finally:
        gw.close()
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT ticket, kind, body FROM event_log ORDER BY id").fetchall()
    finally:
        con.close()


class QueuedConflictFixture(unittest.TestCase):
    def test_1_the_fixture_is_the_raw_pr_get_of_a_queued_dirty_pr(self):
        r = raw()
        self.assertEqual((r["op"], r["status"], r["detail"]["pr"]["number"], r["detail"]["pr"]["head_sha"]), ("pr.get", "done", 2450, HEAD))
        self.assertEqual((r["detail"]["pr"]["mergeable"], r["detail"]["pr"]["mergeable_state"], r["detail"]["pr"]["labels"]), (False, "dirty", ["queue"]))

    def test_2_exactly_one_merge_conflict_for_this_pr_at_this_head(self):
        out = facts()
        self.assertEqual([(e["name"], e["pr"], e["head_sha"], e["result"]) for e in out], [("MERGE_CONFLICT", 2450, HEAD, "fail")])
        self.assertEqual(merge_path.engine_events(out), [merge_path.merge_failed(HEAD, "conflict", out[0]["ticket"])])

    def test_3_the_queue_label_comes_from_the_fixture_not_from_an_input(self):
        r = raw()
        r["detail"]["pr"]["labels"] = ["v1.4"]                      # same bytes, label changed: the fact goes
        self.assertEqual(facts(r), [])
        self.assertEqual(len(facts()), 1)

    def test_3b_the_conflict_comes_from_the_fixtures_mergeable_fields(self):
        for kw in ({"mergeable": True}, {"mergeable": None}, {"mergeable_state": "clean"}, {"mergeable": True, "mergeable_state": "clean"}):
            r = raw()
            r["detail"]["pr"].update(kw)
            self.assertEqual(facts(r), [], kw)

    def test_4_the_gateway_adapter_reads_the_same_reply_and_agrees(self):
        calls = []

        def transport(op, args):
            calls.append((op, args))
            return raw()
        p = gh_dume.DumeGh(transport).pr("insyncalan/clark", 2450)
        self.assertEqual(calls, [("pr.get", {"repo": "code", "target": "2450", "payload": {}})])
        self.assertEqual((p["state"], p["head"]["sha"], p["merged"], p["mergeable"]), ("open", HEAD, False, False))

    def test_5_two_hourly_reads_give_one_fact(self):
        self.assertEqual(len(facts(times=2)), 1)

    def test_6_replay_twice_gives_the_same_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            a = ledger(os.path.join(d, "a.db"), facts())
            b = ledger(os.path.join(d, "b.db"), facts())
            self.assertEqual(a, b)
            self.assertEqual([k for _, k, _ in a].count("MERGE_FAILED"), 1, a)
            again = ledger(os.path.join(d, "a.db"), facts())            # the same ledger, replayed again: nothing added
            self.assertEqual(again, a)


if __name__ == "__main__":
    unittest.main()
