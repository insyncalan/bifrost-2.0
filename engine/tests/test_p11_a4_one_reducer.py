"""P11 step A4: ONE reducer. The live write (every Gateway) and the replay (selfcheck, rebuild, restore) fold the event log with the same `dume.fold`, so the keys `release`, `seed`
and `engine` of a seeded ticket are in the replay as in the live row. Temp ledgers only: no real or shadow ledger is opened.
Run: cd engine && python3 -m unittest tests.test_p11_a4_one_reducer"""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from bifrost import dume, ledger_check, seed  # noqa: E402
from test_p1_ledger_gateway import env, T0  # noqa: E402

ROWS = [{"row": 1001, "stage": 2, "release": "1.3", "owner": "owner-a", "hold": "", "pr": 7, "title": "one", "src": "x", "ts": 1},
        {"row": 1002, "stage": 4, "release": "none", "owner": "owner-b", "hold": "waiting", "pr": 11, "title": "two", "src": "x", "ts": 1},
        {"row": 1003, "stage": 3, "release": "1.4", "owner": "owner-a", "hold": "", "title": "no pr", "src": "x", "ts": 1}]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = dume.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def state_of(path, ticket):
    con = sqlite3.connect(path)
    try:
        return json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket=?", (ticket,)).fetchone()[0])
    finally:
        con.close()


def set_state(path, ticket, fn):
    con = sqlite3.connect(path)
    try:
        st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket=?", (ticket,)).fetchone()[0])
        fn(st)
        con.execute("UPDATE ticket_state SET state=? WHERE ticket=?", (dume.canon(st), ticket))
        con.commit()
    finally:
        con.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="a4r-")
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "ledger.db")
        self.backup = self.db + ".backup.jsonl"

    def seeded(self, rows=ROWS):
        src = os.path.join(self.dir.name, "list.json")
        with open(src, "w") as f:
            json.dump({"at": 1, "rows": rows}, f)
        with contextlib.redirect_stdout(io.StringIO()):
            code = seed.main([src, "--ledger", self.db, "--apply"], out=lambda *_: None)
        self.assertEqual(code, 0)

    def next_seq(self, t):
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT max(seq) FROM event_log WHERE ticket=?", (t,)).fetchone()[0] + 1
        finally:
            con.close()

    def append(self, t, kind, **kw):
        gw = dume.Gateway(self.db, now=lambda: T0 + 500)
        try:
            ev = {k: kw.pop(k) for k in list(kw) if k in ("field", "value", "written_ts", "actor", "reason")}
            e = env(ticket=t, seq=self.next_seq(t), kind=kind, sid=f"x-{t}-{kind}-{self.next_seq(t)}", ts=T0 + 500, **kw)
            e["event"].update(ev)
            r = gw.append(e)
            self.assertEqual(r["status"], "accepted", r)
        finally:
            gw.close()


class Seeded(Base):
    def test_t1_a_seeded_ledger_passes_selfcheck_rebuild_and_verify_backup(self):
        self.seeded()
        self.assertEqual(run(self.db, "selfcheck")[0], 0, run(self.db, "selfcheck"))
        self.assertEqual(run(self.db, "rebuild")[0], 0, run(self.db, "rebuild"))
        self.assertEqual(run(self.db, "verify-backup")[0], 0, run(self.db, "verify-backup"))
        st = state_of(self.db, "1001")
        self.assertEqual((st["release"], st["seed"]), ("1.3", {"title": "one", "owner": "owner-a", "pr": 7}))
        self.assertIsNone(state_of(self.db, "1002")["release"])

    def test_t2_hold_stage_change_and_board_mirror_keep_replay_and_engine_right(self):
        self.seeded()
        self.append("1001", "HOLD_SET", actor="owner-a", reason="wait")
        self.append("1001", "NOTE", stage=3)
        self.append("1001", "BOARD_MIRRORED", field="status", value="3 QA", written_ts=T0 + 400)
        self.assertEqual(run(self.db, "selfcheck")[0], 0, run(self.db, "selfcheck"))
        st = state_of(self.db, "1001")
        self.assertEqual(st["engine"], {"state": str(st["stage"]), "work": "hold", "done_check_failed": False})
        self.assertEqual(st["stage"], 3)
        self.append("1001", "HOLD_RELEASED", actor="owner-a")
        self.assertEqual(run(self.db, "selfcheck")[0], 0)
        self.assertEqual(state_of(self.db, "1001")["engine"]["work"], "active")

    def test_t3_restore_from_the_backup_equals_the_live_ledger(self):
        self.seeded()
        self.append("1002", "NOTE", stage=5)
        out = os.path.join(self.dir.name, "restored.db")
        self.assertEqual(dume.restore(self.backup, out), sum(1 for _ in open(self.backup)))
        for t in ("1001", "1002", "1003"):
            self.assertEqual(state_of(out, t), state_of(self.db, t), t)
        self.assertEqual(run(out, "selfcheck")[0], 0)

    def test_t4_a_hand_edit_of_release_seed_or_engine_is_found_and_names_the_ticket(self):
        self.seeded()
        for name, fn in (("release", lambda s: s.__setitem__("release", "9.9")),
                         ("seed", lambda s: s["seed"].__setitem__("owner", "someone-else")),
                         ("engine", lambda s: s["engine"].__setitem__("work", "hold"))):
            copy = os.path.join(self.dir.name, f"edit-{name}.db")
            con = sqlite3.connect(self.db)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.close()
            with open(self.db, "rb") as a, open(copy, "wb") as b:
                b.write(a.read())
            set_state(copy, "1001", fn)
            code, out, _ = run(copy, "selfcheck")
            self.assertEqual(code, 1, name)
            self.assertIn("1001", out, name)

    def test_t7_a_seed_event_with_a_null_pr_keeps_pr_null_and_replay_equals_live(self):
        self.seeded()
        self.assertEqual(state_of(self.db, "1003")["seed"], {"title": "no pr", "owner": "owner-a", "pr": None})
        self.assertEqual(run(self.db, "selfcheck")[0], 0)

    def test_t7b_a_seed_event_without_a_pr_key_gives_seed_without_pr_and_with_it_pr_even_null(self):
        gw = dume.Gateway(self.db, now=lambda: T0)
        try:
            for t, extra in (("700", {}), ("701", {"pr": 5}), ("702", {"pr": None})):
                e = env(ticket=t, seq=1, kind="SEEDED_FROM_OLD_LEDGER", stage=2)
                e["event"].update({"release": "1.3", "title": "t", "owner": "o", **extra})
                self.assertEqual(gw.append(e)["status"], "accepted")
        finally:
            gw.close()
        self.assertEqual(state_of(self.db, "700")["seed"], {"title": "t", "owner": "o"})
        self.assertEqual(state_of(self.db, "701")["seed"], {"title": "t", "owner": "o", "pr": 5})
        self.assertEqual(state_of(self.db, "702")["seed"], {"title": "t", "owner": "o", "pr": None})
        self.assertEqual(run(self.db, "selfcheck")[0], 0)
        self.assertEqual(run(self.db, "rebuild")[0], 0)

    def test_t8_seed_main_then_plain_gateway_hold_stage_and_board_mirror_pass_selfcheck_and_dry_rebuild(self):
        self.seeded()
        self.append("1003", "HOLD_SET", actor="owner-a", reason="wait")
        self.append("1003", "NOTE", stage=4)
        self.append("1003", "BOARD_MIRRORED", field="status", value="4 Ready", written_ts=T0 + 300)
        self.assertEqual(run(self.db, "selfcheck")[0], 0)
        self.assertEqual(run(self.db, "rebuild")[0], 0)
        st = state_of(self.db, "1003")
        self.assertEqual(st["engine"], {"state": "4", "work": "hold", "done_check_failed": False})


class Plain(Base):
    def make(self):
        gw = dume.Gateway(self.db, now=lambda: T0)
        try:
            self.assertEqual(gw.append(env(ticket="500", seq=1, kind="TICKET_CREATED", stage=1))["status"], "accepted")
            self.assertEqual(gw.append(env(ticket="500", seq=2, kind="HOLD_SET", stage=2, ts=T0 + 1))["status"], "accepted")
        finally:
            gw.close()

    def test_t5_a_plain_ticket_has_no_engine_seed_or_release_key(self):
        self.make()
        st = state_of(self.db, "500")
        for k in ("engine", "seed", "release"):
            self.assertNotIn(k, st)
        self.assertEqual(run(self.db, "selfcheck")[0], 0)

    def test_t6_an_event_with_a_null_release_keeps_the_key_with_null(self):
        gw = dume.Gateway(self.db, now=lambda: T0)
        try:
            e = env(ticket="600", seq=1, kind="TICKET_CREATED", stage=1)
            e["event"]["release"] = None
            self.assertEqual(gw.append(e)["status"], "accepted")
        finally:
            gw.close()
        st = state_of(self.db, "600")
        self.assertIn("release", st)
        self.assertIsNone(st["release"])
        self.assertNotIn("engine", st)
        self.assertEqual(run(self.db, "selfcheck")[0], 0)
        self.assertEqual(run(self.db, "rebuild")[0], 0)


def fev(kind, ts, stage=None, **body):
    """A bare envelope for `dume.fold` itself: only what the reducer reads."""
    e = {"event": dict(body, kind=kind), "ts": ts, "source": "t"}
    if stage is not None:
        e["stage"] = stage
    return e


class FoldRows(unittest.TestCase):
    """The reducer rows, asserted on `dume.fold` directly."""

    def test_u1_a_fresh_ticket_has_null_escalation_and_since_is_the_event_ts(self):
        st = dume.fold(None, fev("TICKET_CREATED", 1234))
        self.assertIsNone(st["escalated_to"])
        self.assertEqual(st["since"], 1234)
        self.assertEqual(st["stage"], 0)

    def test_u2_the_first_event_with_stage_zero_sets_since_to_its_ts(self):
        st = dume.fold(None, fev("TICKET_CREATED", 50, stage=0))
        self.assertEqual((st["stage"], st["since"]), (0, 50))

    def test_u3_a_stage_change_moves_since_and_the_same_stage_does_not(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st = dume.fold(st, fev("STAGE_MOVED", 20, stage=2))
        self.assertEqual((st["stage"], st["since"]), (2, 20))
        st = dume.fold(st, fev("NOTE", 30, stage=2))
        self.assertEqual(st["since"], 20)

    def test_u4_a_hold_carries_the_hold_set_ts_not_the_stage_since(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st = dume.fold(st, fev("HOLD_SET", 99, actor="a", reason="r"))
        self.assertEqual(st["hold"], {"actor": "a", "reason": "r", "since": 99})
        self.assertEqual(st["since"], 10)
        self.assertEqual(st["work_state"], "hold")

    def test_u5_a_release_of_the_hold_clears_hold_and_escalation(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st = dume.fold(st, fev("ESCALATED", 11, to="boss"))
        self.assertEqual(st["escalated_to"], "boss")
        st = dume.fold(st, fev("HOLD_SET", 12, actor="a", reason="r"))
        st = dume.fold(st, fev("HOLD_RELEASED", 13))
        self.assertIsNone(st["hold"])
        self.assertIsNone(st["escalated_to"])
        self.assertEqual(st["work_state"], "active")
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st["escalated_to"] = "boss"
        st = dume.fold(st, fev("HOLD_RELEASED", 14))
        self.assertIsNone(st["escalated_to"])

    def test_u6_escalation_on_a_held_ticket_stays_hold(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st = dume.fold(st, fev("HOLD_SET", 11, actor="a", reason="r"))
        st = dume.fold(st, fev("ESCALATED", 12, to="boss"))
        self.assertEqual(st["work_state"], "hold")
        self.assertIsNone(st["escalated_to"])
        self.assertEqual(st["hold"]["since"], 11)

    def test_u7_an_empty_string_release_stays_empty_and_the_key_is_kept(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1, release=""))
        self.assertIn("release", st)
        self.assertEqual(st["release"], "")
        self.assertIsNot(st["release"], None)

    def test_u8_a_later_release_overwrites_an_earlier_one(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1, release="1.3"))
        st = dume.fold(st, fev("NOTE", 11, release="1.4"))
        self.assertEqual(st["release"], "1.4")
        st = dume.fold(st, fev("NOTE", 12, release=None))
        self.assertIsNone(st["release"])
        st = dume.fold(st, fev("NOTE", 13))
        self.assertIsNone(st["release"])

    def test_u9_seed_title_and_owner_default_to_empty_text(self):
        for body in ({}, {"title": None, "owner": None}):
            st = dume.fold(None, fev("SEEDED_FROM_OLD_LEDGER", 10, stage=2, **body))
            self.assertEqual(st["seed"], {"title": "", "owner": ""})
        st = dume.fold(None, fev("SEEDED_FROM_OLD_LEDGER", 10, stage=2, title="T", owner="O"))
        self.assertEqual(st["seed"], {"title": "T", "owner": "O"})

    def test_u10_a_state_with_only_an_engine_key_is_recomputed(self):
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        st["engine"] = {"state": "old", "work": "old", "done_check_failed": True}
        self.assertNotIn("seed", st)
        st = dume.fold(st, fev("NOTE", 11, stage=3))
        self.assertEqual(st["engine"], {"state": "3", "work": "active", "done_check_failed": False})

    def test_u11_a_seeded_ticket_engine_follows_the_stage_and_hold_not_escalation(self):
        st = dume.fold(None, fev("SEEDED_FROM_OLD_LEDGER", 10, stage=4, title="t", owner="o"))
        self.assertEqual(st["engine"], {"state": "4", "work": "active", "done_check_failed": False})
        st = dume.fold(st, fev("NOTE", 11))
        self.assertEqual(st["engine"]["state"], "4")
        st = dume.fold(st, fev("ESCALATED", 12, to="boss"))
        self.assertEqual(st["work_state"], "escalated")
        self.assertEqual(st["engine"]["work"], "active")
        st = dume.fold(st, fev("HOLD_SET", 13, actor="a", reason="r"))
        self.assertEqual(st["engine"]["work"], "hold")

    def test_u12_done_check_failed_resets_to_false_at_every_event(self):
        st = dume.fold(None, fev("SEEDED_FROM_OLD_LEDGER", 10, stage=4, title="t", owner="o"))
        st["engine"]["done_check_failed"] = True
        st = dume.fold(st, fev("NOTE", 11))
        self.assertIs(st["engine"]["done_check_failed"], False)

    def test_u13_seed_decide_is_the_fold_and_does_not_touch_the_given_state(self):
        # the dict(state) copy in decide is equivalent: fold copies the state itself
        st = dume.fold(None, fev("TICKET_CREATED", 10, stage=1))
        before = dict(st)
        out = seed.decide(st, fev("NOTE", 11, stage=2))
        self.assertEqual(st, before)
        self.assertEqual(out, dume.fold(before, fev("NOTE", 11, stage=2)))


if __name__ == "__main__":
    unittest.main()
