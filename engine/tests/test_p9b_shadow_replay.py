"""P9b-08: the shadow stage map is replayed from the shadow ledger's events through the engine (engine_gate.decide) into a scratch copy, not read from the seeded rows.
Fixtures: a temp shadow ledger built through Gateway.append, no network, no board. Needs Node at the pinned version: a run without it says NOT CHECKED (test_needs_node), never a silent skip.
Run: cd engine && python3 -m unittest tests.test_p9b_shadow_replay"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from bifrost import decider, drift_job, dume, hourly, shadow_replay
from tests.test_p9b_hourly import Http

T0 = 1_795_000_000
TO_4 = (("TICKET_CREATED", {"issue": 1712, "title": "Row 1712", "labels": [], "body": "b", "url": None}), ("READY_CHECK_PASSED", {}),
        ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}))      # the moves that bring a ticket to stage 4 (test_p2_05)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b08-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "shadow-ledger.db")

    def gw(self):
        g = dume.Gateway(self.path, now=lambda: T0 + 1000, backup=False, catch_up=False)      # the shadow ledger as the hourly writes it: the stand-in fold, not the engine
        self.addCleanup(g.close)
        return g

    def add(self, g, ticket, kind, extra=None, stage=None, n=None):
        seq = g.last_seq(ticket) + 1
        env = {"ticket": ticket, "seq": seq, "source": "engine", "source_id": "%s-%d-%s" % (ticket, seq, n or kind), "event": dict(extra or {}, kind=kind), "actor": "x", "role": "Engine", "ts": T0 + seq}
        if stage is not None:
            env["stage"] = stage
        return g.append(env)

    def history(self, g, ticket, upto=5, last_stage=None):
        for i, (kind, extra) in enumerate(TO_4[:upto], 1):
            got = self.add(g, ticket, kind, extra, stage=last_stage if i == upto else None)
            self.assertEqual(got["status"], "accepted", got)

    def seed(self, g, ticket, stage=3):
        got = self.add(g, ticket, "SEEDED_FROM_OLD_LEDGER", {"release": "1.4", "title": "t", "owner": "o", "pr": None}, stage=stage)
        self.assertEqual(got["status"], "accepted", got)


class Replay(Base):
    def test_0_the_count_line_says_how_many_tickets_have_history_and_how_many_are_seed_only(self):
        g = self.gw()
        self.history(g, "1712")
        self.history(g, "1713", upto=2)
        self.seed(g, "1801")
        self.seed(g, "1802")
        self.seed(g, "1803")
        res = shadow_replay.replay(self.path)
        self.assertEqual((len(res["stages"]), len(res["seed_only"])), (2, 3))
        lines = shadow_replay.log_lines(res, 7)
        counts = [l for l in lines if l["key"] == "shadow-replay:count:7"]
        self.assertEqual(len(counts), 1)
        self.assertIn("history 2, seed-only 3", counts[0]["reason"])
        self.assertTrue(all("line" not in l for l in lines))      # a diff-shaped line: daily_count must not take it for a NOT CHECKED read
        for bad in (os.path.join(self.dir.name, "none.db"),):
            self.assertIsNone(shadow_replay.replay(bad))          # never 0 and 0
        empty = os.path.join(self.dir.name, "empty.db")
        dume.Gateway(empty, backup=False, catch_up=False).close()
        self.assertIsNone(shadow_replay.replay(empty))

    def test_1_a_ticket_with_a_move_history_gets_the_stage_the_engine_computes(self):
        g = self.gw()
        self.history(g, "1712", last_stage=1)      # the envelope of the last move names a wrong stage (1): the stand-in copies it, the engine does not
        self.assertEqual(drift_job.ledger_rows(g)["1712"]["stage"], "1")
        self.assertEqual(shadow_replay.stages(self.path), {"1712": "4"})

    def test_2_the_shadow_ledger_file_is_not_written(self):
        g = self.gw()
        self.history(g, "1712")
        self.seed(g, "1801")
        g.close()
        before = (open(self.path, "rb").read(), sha(self.path), os.stat(self.path).st_mtime_ns, sorted(os.listdir(self.dir.name)))
        shadow_replay.replay(self.path)
        self.assertEqual((open(self.path, "rb").read(), sha(self.path), os.stat(self.path).st_mtime_ns, sorted(os.listdir(self.dir.name))), before)      # no new file beside it either
        self.assertFalse(os.path.exists(shadow_replay.SCRATCH_PATHS[-1]))      # the scratch is removed after the run
        self.assertNotEqual(os.path.abspath(shadow_replay.SCRATCH_PATHS[-1]), os.path.abspath(self.path))

    def test_3_replay_is_deterministic_and_idempotent(self):
        g = self.gw()
        self.history(g, "1712")
        self.history(g, "1713", upto=2)
        first = shadow_replay.stages(self.path)
        self.assertEqual(shadow_replay.stages(self.path), first)
        self.add(g, "1713", "BUILD_ENTRY_CHECKED", {"result": "pass"})
        second = shadow_replay.stages(self.path)
        self.assertEqual(second["1712"], first["1712"])
        self.assertNotEqual(second["1713"], first["1713"])

    def test_4_a_seed_only_ticket_is_not_in_the_map_and_has_a_stated_reason(self):
        g = self.gw()
        self.history(g, "1712")
        self.seed(g, "1801", stage=3)
        res = shadow_replay.replay(self.path)
        self.assertNotIn("1801", res["stages"])
        self.assertEqual(res["seed_only"], ["1801"])
        lines = [l for l in shadow_replay.log_lines(res, 7) if l.get("ticket") == "1801"]
        self.assertEqual(len(lines), 1)
        self.assertIn("seed only, no engine history", lines[0]["reason"])
        self.assertIs(lines[0]["explained"], True)
        self.assertEqual(res["stages"], {"1712": "4"})      # the map holds the engine ticket only: the seeded stage 3 is not in it as a value either
        self.assertNotIn("3", res["stages"].values())      # never the Keeper stage copied in

    def test_5_the_map_is_not_the_seeded_stage(self):
        g = self.gw()
        self.history(g, "1712", last_stage=3)
        self.assertEqual(drift_job.ledger_rows(g)["1712"]["stage"], "3")      # ticket_state (the fold) says 3
        self.assertEqual(shadow_replay.stages(self.path)["1712"], "4")      # the replay says 4, the old ledger_rows value is not used

    def test_6_a_refused_event_is_listed_not_hidden(self):
        g = self.gw()
        self.history(g, "1712")
        self.add(g, "1712", "READY_CHECK_PASSED", n="again")      # no row for this event in stage 4
        res = shadow_replay.replay(self.path)
        self.assertEqual(res["stages"]["1712"], "4")      # the last accepted stage
        self.assertEqual([(t, k) for t, k, why in res["refused"]], [("1712", "READY_CHECK_PASSED")])
        lines = [l for l in shadow_replay.log_lines(res, 7) if l["kind"] == "shadow_replay_refused"]
        self.assertEqual(len(lines), 1)
        self.assertIn("1712", lines[0]["reason"])

    def test_7_no_node_or_wrong_node_is_not_checked_never_an_empty_map(self):
        g = self.gw()
        self.history(g, "1712")
        with mock.patch.object(decider, "decide", side_effect=decider.WrongNode("node v1 is not the pinned")):
            self.assertIsNone(shadow_replay.stages(self.path))
            self.assertIsNone(shadow_replay.replay(self.path))
        log = os.path.join(self.dir.name, "drift.jsonl")
        self.assertEqual(drift_job.compare_hour(None, {"1712": "4"}, log, T0), 1)
        self.assertIn("NOT CHECKED: shadow events could not be read", json.loads(open(log).readline())["line"])

    def test_8_a_missing_or_unreadable_ledger_is_not_checked(self):
        junk = os.path.join(self.dir.name, "junk.db")
        with open(junk, "wb") as f:
            f.write(b"this is not a database" * 50)
        for p in (os.path.join(self.dir.name, "none.db"), junk, self.dir.name):
            self.assertIsNone(shadow_replay.stages(p), p)
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "none.db")))      # reading never creates the file

    def test_needs_node(self):
        out = subprocess.run(["node", "--version"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, "NOT CHECKED: no node on this box: the replay tests cannot run")
        decider.decide  # the pinned version is checked by decider itself: a wrong one is test_7


class Hourly(Base):
    def run_it(self, extra, now=T0 + 2000):
        d = self.dir.name
        self.drift = os.path.join(d, "drift.jsonl")
        keeper = os.path.join(d, "keeper.json")
        json.dump({"rows": [{"row": 1712, "stage": 3, "release": "1.4"}]}, open(keeper, "w"))
        os.utime(keeper, (now - 60, now - 60))
        argv = ["--ledger", self.path, "--drift-log", self.drift, "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"), "--keeper-rows", keeper] + extra
        self.assertEqual(hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: now), 0)
        return [json.loads(l) for l in open(self.drift)]

    def test_9_hourly_main_passes_the_replay_map(self):
        g = self.gw()
        self.history(g, "1712")
        g.close()
        lines = self.run_it(["--replay"])
        sh = [l for l in lines if l.get("kind") == "shadow"]
        self.assertEqual([(l["ticket"], l["shadow"], l["keeper"]) for l in sh], [("1712", "4", "3")])
        self.assertIn(shadow_replay.NOTE, sh[0]["reason"])
        self.assertNotIn(hourly.SHADOW_NOTE, sh[0]["reason"])
        self.assertTrue(any(l["key"].startswith("shadow-replay:count:") for l in lines))
        os.remove(self.drift)
        off = [l for l in self.run_it([]) if l.get("kind") == "shadow"]      # without the flag: the old behaviour
        self.assertEqual([(l["ticket"], l["shadow"]) for l in off], [("1712", "0")])      # the seeded/fold row: no stage in the envelope, so 0
        self.assertIn(hourly.SHADOW_NOTE, off[0]["reason"])

    def test_10_compare_line_text_names_the_source(self):
        g = self.gw()
        self.history(g, "1712")
        self.seed(g, "1801")
        self.seed(g, "1802")
        g.close()
        sh = [l for l in self.run_it(["--replay"]) if l.get("kind") == "shadow"]
        self.assertIn("replay of the shadow events through the engine", sh[0]["reason"])
        self.assertIn("2 tickets left out as seed only", sh[0]["reason"])


    def test_11_a_known_reasons_table_entry_beats_the_seed_only_reason_for_the_same_ticket(self):
        g = self.gw()
        self.history(g, "1712")      # a ticket with history keeps the map non-empty (an empty map is NOT CHECKED)
        self.seed(g, "1801")      # seed only: no engine history, so the replay leaves it out and gives it the seed-only reason
        self.seed(g, "1802")
        g.close()
        d = self.dir.name
        table = os.path.join(d, "kr.json")
        json.dump({"entries": [{"id": "kr-1", "cause": "keeper_gap_duty_5", "scope": "shadow", "tickets": ["1801"], "reason": "table reason for 1801", "proof": "2201",
                                "added": "2026-11-17", "expires": "2026-11-25"}]}, open(table, "w"))
        keeper = os.path.join(d, "keeper.json")
        json.dump({"rows": [{"row": 1801, "stage": 3, "release": "1.4"}, {"row": 1802, "stage": 3, "release": "1.4"}]}, open(keeper, "w"))
        os.utime(keeper, (T0 + 1940, T0 + 1940))
        drift = os.path.join(d, "drift.jsonl")
        argv = ["--ledger", self.path, "--drift-log", drift, "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"), "--keeper-rows", keeper,
                "--known-reasons", table, "--replay"]
        self.assertEqual(hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0 + 2000), 0)
        sh = {l["ticket"]: l for l in (json.loads(x) for x in open(drift)) if l.get("kind") == "shadow"}
        self.assertIn("table reason for 1801", sh["1801"]["reason"])
        self.assertNotIn(shadow_replay.SEED_ONLY, sh["1801"]["reason"])
        self.assertIn(shadow_replay.SEED_ONLY, sh["1802"]["reason"])      # no table entry: the seed-only reason stands


if __name__ == "__main__":
    unittest.main()
