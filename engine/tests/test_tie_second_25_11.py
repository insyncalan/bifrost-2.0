"""25-11 13:13, Jarvis, tests only: the order at a reopening in a tie of one second (ledger._told_while_closed; ruled 08:21, M20205, PROVISIONAL: in the order told; alarms by event number: the Head 12:38). A revert told on the open row and one told on the closed
row in one second: the alarm's own lands. A refusal stored by older code (no place noted, told by its time) in the second of an alarm comes after it. LIMIT, as built: of an alarm stored with no number the newest event of its kind and second is taken."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import XE  # noqa: E402

REVERT, WRONG, DRIFT, REOPEN = {"kind": "PR_REVERTED"}, {"kind": "WRONG_TAG"}, {"kind": "DRIFT_DETECTED"}, {"kind": "REOPEN"}
EDIT = {"kind": "BODY_EDITED", "hash": "v2"}
SAYS = "the ticket is closed (withdrawn): only REOPEN is accepted"


def at(t, by, ev, ts):
    """One order at the second `ts`, accepted."""
    t.n, t.ts = t.n + 1, ts
    r = ledger.submit(t.con, {"ticket": "T", "event": dict(ev), "signed_by": by, "order_ref": f"at{t.n}", "ts": ts}, XE)
    assert r["status"] == "accepted", (ev, r)


def old_refusal(t, by, ev, ts, ref="old"):
    """As older code stored it: no place is noted."""
    t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?, 'T', ?, ?, ?)", (ts, by, SAYS, json.dumps({"ticket": "T", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts})))


def stored_without(t, *keys):
    st = ledger.load_state(t.con, "T")
    for e in st["context"]["late_alarm"]["events"]:
        for k in keys:
            e.pop(k, None)
    t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))


def landed(t):
    """The kinds after the last REOPEN, in the order they are on record."""
    ks = [json.loads(r[0]) for r in t.con.execute("SELECT event FROM events ORDER BY seq")]
    n = max(i for i, e in enumerate(ks) if e["kind"] == "REOPEN")
    return [(e["kind"], e.get("pr")) for e in ks[n + 1:]]


class Reverts(unittest.TestCase):
    """PR_REVERTED pr=9 is of no part of the row: a fact that moves nothing, so it is on record on the open row too."""

    def test_one_on_the_open_row_before_the_close(self):
        for kept in (True, False):                                                                     # the alarm with its number; one stored by older code, by kind and second
            t = L(8)
            s = t.ts + 60
            for by, ev in (("CI", dict(REVERT, pr=9)), ("Head", CLOSE), ("CI", REVERT)):
                at(t, by, ev, s)
            if not kept:
                stored_without(t, "n")
            at(t, "Head", REOPEN, s)
            self.assertEqual((landed(t), t.s["merged"], t.s["late_alarm"]), ([("PR_REVERTED", None)], None, None), kept)
            self.assertTrue(t.rebuilt_equal())

    def test_one_on_the_open_row_after_a_look(self):
        t = L(8)
        s = t.ts + 120
        t.do("CI", OBS(t, "closed"))
        at(t, "CI", REVERT, s)
        at(t, "CI", {**OBS(t, "open"), "seen_ts": s}, s)
        at(t, "CI", dict(REVERT, pr=9), s)
        self.assertEqual(len(t.s["late_alarm"]["events"]), 1)
        at(t, "Head", CLOSE, s)
        at(t, "Head", REOPEN, s)
        self.assertEqual((landed(t), t.s["merged"], t.s["late_alarm"]), ([("PR_REVERTED", None)], None, None))
        self.assertTrue(t.rebuilt_equal())

    def test_between_two_on_the_closed_row_all_in_one_second(self):
        t = L(8)
        s = t.ts + 60
        for by, ev in (("CI", dict(REVERT, pr=9)), ("Head", CLOSE), ("CI", dict(REVERT, pr=8)), ("CI", WRONG), ("CI", dict(REVERT, pr=2100)), ("CI", WRONG), ("Head", REOPEN)):
            at(t, by, ev, s)
        self.assertEqual(landed(t), [("PR_REVERTED", 8), ("WRONG_TAG", None), ("PR_REVERTED", 2100)])      # (a tag that went with the merge cannot be wrong: it stays in the log, told)
        self.assertTrue(t.rebuilt_equal())

    def test_an_older_list_of_two_in_one_second_takes_each_once(self):
        for keys in (("n",), ("n", "of")):
            t = L(8)
            s = t.ts + 60
            for by, ev in (("CI", dict(REVERT, pr=9)), ("Head", CLOSE), ("CI", dict(REVERT, pr=8)), ("CI", dict(REVERT, pr=2100))):
                at(t, by, ev, s)
            stored_without(t, *keys)
            at(t, "Head", REOPEN, s)
            self.assertEqual((landed(t), t.s["merged"]), ([("PR_REVERTED", 8), ("PR_REVERTED", 2100)], None), keys)

    def test_by_kind_and_second_not_another_second_nor_another_kind(self):
        for ev, other, dt in ((REVERT, dict(REVERT, pr=9), 60), (WRONG, dict(REVERT, pr=9), 0)):       # what came later on the open row: the same kind in another second, another kind in the same
            t = L(8)
            s = t.ts + 120
            t.do("CI", OBS(t, "closed"))
            at(t, "CI", ev, s)
            at(t, "CI", {**OBS(t, "open"), "seen_ts": s}, s)
            at(t, "CI", other, s + dt)
            stored_without(t, "n")
            at(t, "Head", CLOSE, s + 120)
            at(t, "Head", REOPEN, s + 120)
            self.assertEqual(landed(t), [(ev["kind"], None)])

    def test_a_number_that_is_not_the_event_s(self):
        """A stored number that points at an event of another kind, or at none: by its kind and second."""
        for n in ("revert", 999, -1, "7", None):
            t = L(8)
            s = t.ts + 60
            at(t, "CI", dict(REVERT, pr=9), s)
            index = len(t.con.execute("SELECT seq FROM events").fetchall()) - 1
            at(t, "Head", CLOSE, s)
            at(t, "CI", WRONG, s)
            st = ledger.load_state(t.con, "T")
            st["context"]["late_alarm"]["events"][0]["n"] = index if n == "revert" else n
            t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
            at(t, "Head", REOPEN, s)
            self.assertEqual((landed(t), t.s["tag"]["wrong"]), ([("WRONG_TAG", None)], True), n)

    def test_the_oldest_form_one_alarm_and_no_list_takes_a_late_event_only(self):
        t = L(8)
        s = t.ts + 60
        at(t, "Head", CLOSE, s)
        at(t, "CI", WRONG, s)
        at(t, "CI", {**OBS(t, "closed"), "seen_ts": s}, s)
        st = ledger.load_state(t.con, "T")
        st["context"]["late_alarm"] = {"text": "WRONG_TAG on a closed row (withdrawn): reopen it or not", "to": "Head", "since": s}
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        at(t, "Head", REOPEN, s)
        self.assertEqual((landed(t), t.s["tag"]["wrong"]), ([("WRONG_TAG", None)], True))


class Refusals(unittest.TestCase):
    def test_an_older_refusal_in_the_second_of_the_alarm_comes_after_it(self):
        for dt, order, state in ((0, ["PR_REVERTED", "DRIFT_DETECTED"], "open"), (1, ["PR_REVERTED", "DRIFT_DETECTED"], "open"), (-1, ["DRIFT_DETECTED"], "closed")):
            t = L(8)
            s = t.ts + 120
            at(t, "Head", CLOSE, s - 60)
            at(t, "CI", REVERT, s)
            old_refusal(t, "CI", DRIFT, s + dt)
            at(t, "Head", REOPEN, s + 60)
            self.assertEqual(([k for k, _ in landed(t)], t.s["pr"]["state"], t.s["map"], t.s["merged"]), (order, state, None, None), dt)      # (the other way round: the drift closes the PR, the revert finds nothing merged)
            self.assertTrue(t.rebuilt_equal())

    def test_after_the_last_alarm_of_that_second(self):
        for n, order in ((1, ["WRONG_TAG", "BODY_EDITED"]), (2, ["WRONG_TAG", "PR_REVERTED", "BODY_EDITED"])):
            t = L(8)
            s = t.ts + 120
            at(t, "Head", CLOSE, s - 60)
            for ev in (WRONG, REVERT)[:n]:
                at(t, "CI", ev, s)
            old_refusal(t, "FDE", EDIT, s)
            at(t, "Head", REOPEN, s + 60)
            self.assertEqual([k for k, _ in landed(t)], order)

    def test_two_older_ones_and_a_noted_one_of_one_second_in_the_order_stored(self):
        t = L(8)
        s = t.ts + 120
        at(t, "Head", CLOSE, s - 60)
        at(t, "CI", REVERT, s)
        old_refusal(t, "FDE", EDIT, s, "k1")
        old_refusal(t, "FDE", dict(EDIT, hash="v3"), s, "k2")
        t.n, t.ts = t.n + 1, s
        self.assertEqual(ledger.submit(t.con, {"ticket": "T", "event": dict(EDIT, hash="v4"), "signed_by": "FDE", "order_ref": "k3", "ts": s}, XE)["status"], "rejected")
        at(t, "Head", REOPEN, s)
        self.assertEqual([json.loads(r[0]).get("hash") for r in t.con.execute("SELECT event FROM events ORDER BY seq DESC LIMIT 3")], ["v4", "v3", "v2"])
        self.assertEqual((landed(t)[0][0], t.s["body_hash"]), ("PR_REVERTED", "v4"))

    def test_a_noted_one_goes_by_its_place_not_by_its_second(self):
        for first in ("refused", "alarm"):
            t = L(8)
            s = t.ts + 120
            at(t, "Head", CLOSE, s)
            for x in (("refused", "alarm") if first == "refused" else ("alarm", "refused")):
                if x == "alarm":
                    at(t, "CI", REVERT, s)
                else:
                    t.n += 1
                    self.assertEqual(ledger.submit(t.con, {"ticket": "T", "event": dict(DRIFT), "signed_by": "CI", "order_ref": "d", "ts": s}, XE)["status"], "rejected")
            at(t, "Head", REOPEN, s)
            self.assertEqual([k for k, _ in landed(t)], ["DRIFT_DETECTED"] if first == "refused" else ["PR_REVERTED", "DRIFT_DETECTED"])


if __name__ == "__main__":
    unittest.main()
