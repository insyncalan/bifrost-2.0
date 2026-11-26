"""Plan item 1.12 (docs plan line 55), 26-11: the parts of the box that tests/test_work_state_1_12.py did not assert on d3b871e.
Box: event types set_hold, clear_hold, set_waiting_on in the envelope and the role list; set_hold and clear_hold signed only by the roles Head or Human;
set_waiting_on needs target, since, set_by; a wrong role or a missing field is refused and written to `rejected`.
Not asserted before: every role of roles.ROLES (wanda, Scheduler and the Product Manager for CLEAR_HOLD, CI/Scheduler/wanda for SET_WAITING_ON),
and on the DATABASE each wrong role and each missing field of all three events (before: one SET_HOLD by an FDE and one SET_WAITING_ON missing two fields).
The machine's names are upper case (SET_HOLD, CLEAR_HOLD, SET_WAITING_ON; CHECKLIST.md 156). Scratch databases only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, envelope, ledger  # noqa: E402
from bifrost.roles import ROLES  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

HOLDERS = {"Head", "Human"}
# 26-11 f-1-12 (Lang's read of 1.12, C3): the signers of the six work-state events, WRITTEN HERE and never read from XE.signers, so a role added to or taken
# from core.mjs EVENT_SIGNERS turns a test red. Copied from core.mjs:386 at 70b1b0f and CHECKLIST.md 154-161 (SET_HOLD, CLEAR_HOLD: Head or Human; STALLED: the Scheduler only).
SIGNERS = {
    "SET_HOLD": {"Head", "Human"},
    "CLEAR_HOLD": {"Head", "Human"},
    "SET_WAITING_ON": {"Head", "Human", "FDE", "Product Manager"},
    "CLEAR_WAITING_ON": {"Head", "Human", "FDE", "Product Manager"},
    "ACTIVITY": {"FDE", "CI", "Head"},
    "STALLED": {"Scheduler"},
}
SET_HOLD = {"kind": "SET_HOLD", "why": "waits for the Head", "release_condition": "#1602 pushed"}
CLEAR_HOLD = {"kind": "CLEAR_HOLD", "reason": "the push landed"}
SET_WAITING_ON = {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1700000000, "set_by": "Head"}


def held():
    t = XT(2)
    t.do("Head", dict(SET_HOLD))
    return t


class TheEnvelopeAndTheRoleList(unittest.TestCase):
    def test_the_three_kinds_are_known_to_the_machine_and_have_a_signer_list(self):
        for kind in ("SET_HOLD", "CLEAR_HOLD", "SET_WAITING_ON"):
            self.assertIn(kind, XE.signers, kind)
            self.assertTrue(set(XE.signers[kind]) <= set(ROLES), kind)              # the signer list holds roles only
        self.assertEqual(set(XE.signers["SET_HOLD"]), HOLDERS)
        self.assertEqual(set(XE.signers["CLEAR_HOLD"]), HOLDERS)

    def test_the_envelope_takes_each_kind_and_the_ledger_stores_it(self):
        con = db.migrate(db.connect())
        t = XT(2)
        for by, ev, ts in t.log:
            self.assertEqual(ledger.submit(con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"o{ts}", "ts": ts}, XE)["status"], "accepted")
        ts = t.ts
        for i, ev in enumerate((SET_WAITING_ON, SET_HOLD, CLEAR_HOLD)):
            env = {"ticket": "T1", "event": dict(ev), "signed_by": "Head", "order_ref": f"ok{i}", "ts": ts + 60 * (i + 1)}
            self.assertEqual(envelope.problems(env), [], ev["kind"])
            r = ledger.submit(con, env, XE)
            self.assertEqual(r["status"], "accepted", (ev["kind"], r))
            row = con.execute("SELECT event, signed_by FROM events WHERE seq = ?", (r["seq"],)).fetchone()
            self.assertEqual((json.loads(row["event"])["kind"], row["signed_by"]), (ev["kind"], "Head"))


class OnlyTheHeadOrTheHuman(unittest.TestCase):
    def test_set_hold_every_role(self):
        for role in ROLES:
            why = XT(2).refused(role, dict(SET_HOLD))
            if role in HOLDERS:
                self.assertIsNone(why, role)
            else:
                self.assertIn("may be signed", why or "", role)

    def test_clear_hold_every_role(self):
        for role in ROLES:
            t = held()
            why = t.refused(role, dict(CLEAR_HOLD))
            if role in HOLDERS:
                self.assertIsNone(why, role)
                self.assertIsNone(t.s["held"], role)
            else:
                self.assertIn("may be signed", why or "", role)
                self.assertIsNotNone(t.s["held"], role)

    def test_set_waiting_on_roles_outside_its_list_are_refused(self):
        for role in ROLES:
            if role not in SIGNERS["SET_WAITING_ON"]:            # a FIXED list, not the table under test (Lang 26-11 C3)
                self.assertIn("may be signed", XT(2).refused(role, dict(SET_WAITING_ON)) or "", role)


class RefusedAndWrittenToRejected(unittest.TestCase):
    """Each wrong role and each missing field, one at a time, through ledger.submit: status rejected, one more `rejected` row naming the reason, no event written."""

    def setUp(self):
        self.con = db.migrate(db.connect())
        self.t = XT(2)
        for by, ev, ts in self.t.log:
            ledger.submit(self.con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"o{ts}", "ts": ts}, XE)
        self.ts = self.t.ts
        self.n = 0

    def count(self, table):
        return self.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def bad(self, by, ev, word):
        self.n += 1
        rej, evs = self.count("rejected"), self.count("events")
        r = ledger.submit(self.con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"bad{self.n}", "ts": self.ts + self.n}, XE)
        self.assertEqual(r["status"], "rejected", (by, ev))
        self.assertEqual((self.count("rejected"), self.count("events")), (rej + 1, evs), (by, ev))
        reason = self.con.execute("SELECT reason, signed_by FROM rejected WHERE id = ?", (r["rejected_id"],)).fetchone()
        self.assertIn(word, reason["reason"], (by, ev))
        self.assertEqual(reason["signed_by"], by)

    def hold_on_db(self):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "T1", "event": dict(SET_HOLD), "signed_by": "Head", "order_ref": f"hold{self.n}", "ts": self.ts + self.n}, XE)
        self.assertEqual(r["status"], "accepted")

    def test_wrong_roles(self):
        for role in ROLES:
            if role not in HOLDERS:
                self.bad(role, dict(SET_HOLD), "may be signed")
            if role not in SIGNERS["SET_WAITING_ON"]:            # a FIXED list, not the table under test (Lang 26-11 C3)
                self.bad(role, dict(SET_WAITING_ON), "may be signed")
        self.hold_on_db()
        for role in ROLES:
            if role not in HOLDERS:
                self.bad(role, dict(CLEAR_HOLD), "may be signed")

    def test_missing_fields(self):
        for field in ("why", "release_condition"):
            ev = dict(SET_HOLD)
            ev.pop(field)
            self.bad("Head", ev, field)
        for field in ("target", "since", "set_by"):
            ev = dict(SET_WAITING_ON)
            ev.pop(field)
            self.bad("Head", ev, field)
        self.hold_on_db()
        self.bad("Head", {"kind": "CLEAR_HOLD"}, "reason")


# ---- 26-11 f-1-12: Lang's read of 1.12 at d3b871ea, CHANGES C1, C2, C3 ----

class EveryRoleAgainstAFixedList(unittest.TestCase):
    """C3: for each of the six events every role of roles.ROLES, on a row where the event is otherwise fine: a role of SIGNERS is taken,
    any other is refused by the signer check ("may be signed") and the row is untouched (XT.refused asserts that)."""

    def ready(self, kind, role):
        if kind == "SET_HOLD":
            return XT(2), dict(SET_HOLD)
        if kind == "CLEAR_HOLD":
            return held(), dict(CLEAR_HOLD)
        if kind == "SET_WAITING_ON":
            return XT(2), dict(SET_WAITING_ON)
        if kind == "CLEAR_WAITING_ON":
            t = XT(2)
            t.do(role if role in SIGNERS["SET_WAITING_ON"] else "Head", dict(SET_WAITING_ON))      # the setter or the Head clears (DR14): set by the role itself when it may set one
            return t, {"kind": "CLEAR_WAITING_ON", "reason": "#1602 pushed"}
        if kind == "ACTIVITY":
            return XT(2), {"kind": "ACTIVITY", "what": "pushed abc1234 to the branch"}
        t = XT(2)
        t.ts += 2 * 3600                                                     # past the stage's quiet time
        return t, {"kind": "STALLED"}

    def test_the_fixed_lists_name_roles_only(self):
        for kind, roles in SIGNERS.items():
            self.assertTrue(roles and roles <= set(ROLES), kind)

    def sweep(self, kind):
        for role in ROLES:
            t, ev = self.ready(kind, role)
            why = t.refused(role, ev)
            if kind == "CLEAR_WAITING_ON" and role in SIGNERS[kind] and role not in ("Head", "Human"):      # moved with A17 (Jarvis 26-11 03:28): was assertIsNone (a signer's nameless clear taken); moved with A17 Human (Jarvis 26-11 08:11): was role != "Head"
                setter = role if role in SIGNERS["SET_WAITING_ON"] else "Head"
                self.assertEqual(why, f"a clear names no person: only the Head or the Human clears a wait ({setter}, {SET_WAITING_ON['set_by']} set it and asks the Head)", (kind, role))      # moved with A17 Human (Jarvis 26-11 08:11): was "only the Head clears a wait"
            elif role in SIGNERS[kind]:
                self.assertIsNone(why, (kind, role))
            else:
                self.assertIn(f"{kind} may be signed by", why or "", (kind, role))
                self.assertIn(f"not {role}", why or "", (kind, role))

    def test_set_hold(self):
        self.sweep("SET_HOLD")

    def test_clear_hold(self):
        self.sweep("CLEAR_HOLD")

    def test_set_waiting_on(self):
        self.sweep("SET_WAITING_ON")

    def test_clear_waiting_on(self):
        self.sweep("CLEAR_WAITING_ON")

    def test_activity(self):
        self.sweep("ACTIVITY")

    def test_stalled(self):
        self.sweep("STALLED")


class TheBuilderDoesNotExemptTheirOwnRow(unittest.TestCase):
    """C1, Q6 (RULED): the builder (fde-9 on XT(2)) does not exempt their own row by a wait, in whatever spelling of the name; the check is the R11 one
    (samePerson: no zero-width characters, NFKC, no brackets round the whole, the name among the words).
    LIMIT, by design: roles sign, names do not. An FDE may still type somebody else's name ('someone-else' is taken)."""

    OWN = ("fde-9", "FDE-9 ", "fde-9\u200b", "@fde-9", "fde-9 (builder)", "\uff46\uff44\uff45-9", "[fde-9]")

    def test_each_spelling_of_the_builder_is_refused(self):
        for role in ("FDE", "Product Manager"):
            for name in self.OWN:
                with self.subTest(role=role, name=name):
                    t = XT(2)
                    self.assertEqual(t.s["builder"]["actor"], "fde-9")
                    why = t.refused(role, dict(SET_WAITING_ON, set_by=name))
                    self.assertIn("the builder does not exempt their own row by a wait", why or "", (role, repr(name)))
                    self.assertIsNone(t.s["waiting_on"], (role, repr(name)))

    def test_another_name_is_still_taken(self):
        t = XT(2)
        self.assertIsNone(t.refused("FDE", dict(SET_WAITING_ON, set_by="someone-else")))
        self.assertEqual(t.s["waiting_on"]["set_by"], "someone-else")


class SinceIsNotAfterTheEvent(unittest.TestCase):
    """C2: `since` of SET_WAITING_ON is whole seconds and not after the event, as ISSUE_OBSERVED's seen_ts (core.mjs:916)."""

    def test_since_at_the_event_is_taken(self):
        t = XT(2)
        ts = t.ts + 60                                                       # XT.do stamps the next event 60 s on
        self.assertIsNone(t.refused("Head", dict(SET_WAITING_ON, since=ts)))
        self.assertEqual((t.ts, t.s["waiting_on"]["since"]), (ts, ts))

    def test_since_one_second_after_the_event_is_refused(self):
        t = XT(2)
        ts = t.ts + 60
        why = t.refused("Head", dict(SET_WAITING_ON, since=ts + 1))
        self.assertIn("since must be whole seconds, not after the event", why or "")
        self.assertIsNone(t.s["waiting_on"])

    def test_on_the_database_it_lands_in_rejected(self):
        con = db.migrate(db.connect())
        t = XT(2)
        for by, ev, ts in t.log:
            ledger.submit(con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"o{ts}", "ts": ts}, XE)
        n = con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        ts = t.ts + 10
        r = ledger.submit(con, {"ticket": "T1", "event": dict(SET_WAITING_ON, since=ts + 1), "signed_by": "Head", "order_ref": "late1", "ts": ts}, XE)
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], n + 1)
        self.assertIn("not after the event", con.execute("SELECT reason FROM rejected WHERE id = ?", (r["rejected_id"],)).fetchone()["reason"])
        r = ledger.submit(con, {"ticket": "T1", "event": dict(SET_WAITING_ON, since=ts + 5), "signed_by": "Head", "order_ref": "late2", "ts": ts + 5}, XE)
        self.assertEqual(r["status"], "accepted")


if __name__ == "__main__":
    unittest.main()
