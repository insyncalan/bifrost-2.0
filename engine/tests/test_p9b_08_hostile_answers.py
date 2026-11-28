"""P9b-08: the replay's hostile cases (order, duplicates, truncated file, scratch cleanup, the refused line and its cap, seed-only with a Keeper row, a ticket in one map only,
an engine fault mid-fold, an empty map). Fixtures as test_p9b_shadow_replay (a temp shadow ledger built through Gateway.append). Needs Node at the pinned version.
Run: cd engine && python3 -m unittest tests.test_p9b_08_hostile_answers"""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from bifrost import decider, drift_job, dume, engine_gate, hourly, shadow_replay
from tests.test_p9b_hourly import Http
from tests.test_p9b_shadow_replay import T0, TO_4, Base


class Hostile(Base):
    def hour(self, keeper_rows, extra=("--replay",), now=T0 + 2000):
        d = self.dir.name
        self.drift = os.path.join(d, "drift.jsonl")
        keeper = os.path.join(d, "keeper.json")
        with open(keeper, "w") as f:
            json.dump({"rows": keeper_rows}, f)
        os.utime(keeper, (now - 60, now - 60))
        argv = ["--ledger", self.path, "--drift-log", self.drift, "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"), "--keeper-rows", keeper] + list(extra)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: now), 0)
        self.stdout = out.getvalue()
        with open(self.drift) as f:
            return [json.loads(l) for l in f]

    def reasons_of(self, lines, kind):
        return [l for l in lines if l.get("kind") == kind]


class Order(Hostile):
    def test_12_order_by_seq_not_ts(self):
        g = self.gw()
        for i, (kind, extra) in enumerate(TO_4, 1):      # the ts of each event runs backwards
            env = {"ticket": "1712", "seq": i, "source": "engine", "source_id": "1712-%d" % i, "event": dict(extra, kind=kind), "actor": "x", "role": "Engine", "ts": T0 + 100 - i}
            self.assertEqual(g.append(env)["status"], "accepted")
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual((res["stages"], res["refused"]), ({"1712": "4"}, []))
        con = sqlite3.connect(self.path)      # a seq gap in the source (the fixture drops the append-only trigger: a real ledger cannot have one): same stage
        con.execute("DROP TRIGGER event_log_no_update")
        con.execute("UPDATE event_log SET seq = seq * 10")
        con.commit()
        con.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual((res["stages"], res["refused"]), ({"1712": "4"}, []))


class Source(Hostile):
    def test_13_duplicate_id_is_ignored_not_counted(self):
        g = self.gw()
        self.history(g, "1712")
        row = dict(g.con.execute("SELECT * FROM event_log WHERE ticket = '1712' AND seq = 2").fetchone())
        with self.assertRaises(sqlite3.IntegrityError):      # the source cannot hold a second row with the same id
            g.con.execute("INSERT INTO event_log (%s) VALUES (%s)" % (",".join(row), ",".join("?" * len(row))), list(row.values()))
        again = g.append({"ticket": "1712", "seq": 2, "source": "engine", "source_id": "1712-2-READY_CHECK_PASSED", "event": {"kind": "READY_CHECK_PASSED"}, "actor": "x", "role": "Engine", "ts": T0 + 2})
        self.assertEqual(again["status"], "duplicate")
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual((res["stages"], res["refused"]), ({"1712": "4"}, []))

    def test_14_truncated_file_is_not_checked(self):
        g = self.gw()
        for t in range(1700, 1740):
            self.history(g, str(t))
        g.close()
        self.assertEqual(len(shadow_replay.replay(self.path)["stages"]), 40)
        with open(self.path, "r+b") as f:
            f.truncate(os.path.getsize(self.path) // 2)
        self.assertIsNone(shadow_replay.replay(self.path))
        self.assertIsNone(shadow_replay.stages(self.path))


class Scratch(Hostile):
    def tmp(self):
        d = os.path.join(self.dir.name, "tmp")
        os.mkdir(d)
        p = mock.patch.object(tempfile, "tempdir", d)
        p.start()
        self.addCleanup(p.stop)
        return d

    def test_15_scratch_removed_when_node_fails(self):
        g = self.gw()
        self.history(g, "1712")
        g.close()
        tmp = self.tmp()
        with mock.patch.object(decider, "decide", side_effect=decider.WrongNode("node v1 is not the pinned")):
            self.assertIsNone(shadow_replay.replay(self.path))
        self.assertEqual(os.listdir(tmp), [])
        self.assertFalse(os.path.exists(shadow_replay.SCRATCH_PATHS[-1]))

    def test_16_two_replays_use_different_dirs(self):
        g = self.gw()
        self.history(g, "1712")
        g.close()
        tmp = self.tmp()
        shadow_replay.replay(self.path)
        first = shadow_replay.SCRATCH_PATHS[-1]
        shadow_replay.replay(self.path)
        second = shadow_replay.SCRATCH_PATHS[-1]
        self.assertNotEqual(os.path.dirname(first), os.path.dirname(second))
        self.assertTrue(first.startswith(tmp) and second.startswith(tmp))
        self.assertEqual(os.listdir(tmp), [])
        self.assertFalse(os.path.exists(first) or os.path.exists(second))


class Hourly(Hostile):
    def test_17_hourly_writes_refused_line_and_20_cap(self):
        g = self.gw()
        self.history(g, "1712")
        for i in range(25):
            self.add(g, "1712", "READY_CHECK_PASSED", n="again%d" % i)      # no row for this event in stage 4
        g.close()
        lines = self.hour([{"row": 1712, "stage": 4, "release": "1.4"}])
        ref = self.reasons_of(lines, "shadow_replay_refused")
        self.assertEqual(len(ref), 1)
        self.assertIs(ref[0]["explained"], False)
        self.assertIn("25 events refused", ref[0]["reason"])
        self.assertEqual(ref[0]["reason"].count("1712 READY_CHECK_PASSED"), 20)
        self.assertNotIn("shadow_replay_refused", self.stdout)      # stdout carries the summary of the shadow lines only
        self.assertNotIn("25 events refused", self.stdout)

    def test_18_seed_only_with_keeper_row_is_explained(self):
        g = self.gw()
        self.history(g, "1712")
        self.seed(g, "1801")
        g.close()
        lines = self.hour([{"row": 1712, "stage": 4, "release": "1.4"}, {"row": 1801, "stage": 3, "release": "1.4"}])
        sh = {l["ticket"]: l for l in self.reasons_of(lines, "shadow")}
        self.assertEqual(list(sh), ["1801"])
        self.assertEqual((sh["1801"]["shadow"], sh["1801"]["keeper"], sh["1801"]["explained"]), (None, "3", True))
        self.assertIn(shadow_replay.SEED_ONLY, sh["1801"]["reason"])

    def test_19_keeper_only_and_shadow_only_diffs(self):
        g = self.gw()
        self.history(g, "1712")
        self.history(g, "1713")
        g.close()
        lines = self.hour([{"row": 1712, "stage": 4, "release": "1.4"}, {"row": 1900, "stage": 3, "release": "1.4"}])
        sh = {l["ticket"]: l for l in self.reasons_of(lines, "shadow")}
        self.assertEqual(sorted(sh), ["1713", "1900"])
        self.assertEqual((sh["1900"]["shadow"], sh["1900"]["keeper"], sh["1900"]["explained"]), (None, "3", False))
        self.assertEqual((sh["1713"]["shadow"], sh["1713"]["keeper"], sh["1713"]["explained"]), ("4", None, False))

    def test_21b_seed_only_ledger_hourly_logs_one_not_checked_line(self):
        g = self.gw()
        self.seed(g, "1801")
        g.close()
        lines = self.hour([{"row": 1801, "stage": 3, "release": "1.4"}])
        nc = [l for l in lines if l.get("key", "").startswith("not-checked:shadow-compare:")]
        self.assertEqual(len(nc), 1)
        self.assertEqual(self.reasons_of(lines, "shadow"), [])
        self.assertTrue(any(l["key"].startswith("shadow-replay:count:") and "history 0, seed-only 1" in l["reason"] for l in lines))      # the count line stays


class Fold(Hostile):
    def test_20_mid_fold_unavailable_is_none(self):
        g = self.gw()
        self.history(g, "1712")
        g.close()
        real, calls = decider.decide, []

        def third_fails(*a, **k):
            calls.append(1)
            if len(calls) == 3:
                raise decider.WrongNode("node v1 is not the pinned")
            return real(*a, **k)
        with mock.patch.object(decider, "decide", side_effect=third_fails):
            self.assertIsNone(shadow_replay.replay(self.path))
        self.assertEqual(len(calls), 3)

    def test_21_seed_only_ledger_is_not_checked(self):
        g = self.gw()
        self.seed(g, "1801")
        g.close()
        self.assertIsNone(shadow_replay.replay(self.path))      # events exist, no ticket got a state: NOT CHECKED, never {}
        self.assertIsNone(shadow_replay.stages(self.path))

    def test_22_value_error_mid_fold_is_not_checked(self):
        g = self.gw()
        self.history(g, "1712")
        g.close()
        real_cols, real_decide = engine_gate.columns, decider.decide
        n = []

        def cols(engine):
            n.append(1)
            if len(n) == 3:
                raise ValueError("invalid literal for int()")
            return real_cols(engine)

        def shape(*a, **k):
            n.append(1)
            return {"ok": True} if len(n) == 3 else real_decide(*a, **k)
        with mock.patch.object(engine_gate, "columns", side_effect=cols):
            self.assertIsNone(shadow_replay.replay(self.path))      # no partial map with the ticket stuck early
        n.clear()
        with mock.patch.object(decider, "decide", side_effect=shape):      # an answer with no "state": KeyError
            self.assertIsNone(shadow_replay.replay(self.path))


class Second(Hostile):
    def test_23_seed_row_before_history_is_not_listed_as_refused(self):
        """GAP-E (the delegate ruled: seed records are skipped before decide): SEEDED_FROM_OLD_LEDGER is no row of rules/transitions.json, so a seed record for a ticket with no state is rule-refused,
        and the refused list only drops it for a ticket that stays seed-only. A seeded ticket that later has history lists its seed record as a refusal."""
        g = self.gw()
        self.seed(g, "1801")
        self.history(g, "1801")
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual(res["stages"], {"1801": "4"})
        self.assertEqual(res["refused"], [])

    def test_26_seed_records_do_not_eat_the_20_line_cap(self):
        g = self.gw()
        for i in range(21):
            t = str(2000 + i)
            self.seed(g, t)
            self.history(g, t)
            self.add(g, t, "READY_CHECK_PASSED", n="again")      # one real refusal each: no row for this event in stage 4
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual(len(res["stages"]), 21)
        self.assertEqual({k for _, k, _ in res["refused"]}, {"READY_CHECK_PASSED"})      # no seed record listed
        self.assertEqual(len(res["refused"]), 21)
        line = [l for l in shadow_replay.log_lines(res, 7) if l["kind"] == "shadow_replay_refused"][0]
        self.assertNotIn("SEEDED_FROM_OLD_LEDGER", line["reason"])
        self.assertEqual(line["reason"].count("READY_CHECK_PASSED"), 20)

    def test_24_first_event_refused_ticket_is_in_neither_map_nor_seed_only(self):
        g = self.gw()
        self.history(g, "1712")
        self.add(g, "1900", "READY_CHECK_PASSED")      # the first event of the ticket: no state to move from
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertEqual(res["stages"], {"1712": "4"})
        self.assertEqual(res["seed_only"], [])
        self.assertEqual([(t, k) for t, k, _ in res["refused"]], [("1900", "READY_CHECK_PASSED")])

    def test_25_map_values_are_strings_like_the_keeper_stages(self):
        g = self.gw()
        self.history(g, "1712")
        self.history(g, "1713", upto=2)
        g.close()
        res = shadow_replay.replay(self.path)
        self.assertTrue(res["stages"] and all(isinstance(t, str) and isinstance(v, str) for t, v in res["stages"].items()), res["stages"])
        lines = self.hour([{"row": 1712, "stage": 4, "release": "1.4"}, {"row": 1713, "stage": int(res["stages"]["1713"]), "release": "1.4"}])
        self.assertEqual(self.reasons_of(lines, "shadow"), [])      # string "4" against the Keeper stage 4: no diff for either ticket


if __name__ == "__main__":
    unittest.main()
