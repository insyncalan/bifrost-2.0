"""25-11 09:17, ruling b (M20417, M20432: only for a LATE REVERT; PROVISIONAL, Alan's line 10 is the rest of the replay split); released by ALAN 10:28. A log of older code (0715c9e and before: a revert told on a closed row was an alarm and the REOPEN did not [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R2 (line 10 / the replay split): 'keep (b) for now; what cannot be applied stops that ticket only' (alan-box-lang-25-11.md:11 item 10 'ANSWERED R2'); Lang stale-labels-6a3ee89]
land it) whose later events do not fold when it lands: the rebuild does not stop, the row stands as its log made it, the revert is LISTED on the row and its alarm stays for the Head. A log that folds with the revert landed, lands it as before (M20017);
any other event that does not fold still stops (the missing-evidence half; since R2, ALAN 25-11 12:47, that ticket alone)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, OBS  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

REVERT, REOPEN = ("CI", {"kind": "PR_REVERTED"}), ("Head", {"kind": "REOPEN"})
DONE = ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
CL = ("Head", dict(CLOSE))


def old(step, *events, ticket="T", con=None):
    """The log as older code wrote it: raw rows, whatever today's machine says of them."""
    t = XT(step)
    con = con if con is not None else db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{ticket}o{n}", "ts": ts}, XE)["status"] == "accepted"
    for n, (by, ev) in enumerate(events):
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", (ticket, db.canon(ev), by, f"{ticket}x{n}", t.ts + 60 * (n + 1), "{}", "S6", "S6"))
    con.execute("UPDATE tickets SET stage = stage")
    return con, t


class Listed(unittest.TestCase):
    def test_what_did_not_fold_is_listed_and_the_rest_stands(self):
        forms = {"done": (CL, REVERT, REOPEN, DONE), "revert again": (CL, REVERT, REOPEN, REVERT), "read and merged": (CL, REVERT, REOPEN, REVERT, ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}),
                 ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40})), "tag": (CL, REVERT, REOPEN, DONE, ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True})),
                 "named": (CL, ("CI", {"kind": "PR_REVERTED", "pr": 2100}), REOPEN, DONE), "twice": (CL, REVERT, REOPEN, DONE, CL, REVERT, REOPEN, DONE)}
        for name, events in forms.items():
            con, t = old(7, *events)
            ledger.rebuild(con, XE)
            s = readapi.ticket(con, "T")
            self.assertIn("late", [x["what"] for x in s["rule_changed"]], name)
            self.assertEqual(len([x for x in s["rule_changed"] if x["what"] == "late"]), 2 if name == "twice" else 1, name)
            self.assertIn("PR_REVERTED", [x for x in s["rule_changed"] if x["what"] == "late"][0]["text"], name)
            self.assertTrue(view(ledger.load_state(con, "T"))["late_alarm"] or name in ("revert again", "read and merged"), name)
            once = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
            ledger.rebuild(con, XE)
            self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], once, name)

    def test_the_alarm_is_for_the_head_and_the_row_is_as_its_log_made_it(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["stage"], bool(s["merged"]), bool(s["done"]), s["late_alarm"]["to"]), (6, True, True, "Head"))
        self.assertIn("did not land", s["late_alarm"]["text"])

    def test_one_that_folds_lands_as_before(self):
        con, t = old(7, CL, REVERT, REOPEN)
        ledger.rebuild(con, XE)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["merged"], s["stage"], s["late_alarm"]), (None, 4, None))
        self.assertNotIn("late", [x["what"] for x in readapi.ticket(con, "T").get("rule_changed") or []])

    def test_a_late_wrong_tag_alone_still_lands_and_other_stops_still_stop(self):
        con, t = old(8, CL, ("CI", {"kind": "WRONG_TAG"}), REOPEN)
        ledger.rebuild(con, XE)
        self.assertTrue(view(ledger.load_state(con, "T"))["tag"]["wrong"])
        for events in ((("Head", {"kind": "MERGED", "head": "b" * 40, "merge_sha": "x"}),), (CL, REOPEN, ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "x"})), (CL, REVERT, REOPEN, DONE, ("Head", {"kind": "MERGED", "head": "b" * 40, "merge_sha": "x"}))):
            con, t = old(7, *events)
            before = rows(con)[0]
            ledger.rebuild(con, XE)                                                                    # R2 (ALAN 25-11 12:47): that ticket alone, its stored row kept
            self.assertEqual(stopped(self, con, before)["seq"], con.execute("SELECT max(seq) FROM events").fetchone()[0], events)  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError

    def test_other_rows_are_not_touched(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE, ticket="T")
        old(5, ticket="U", con=con)
        was = [tuple(r) for r in con.execute("SELECT * FROM tickets WHERE ticket='U'")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets WHERE ticket='U'")], was)

    def test_a_frozen_row_is_folded_the_same_way(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        st = ledger.load_state(con, "T")
        st["status"], st["error"] = "error", {"message": "x"}
        con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        s = view(ledger.current(con, "T", XE))
        self.assertEqual((s["stage"], bool(s["merged"]), bool(s["done"])), (6, True, True))
        self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "z", "ts": t.ts + 9000}, XE)["status"], "accepted")

    def test_a_close_after_the_upgrade_lands_as_every_other(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        for n, (by, ev) in enumerate((CL, REVERT, REOPEN)):
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"n{n}", "ts": t.ts + 9000 + 60 * n}, XE)["status"], "accepted")
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["merged"], s["late_alarm"]), (None, None))
        was = [tuple(r) for r in con.execute("SELECT ticket, stage, snapshot FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([json.loads(r[2])["context"]["stage"] for r in con.execute("SELECT ticket, stage, snapshot FROM tickets")], [json.loads(was[0][2])["context"]["stage"]])
        self.assertEqual([view(ledger.load_state(con, "T"))[k] for k in ("merged", "late_alarm")], [None, None])

    def test_what_else_changed_is_listed_beside_it(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        seq = con.execute("SELECT seq FROM events WHERE json_extract(event, '$.kind') = 'CLOSE'").fetchone()[0]
        con2 = db.migrate(db.connect())
        for e in con.execute("SELECT seq, ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state FROM events ORDER BY seq"):
            con2.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", (*tuple(e)[1:8], "S3" if e["seq"] == seq else e["to_state"]))
        ledger.rebuild(con2, XE)
        self.assertEqual(sorted(x["what"] for x in readapi.ticket(con2, "T")["rule_changed"]), ["late", "stage"])

    def test_nobody_types_it(self):
        t = XT(7)
        t.do("Head", dict(CLOSE))
        t.do("CI", {"kind": "PR_REVERTED"})
        t.do("Head", {"kind": "REOPEN", "lands": "none"})
        self.assertIsNone(t.s["merged"])
        con, _ = old(7, CL, REVERT)
        ledger.rebuild(con, XE)
        ledger.submit(con, {"ticket": "T", "event": {"kind": "REOPEN", "lands": "none"}, "signed_by": "Head", "order_ref": "z", "ts": t.ts + 9000}, XE)
        self.assertIsNone(view(ledger.load_state(con, "T"))["merged"])


if __name__ == "__main__":
    unittest.main()
