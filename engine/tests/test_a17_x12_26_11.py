"""Ruling A17 / DECISIONS 43 (DR14), box X.12, Jarvis 26-11 03:28 (WO-M21852): until an event carries the acting person, only the Head
clears a wait whose event names no person (Jarvis 26-11 08:11: among the agents; the Human may always clear, see test_a17_human_26_11.py); 'same role is enough' (B) is not accepted. A CLEAR_WAITING_ON names no person (its one field is `reason`),
so at the door it is taken from the Head or the Human only (moved with A17 Human (Jarvis 26-11 08:11): was "from the Head only"). What is in a log already still folds. A replacement (SET_WAITING_ON over a wait) is not this ruling:
it stays "the setter or the Head" (Q6, DR14) by role and typed set_by."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, roles  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
END = {"kind": "CLEAR_WAITING_ON", "reason": "r"}
SETTERS = {"Head": "Head", "Human": "Human", "Product Manager": "pm-1", "FDE": "fde-2"}       # every role that may sign a SET_WAITING_ON, and a name each types
# FIXED: who may clear a wait whose event names no person (ruling A17); not computed from the code
CLEARS = {"Head": True, "FDE": False, "Product Manager": False, "Human": True, "CI": False, "Scheduler": False, "wanda": False}      # moved with A17 Human (Jarvis 26-11 08:11): was "Human": False
ONLY_HEAD = "only the Head or the Human clears a wait"                                        # NEW WORDS (core.mjs CLEAR_WAITING_ON); moved with A17 Human (Jarvis 26-11 08:11): was "only the Head clears a wait"


def wait(name, target):
    return {"kind": "SET_WAITING_ON", "target": target, "since": 1, "set_by": name}


def waiting(setter):
    t = XT(2)
    assert t.refused(setter, wait(SETTERS[setter], "first")) is None, setter
    return t


class OnlyTheHeadClears(unittest.TestCase):
    def test_the_list_is_every_role(self):
        self.assertEqual(sorted(CLEARS), sorted(roles.ROLES))

    def test_every_role_on_a_wait_of_every_setter(self):
        for setter in SETTERS:
            for by, allowed in CLEARS.items():
                with self.subTest(setter=setter, by=by):
                    t = waiting(setter)
                    got = t.refused(by, dict(END))
                    self.assertEqual(got is None, allowed, got)
                    self.assertEqual(t.s["waiting_on"], None if allowed else t.s["waiting_on"])
                    if not allowed:
                        self.assertEqual(t.s["waiting_on"]["target"], "first")

    def test_the_setter_of_the_same_role_and_name_is_refused_too(self):
        for setter in ("FDE", "Product Manager"):                         # moved with A17 Human (Jarvis 26-11 08:11): was ("FDE", "Product Manager", "Human")
            t = waiting(setter)
            self.assertIsNotNone(t.refused(setter, dict(END)), setter)
            self.assertEqual(t.s["waiting_on"]["target"], "first")

    def test_the_refusal_says_why(self):
        for by in ("FDE", "Product Manager"):                             # moved with A17 Human (Jarvis 26-11 08:11): was ("FDE", "Product Manager", "Human")
            got = waiting("FDE").refused(by, dict(END)) or "ACCEPTED"
            self.assertIn(ONLY_HEAD, got, by)
            self.assertIn("names no person", got, by)

    def test_the_head_clears_and_the_stage_2_clock_starts_again(self):
        t = waiting("FDE")
        self.assertIsNone(t.refused("Head", dict(END)))
        self.assertIsNone(t.s["waiting_on"])
        self.assertEqual(t.s["wait_cleared"]["ts"], t.ts)

    def test_the_earlier_words_still_come_first(self):
        t = XT(2)
        self.assertIn("not waiting", t.refused("FDE", dict(END)) or "ACCEPTED")
        t = waiting("FDE")
        self.assertIn("reason", t.refused("FDE", {"kind": "CLEAR_WAITING_ON", "reason": " "}) or "ACCEPTED")


class AReplacementIsNotThisRuling(unittest.TestCase):
    # FIXED, as base 70b1b0f: the setter (role, and the typed set_by) or the Head replaces
    def test_the_setter_or_the_head_replaces(self):
        for setter in SETTERS:
            for other in SETTERS:
                with self.subTest(setter=setter, other=other):
                    t = waiting(setter)
                    got = t.refused(other, wait(SETTERS[other], "second"))
                    allowed = other in (setter, "Head")
                    self.assertEqual(got is None, allowed, got)
                    self.assertEqual(t.s["waiting_on"]["target"], "second" if allowed else "first")


def in_the_log(*events):
    """A ledger whose log already holds (hours after entry, role, event), accepted by earlier code; rebuilt -> the row's context."""
    t = XT(2)
    con = db.migrate(db.connect(":memory:"))
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    since = t.s["stage_since"]
    r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    for n, (h, by, ev) in enumerate(events):
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                    ("T", json.dumps(ev), by, f"old-{n}", since + int(h * H), r["rulesets"], "S2", "S2"))
    ledger.rebuild(con, XE)
    return view(ledger.load_state(con, "T"))


class InTheLog(unittest.TestCase):
    def test_a_clear_of_any_signer_already_in_the_log_still_folds(self):
        for by in ("FDE", "Product Manager", "Human", "Head"):
            with self.subTest(by=by):
                s = in_the_log((0.1, "FDE", wait("fde-2", "first")), (0.2, by, dict(END)))
                self.assertIsNone(s["waiting_on"])
                self.assertIsNotNone(s["wait_cleared"])


if __name__ == "__main__":
    unittest.main()
