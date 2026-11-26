"""25-11 04:3x, found by fuzz and by the door job: a value a handler cannot read (a head that is a number, a `missed` that is text, {"toString": 1}) put the row's machine in XState's error status: the event and EVERY
later one was 'accepted' and nothing was applied. Now: refused and written to rejected; a stored frozen row thaws at its next event; a frozen event in an old log folds as a fact with no effect.
Also: C5 a carried read of the one who fixed, C8 an actor that is the same name in other letters, loop causes named like object members, numbers and nesting the store cannot keep.
LIMIT: only these fields are checked for their type (head, head8, hash, merge_sha, actor, builder, points_hash, name, cause, points, missed); any other junk that breaks a handler is refused by the catch."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

BAD = {"toString": 1}
JUNK = [(6, "Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}), (4, "FDE", {"kind": "READ_APPROVE", "head": 12345678, "actor": "r", "points": POINTS}),
        (4, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r", "points": 3}), (4, "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r", "points": {}}),
        (3, "FDE", {"kind": "BODY_EDITED", "hash": 7}), (3, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": {}}), (3, "FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "f", "points": True}),
        (6, "CI", {"kind": "NEW_COMMIT", "head": 5}), (2, "CI", {"kind": "PR_OPENED", "pr": 5, "head": 5}), (8, "Head", {"kind": "TAG_CHECK", "passed": False, "missed": "AP1"}),
        (1, "Head", {"kind": "OWNER_SET", "owner": BAD}), (2, "Head", {"kind": "SIZE_REASON", "reason": BAD}), (2, "Head", {"kind": "PIN", "reason": BAD, "expires": 2_000_000_000}),
        (2, "Head", {"kind": "SET_HOLD", "why": BAD, "release_condition": "x"}), (6, "Head", {"kind": "PARTS_SET", "x": BAD, "y": BAD, "follow_up_id": "1"}), (3, "CI", {"kind": "CHECK_RED", "name": BAD, "head": H1}),
        (2, "Head", {"kind": "CLOSE", "close_kind": BAD, "ref": "r", "reason": "r"}), (4, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": BAD, "points": POINTS}),
        (3, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": "AP1"}), (3, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1", " "]}), (8, "Head", {"kind": "TAG_CHECK", "passed": False, "missed": [1]})]


def stored(t):
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


def send(con, by, ev, ref, ts=1_900_000_000):
    return ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)


def snap(con):
    return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])


class Frozen(unittest.TestCase):
    def test_junk_is_refused_and_written_and_the_row_goes_on(self):
        for step, by, ev in JUNK:
            con = stored(XT(step))
            was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
            r = send(con, by, ev, "junk")
            self.assertEqual((r["status"], con.execute("SELECT count(*) FROM rejected").fetchone()[0], [tuple(x) for x in con.execute("SELECT * FROM tickets")] == was), ("rejected", 1, True), ev)
            self.assertEqual(snap(con)["status"], "active", ev)
            self.assertEqual(send(con, "Head", {"kind": "RELEASE_SET", "release": "1.4"}, "next")["status"], "accepted", ev)
            self.assertEqual(snap(con)["context"]["release"], "1.4")

    def test_a_row_frozen_in_the_store_thaws_at_the_next_event_and_still_refuses_what_is_wrong(self):
        con = stored(XT(4))
        s = snap(con)
        s["status"], s["error"] = "error", {"message": "x"}
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(s),))
        self.assertEqual(send(con, "FDE", {"kind": "MERGED"}, "a")["status"], "rejected")
        self.assertEqual(send(con, "Head", {"kind": "OWNER_SET", "owner": "banner"}, "b")["status"], "accepted")
        self.assertEqual((snap(con)["status"], snap(con)["context"]["owner"], "error" in snap(con)), ("active", "banner", False))

    def test_an_old_log_with_such_an_event_folds_it_as_a_fact_with_no_effect(self):
        t = XT(6)
        con = stored(t)
        for n, (by, ev) in enumerate((("Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}), ("Head", {"kind": "OWNER_SET", "owner": "banner"}))):
            con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,?,?,ts+60,rulesets,to_state,to_state FROM events ORDER BY seq DESC LIMIT 1", (db.canon(ev), by, f"x{n}"))
        ledger.rebuild(con, XE)
        c = snap(con)["context"]
        self.assertEqual((c["stage"], c["owner"], c["version_events"]), (5, "banner", len(t.log) + 2))

    def test_a_refusal_in_an_old_log_still_stops_the_ticket_and_says_where(self):
        con = stored(XT(4))
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Head','x',ts+60,rulesets,to_state,to_state FROM events ORDER BY seq DESC LIMIT 1", (db.canon({"kind": "MERGED", "head": H1, "merge_sha": "m"}),))
        was = rows(con)[0]
        ledger.rebuild(con, XE)                                                                        # R2 (ALAN 25-11 12:47): that ticket alone
        self.assertEqual(stopped(self, con, was)["seq"], con.execute("SELECT max(seq) FROM events").fetchone()[0])  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError


class Stores(unittest.TestCase):
    def test_what_the_store_cannot_keep_is_rejected_and_never_raised(self):
        deep = deeper = []
        for _ in range(3000):
            deeper.append([])
            deeper = deeper[0]
        for ev in ({"kind": "OWNER_SET", "owner": "cap", "x": 2 ** 63}, {"kind": "OWNER_SET", "owner": "cap", "x": -2 ** 70}, {"kind": "OWNER_SET", "owner": "cap", "x": deep}, {"kind": "OWNER_SET", "owner": "cap", "x": [2 ** 53]},
                   {"kind": "PIN", "reason": "r", "expires": 9007199254740993}, {1: 2, "kind": "X"}, {"kind": "OWNER_SET", "owner": "cap", "x": {1: 2}}):
            con = stored(XT(1))
            self.assertEqual((send(con, "Head", ev, "x")["status"], con.execute("SELECT count(*) FROM rejected").fetchone()[0]), ("rejected", 1))
        for ts in (10 ** 30, 2 ** 63, 2 ** 53):
            con = stored(XT(1))
            self.assertEqual((send(con, "Head", {"kind": "OWNER_SET", "owner": "cap"}, "x", ts)["status"], con.execute("SELECT count(*) FROM rejected").fetchone()[0]), ("rejected", 1))
        con = stored(XT(1))
        self.assertEqual(send(con, "Head", {"kind": "OWNER_SET", "owner": "cap", "x": [[[[2 ** 53 - 1]]]]}, "x")["status"], "accepted")


class Readers(unittest.TestCase):
    def test_c8_the_same_name_in_other_letters_is_the_same_reader(self):
        for actor in ("", " ", 0, False, {}, [], ["fde-9"], "FDE-9", "fde-9 ", "PM-1", " pm-1"):
            t = XT(4)
            self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)}), actor)

    def test_c5_a_carried_read_of_the_one_who_fixed_does_not_count(self):
        t = XT(6)
        who = t.s["read"]["actor"]
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True, "fixed_by": who.upper()})
        self.assertEqual((t.stage, t.s["read"]), (4, None))
        self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": who, "points": list(POINTS)}))
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True, "fixed_by": "somebody"})
        self.assertEqual(t.stage, 5)

    def test_a_cause_named_like_an_object_member_is_counted(self):
        for cause in ("constructor", "toString", "__proto__", "hasOwnProperty"):
            t = XT(3)
            for _ in range(3):
                t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": cause})
            self.assertEqual((sum(t.s["loops"]["3"]["attempts"].values()), bool(t.s["loops"]["3"]["escalated"])), (3, True), cause)


if __name__ == "__main__":
    unittest.main()
