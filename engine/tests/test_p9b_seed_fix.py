"""P9b seed fix (27-11-2026 ~16:00, Wanda M25208/M25215): the seed wrote the importer's 24-11 numbering (old 7 -> 6, old 8 -> 7) into a ledger whose stages are 4 Ready to Merge, 5 Merged,
6 Released; the seeded state had no engine state (engine_gate refused every event on it); titles and holds of the old rows were lost. Temp files only; no network.
Run: cd engine && python3 -m unittest tests.test_p9b_seed_fix"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "tower"))
from bifrost import drift, dume, engine_gate, seed, sweep  # noqa: E402
import views_build  # noqa: E402

NOW = 1_795_772_000


def row(n, stage, release="1.4", ts=NOW - 90000, **more):
    return dict({"row": n, "stage": stage, "release": release, "owner": "", "hold": "", "pr": None, "title": "title %s" % n, "src": "x", "ts": ts}, **more)


class SeedFix(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")

    def seed(self, rows, now=NOW):
        with open(self.src, "w") as f:
            json.dump({"rows": rows}, f)
        with redirect_stdout(io.StringIO()):
            return seed.main([self.src, "--ledger", self.db, "--apply"], now=lambda: now)

    def rel(self):
        return {str(r["id"]): r for rows in views_build.build_release(self.db, now=NOW)["rels"].values() for r in rows}

    def states(self):
        con = sqlite3.connect(self.db)
        try:
            return {t: (s, w, json.loads(st)) for t, s, w, st in con.execute("SELECT ticket, stage, work_state, state FROM ticket_state")}
        finally:
            con.close()

    def test_1_old_stages_become_the_ledgers_stages(self):
        self.seed([row(1, 3), row(2, 5), row(3, 6), row(4, 7), row(5, 8)])
        got = {t: v[0] for t, v in self.states().items()}
        self.assertEqual(got, {"1": 3, "2": 4, "3": 4, "4": 5, "5": 6})          # reads passed and merge ready = 4 Ready to Merge, Merged = 5, Released = 6

    def test_2_the_panel_and_drift_read_the_seeded_stage_right(self):
        self.seed([row(1, 8), row(2, 7)])
        p = views_build.build_panel(self.db, now=NOW)["tickets"]
        self.assertEqual((p["1"]["stage_name"], p["2"]["stage_name"]), ("6 Released", "5 Merged"))
        self.assertTrue(all(v[0] in (4, 5, 6) and str(v[0]) in drift.STATUS for v in self.states().values()))

    def test_3_a_seeded_ticket_takes_the_engines_events_and_the_sweeps(self):
        self.seed([row(1, 3)])
        st = self.states()["1"][2]
        self.assertEqual(st["engine"], {"state": "3", "work": "active", "done_check_failed": False})
        gw = dume.Gateway(self.db, now=lambda: NOW, decide=engine_gate.decide, backup=False, catch_up=False)
        try:
            envs = sweep.sweep(self.db, NOW)
            self.assertTrue(envs)
            self.assertEqual(gw.append(dict(envs[0], seq=gw.last_seq("1") + 1))["status"], "accepted")
        finally:
            gw.close()

    def test_4_the_title_of_the_old_row_is_in_the_view(self):
        self.seed([row(1, 3, title="Fix the thing")])
        self.assertEqual(self.rel()["1"]["title"], "Fix the thing")

    def test_a_title_longer_than_300_characters_is_cut_to_300(self):
        title = "".join(chr(97 + i % 26) for i in range(301))
        self.seed([row(1, 3, title=title)])
        got = self.states()["1"][2]["seed"]["title"]
        self.assertEqual((len(got), got), (300, title[:300]))

    def test_5_a_held_row_is_held_and_a_released_hold_is_active_again(self):
        self.seed([row(1, 3, hold="HOLD: waits Alan")])
        stage, work, st = self.states()["1"]
        self.assertEqual((work, st["hold"]["reason"], st["engine"]["work"]), ("hold", "HOLD: waits Alan", "hold"))
        self.assertEqual([e["event"]["kind"] for e in sweep.sweep(self.db, NOW)], ["HELD_LINE"])        # a held row gets no rungs
        self.seed([row(1, 3, hold="")], now=NOW + 10)
        stage, work, st = self.states()["1"]
        self.assertEqual((work, st["hold"], st["engine"]["work"]), ("active", None, "active"))

    def test_6_an_owner_the_old_row_names_shows_until_a_claim_and_none_is_made_up(self):
        self.seed([row(1, 2, owner="parker"), row(2, 2)])
        p = self.rel()
        self.assertEqual((p["1"]["owner"], p["2"]["owner"]), ("parker", ""))

    def test_7_a_re_run_with_nothing_changed_writes_nothing(self):
        rows = [row(1, 3, hold="HOLD: x"), row(2, 8)]
        self.seed(rows)
        con = sqlite3.connect(self.db)
        n = con.execute("SELECT count(*) FROM event_log").fetchone()[0]
        con.close()
        self.seed(rows, now=NOW + 5)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT count(*) FROM event_log").fetchone()[0], n)
        con.close()

    def test_8_a_hold_with_a_tab_or_control_character_is_still_a_hold(self):
        self.seed([row(1, 3, hold="WAIT\tAlan\x1b[0m"), row(2, 3, title="a\r\nb", owner="par\u200bker")])
        s = self.states()
        self.assertEqual((s["1"][1], s["1"][2]["hold"]["reason"]), ("hold", "WAIT Alan [0m"))      # control characters become a space, the hold is kept
        self.assertEqual(self.rel()["2"]["title"], "a b")

    def test_9_a_row_that_stays_held_but_moves_gets_one_hold_event_not_two(self):
        self.seed([row(1, 3, hold="HOLD: x")])
        self.seed([row(1, 4, hold="HOLD: x")], now=NOW + 10)
        con = sqlite3.connect(self.db)
        kinds = [json.loads(b)["kind"] for (b,) in con.execute("SELECT body FROM event_log WHERE ticket = '1' ORDER BY seq")]
        con.close()
        self.assertEqual(kinds, ["SEEDED_FROM_OLD_LEDGER", "HOLD_SET", "SEEDED_FROM_OLD_LEDGER"])
        self.assertEqual(self.states()["1"][1], "hold")


if __name__ == "__main__":
    unittest.main()
