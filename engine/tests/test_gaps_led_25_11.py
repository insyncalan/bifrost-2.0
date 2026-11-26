"""25-11: places of bifrost/ledger.py and bifrost/envelope.py whose change no test noticed (GAPS-4a2ae7b, groups led and env). Asked: which refusals of a closed row land at its reopening (what came before by its place, what older code
refused without a place by its time; not what was refused for another reason), in the order they were told; what an event's row of the log, the answer of submit and the row of `rejected` say; what is kept of an order that cannot be stored."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, REQ, XE  # noqa: E402

EDIT, REOPEN, SAYS = {"kind": "BODY_EDITED", "hash": "v2"}, {"kind": "REOPEN"}, "the ticket is closed (withdrawn): only REOPEN is accepted"
ACT = {"kind": "ACTIVITY", "what": "x"}


def put(t, by, ev, ref, dt=60, ticket="T", engine=XE):
    """One order, its sender's clock `dt` after the row's; the row's clock goes on 60."""
    t.ts += 60
    return ledger.submit(t.con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": ref, "ts": t.ts - 60 + dt}, engine)


def raw(t, by, ev, dt=60):
    """As older code wrote it: nothing lands."""
    was, t.ts, t.n = ledger.load_state(t.con, "T"), t.ts + dt, t.n + 1
    ledger._write(t.con, "T", by, ev, f"raw{t.n}", t.ts, XE, was, XE.decide(was, by, ev, t.ts))


def old_refusal(t, ts):
    """An edit that older code refused on the closed row: no place is noted."""
    t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?, 'T', 'FDE', ?, ?)", (ts, SAYS, json.dumps({"ticket": "T", "event": EDIT, "signed_by": "FDE", "order_ref": "old", "ts": ts})))


def log(t, ticket="T"):
    return [dict(r, event=json.loads(r["event"])) for r in t.con.execute("SELECT * FROM events WHERE ticket = ? ORDER BY seq", (ticket,))]


def kinds(t):
    return [e["event"]["kind"] for e in log(t)]


def last_rejected(con):
    return con.execute("SELECT * FROM rejected ORDER BY id DESC LIMIT 1").fetchone()


class Odd:
    """The machine, but after an event with `odd` the state it gives holds something else."""
    versions = XE.versions

    def decide(self, st, by, ev, ts, fold=False):
        out = XE.decide(st, by, ev, ts, fold)
        out["context"].update(ev.get("odd") or {})
        return out


class WhatLands(unittest.TestCase):
    def test_a_newer_stamp_and_an_edit_that_says_clean(self):
        """Every kind of the list lands; `state: clean` keeps back a MERGE_STATE and nothing else."""
        for by, ev in (("FDE", {"kind": "NEWER_STAMP_OTHER_HASH"}), ("FDE", dict(EDIT, state="clean")), ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x", "state": "clean"})):
            t = L(6)
            t.do("Head", dict(CLOSE))
            self.assertEqual(t.do(by, dict(ev)), SAYS)
            t.do("Head", dict(REOPEN))
            self.assertEqual(kinds(t)[-2:], ["REOPEN", ev["kind"]])
            self.assertLess(t.s["stage"], 5)
            self.assertTrue(t.rebuilt_equal())

    def test_what_says_open_or_closed_and_is_no_opening(self):
        """On a row that GitHub closed: a second look at the closed issue, and another event that says open, end no close."""
        for by, mid in (("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"}), ("CI", {"kind": "PR_REVERTED", "state": "open"}), ("CI", {"kind": "WRONG_TAG", "state": "open"})):
            t = L(8)
            t.do("CI", OBS(t, "closed"))
            self.assertEqual(t.s["closed"]["kind"], "shipped")
            self.assertIsNotNone(t.do("FDE", dict(EDIT)))
            self.assertIsNone(t.do(by, dict(mid, seen_ts=t.ts) if "ISSUE" in mid["kind"] else dict(mid)), mid)
            self.assertIsNone(t.do("CI", OBS(t, "open")))
            self.assertEqual((t.s["closed"], t.s["body_hash"]), (None, "v2"), mid)

    def test_old_looks_at_an_open_row_are_no_opening(self):
        """A row that was never closed before: whatever was seen of it open, the edit that older code refused by a sender whose clock is behind lands."""
        look = {"kind": "ISSUE_OBSERVED", "state": "open"}
        for before in ((look,), (look, look), (dict(ACT, state="closed"), look), (dict(ACT, state="open"), look, look)):
            t = L(6)
            at = t.ts
            for ev in before:
                self.assertIsNone(t.do("CI", dict(ev, seen_ts=t.ts) if ev["kind"] == "ISSUE_OBSERVED" else dict(ev)))
            raw(t, "Head", dict(CLOSE))
            old_refusal(t, at + 30)
            t.do("Head", dict(REOPEN))
            self.assertEqual(t.s["body_hash"], "v2", before)

    def test_old_in_the_second_of_the_opening_before(self):
        """Told by its time, in the second of the opening and of the close after it: it lands (the safe side)."""
        t = L(6)
        raw(t, "Head", dict(CLOSE))
        raw(t, "Head", dict(REOPEN))
        raw(t, "Head", dict(CLOSE), 0)
        old_refusal(t, t.ts)
        t.do("Head", dict(REOPEN))
        self.assertEqual(t.s["body_hash"], "v2")

    def test_only_at_an_opening(self):
        """An event on an open row lands nothing, also when an old refusal's time is after the opening."""
        t = L(6)
        raw(t, "Head", dict(CLOSE))
        old_refusal(t, t.ts + 6000)
        raw(t, "Head", dict(REOPEN))
        n = len(log(t))
        self.assertIsNone(t.do("FDE", dict(ACT)))
        self.assertEqual((kinds(t)[n:], t.s["body_hash"]), (["ACTIVITY"], "v1"))

    def test_what_the_open_row_refused_does_not_land(self):
        """Refused for another reason, whatever its words, and not told again: it does not land when the row is closed and opened later, though the row would take it then."""
        point = "the ticket is closed (x)"
        amend = {"kind": "AMENDMENT_APPROVED", "hash": "v1", "actor": "fde-5", "points": [point]}
        opened = [("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 9})]
        for step, by, ev, why, then in ((2, "CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9}, "no open PR", opened), (7, "Head", {"kind": "PARTS_SET", "x": 1, "y": 1}, "the ticket is merged", [("CI", {"kind": "PR_REVERTED"})]),
                                        (5, "FDE", {"kind": "MAP_DRAFTED", "points": {point: "Covered"}}, point, [("FDE", amend)])):
            t = L(step)
            said = t.do(by, dict(ev))
            self.assertIsNotNone(said, ev)
            self.assertIn(why, said)
            for b, e in then:
                self.assertIsNone(t.do(b, dict(e)), e)
            t.do("Head", dict(CLOSE))
            self.assertIsNone(t.do("Head", dict(REOPEN)))
            self.assertEqual(kinds(t)[-1], "REOPEN")
            self.assertIsNone(t.do(by, dict(ev)), ev)                                                  # (told again, the row takes it)

    def test_the_order_they_were_told_and_the_number_of_the_refusal(self):
        """Told v2 and then v3, by a sender whose clock was set back between them: v3 stands; the second of one order is named by the number of its refusal."""
        t = L(6)
        t.do("Head", dict(CLOSE))
        put(t, "FDE", dict(EDIT), "X", 6000)
        rid = put(t, "FDE", dict(EDIT, hash="v3"), "X", -6000)["rejected_id"]
        put(t, "Head", dict(REOPEN), "r")
        self.assertEqual([(e["event"].get("hash"), e["order_ref"]) for e in log(t)[-3:]], [(None, "r"), ("v2", "X"), ("v3", f"X (refused, {rid})")])
        self.assertEqual(t.s["body_hash"], "v3")

    def test_the_order_the_amendments_were_told(self):
        """M20257: asked again, the first told does not answer the one told after it, whatever the senders' clocks said."""
        t = L(6)
        t.do("Head", dict(CLOSE))
        for h, dt in (("v2", 6000), ("v3", -6000)):
            put(t, "FDE", {"kind": "AMENDMENT_APPROVED", "hash": h, "actor": "fde-5"}, h, dt)
        put(t, "Head", dict(REOPEN), "r")
        self.assertEqual(t.s["flags"]["amendment_refused"], ["v2", "v3"])
        self.assertIsNone(t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"}))
        self.assertEqual(t.s["flags"]["amendment_refused"], ["v3"])

    def test_the_order_of_another_ticket_is_free(self):
        """An order is on record for its own ticket: the fact lands under its own order, so its retry is a duplicate."""
        t = L(6)
        put(t, "Head", {"kind": "CREATED", "hash": "w1", "points": ["AP1"], "author_actor": "pm-1"}, "X", ticket="U")
        t.do("Head", dict(CLOSE))
        put(t, "FDE", dict(EDIT), "X")
        put(t, "Head", dict(REOPEN), "r")
        self.assertEqual((log(t)[-1]["order_ref"], t.s["body_hash"], put(t, "FDE", dict(EDIT), "X")["status"]), ("X", "v2", "duplicate"))


class WhatIsSaid(unittest.TestCase):
    def test_the_stage_before_and_after_each_event(self):
        """from_state is the stage the event before it left, also for what lands."""
        t = L(6)
        t.do("Head", dict(CLOSE))
        for by, ev in (("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}), ("FDE", EDIT), ("FDE", dict(EDIT, hash="v3"))):
            t.do(by, dict(ev))
        t.do("Head", dict(REOPEN))
        e = log(t)
        self.assertEqual([x["event"]["kind"] for x in e[-4:]], ["REOPEN", "CHECK_RED", "BODY_EDITED", "BODY_EDITED"])
        self.assertEqual([x["from_state"] for x in e], [None] + [x["to_state"] for x in e[:-1]])
        self.assertEqual((e[-1]["to_state"], len({x["to_state"] for x in e[-4:]})), ("S0", 3))

    def test_the_answer_names_the_order_s_own_event_and_the_stage_the_row_is_at(self):
        t = L(0)
        self.assertEqual(put(t, "FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}, "a")["stage"], t.s["stage"])
        r = put(t, "Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}, "b")
        self.assertEqual((r["stage"], t.s["stage"]), (1, 1))
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("FDE", dict(EDIT))
        r = put(t, "Head", dict(REOPEN), "r")
        self.assertEqual((r["stage"], t.s["stage"], r["seq"], put(t, "Head", dict(REOPEN), "r")["seq"]), (0, 0, log(t)[-2]["seq"], log(t)[-2]["seq"]))

    def test_the_place_is_noted_on_a_refusal_of_a_closed_row_only(self):
        t = L(6)
        why = t.do("Head", dict(REOPEN))
        self.assertEqual((why, last_rejected(t.con)["reason"]), ("the ticket is not closed", why))
        t.do("Head", dict(CLOSE))
        t.do("FDE", dict(EDIT))
        self.assertEqual(last_rejected(t.con)["reason"], f"{SAYS} [after event {log(t)[-1]['seq']}]")

    def test_a_row_that_cannot_be_stored_is_a_refusal_on_record(self):
        """Whatever the machine lets through must fit its column: refused, with the columns' names in order, kept in `rejected`, nothing else written."""
        t = L(6)
        was, n = t.s, len(log(t))
        for odd, cols in (({"blocked_by": ["x"], "body_hash": {"a": 1}}, "blocked_by, points_version, ticket_hash"), ({"evidence_ts": [1]}, "evidence_at")):
            r = put(t, "FDE", dict(ACT, odd=odd), f"o-{cols}", engine=Odd())
            row = last_rejected(t.con)
            why = f"the row cannot be stored: {cols} is not text or a number"
            self.assertEqual((r["status"], r["reason"], r["rejected_id"], row["reason"]), ("rejected", why, row["id"], why))
            self.assertEqual((row["ticket"], json.loads(row["payload"])["event"]["odd"]), ("T", odd))
            self.assertEqual((t.s, len(log(t)), t.con.in_transaction), (was, n, False))
        self.assertEqual(put(t, "FDE", dict(ACT, odd={"stage_since": 1.5}), "num", engine=Odd())["status"], "accepted")      # (a number is stored)

    def test_what_lands_and_cannot_be_stored_stays_refused(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        for ev in (dict(EDIT, odd={"blocked_by": ["x"]}), dict(EDIT, hash="v3")):
            t.do("FDE", ev)
        self.assertEqual(put(t, "Head", dict(REOPEN), "r", engine=Odd())["status"], "accepted")
        self.assertEqual(([e["event"].get("hash") for e in log(t)[-2:]], t.s["body_hash"]), ([None, "v3"], "v3"))


class Envelope(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.good = {"ticket": "T", "event": {"kind": "X"}, "signed_by": "FDE", "order_ref": "o", "ts": 5}

    def refused(self, env):
        r = ledger.submit(self.con, env, XE, now=9)
        row = last_rejected(self.con)
        self.assertEqual((r["status"], r["rejected_id"], r["reason"]), ("rejected", row["id"], row["reason"]), env)
        return row["reason"], json.loads(row["payload"])

    def test_a_nul_anywhere_in_the_order(self):
        for o in ("a\x00b", "ab\x00", "\x00ab"):
            self.assertEqual(self.refused(dict(self.good, order_ref=o)), ("order_ref cannot be stored (a NUL character)", dict(self.good, order_ref=o)))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_what_is_no_object_and_cannot_be_kept(self):
        """Never silent: it is refused and written down."""
        for env in (float("nan"), 2 ** 60, [float("nan")] * 7, [2 ** 60, "ticket", "event", "signed_by", "order_ref", "ts"]):
            why, kept = self.refused(env)
            self.assertEqual((why, list(kept)), ("the envelope is not an object", ["unserialisable"]))

    def test_an_envelope_that_is_not_complete_is_kept_as_it_came(self):
        """Something beside it cannot be kept, and the envelope itself is not whole: the text of all of it, not a part that looks like an order."""
        for part in ({"order_ref": None}, {"ts": "x"}, {"ticket": " "}, {"signed_by": "nobody"}, {"event": {}}, *({k: ...} for k in self.good), {k: ... for k in self.good}):
            env = {k: v for k, v in {**self.good, **part, "more": float("nan"), "also": "mark", **{f"z{n}": n for n in range(6)}}.items() if v is not ...}
            why, kept = self.refused(env)
            self.assertEqual(list(kept), ["unserialisable"], part)
            self.assertIn("'also': 'mark'", kept["unserialisable"], part)


if __name__ == "__main__":
    unittest.main()
