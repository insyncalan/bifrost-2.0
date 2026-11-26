"""Box 4.3, the Human 26-11 Q61 (FINAL) "Yes: refuse it openly and list it as rejected" and Q62 (FINAL) "Yes: only for the same action and content"; the Head 26-11 13:07:
the key of an order is (ticket, order_ref, op, content). A second, different op under a used order_ref is refused aloud (the reason names the op that holds the order) and listed
in `rejected`, never a silent 'duplicate'; 'duplicate' only for the same op with the same content; anything else under a used order is refused aloud and listed.
Finding 3 of the independent red team (26-11): a CHECK_RED sent under the order of a CHECK_GREEN vanished as 'duplicate'.
Q41 (the repeat rules) is not touched: the same event under a NEW order is still the machine's word. At the door only: a rebuild folds the log as it is."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from xhelpers import H1, REQ, XE, XT  # noqa: E402
from test_doors_25_11 import put  # noqa: E402

HOLD = {"kind": "HOLD", "reason": "r"}
ROW = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "stage": 2}


class OrderKey(unittest.TestCase):
    def setUp(self):
        self.con = put(db.migrate(db.connect()), XT(3), "1500")
        self.addCleanup(self.con.close)
        self.ts = 1_700_600_000

    def send(self, ev, ref, by="Head"):
        self.ts += 60
        return ledger.submit(self.con, {"ticket": "1500", "event": json.loads(json.dumps(ev)), "signed_by": by, "order_ref": ref, "ts": self.ts}, XE)

    def n(self, table):
        return self.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_q61_a_different_op_under_a_used_order_is_refused_aloud_and_listed(self):
        first = self.send(HOLD, "h")
        self.assertEqual(first["status"], "accepted")
        events, rejected = self.n("events"), self.n("rejected")
        got = self.send({"kind": "HEADER_EDITED"}, "h")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("already used by HOLD", got["reason"])                    # names the op that holds the order
        self.assertIn("HEADER_EDITED is another op", got["reason"])
        self.assertIn("'h'", got["reason"])
        self.assertEqual((self.n("events"), self.n("rejected")), (events, rejected + 1))
        row = self.con.execute("SELECT reason, ticket, signed_by, payload FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()
        self.assertEqual((row["ticket"], row["signed_by"], row["reason"]), ("1500", "Head", got["reason"]))
        self.assertEqual(json.loads(row["payload"])["event"], {"kind": "HEADER_EDITED"})      # listed whole: what was refused can be read

    def test_q61_finding_3_a_red_under_the_order_of_a_green_does_not_vanish(self):
        green = {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1}
        self.assertEqual(self.send(green, "run-555", "CI")["status"], "accepted")
        rejected = self.n("rejected")
        red = {"kind": "CHECK_RED", "name": REQ[0], "head": H1}
        got = self.send(red, "run-555", "CI")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("already used by CHECK_GREEN", got["reason"])
        self.assertEqual(self.n("rejected"), rejected + 1)
        again = self.send(red, "run-556", "CI")                                 # under its own order it is the machine that answers
        self.assertNotEqual(again["status"], "duplicate")
        self.assertNotIn("already used", again.get("reason", ""))

    def test_q62_the_same_op_with_other_content_is_refused_aloud(self):
        self.assertEqual(self.send(HOLD, "h")["status"], "accepted")
        rejected = self.n("rejected")
        got = self.send({"kind": "HOLD", "reason": "another reason"}, "h")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("already used by HOLD", got["reason"])
        self.assertIn("the same op with other content", got["reason"])
        self.assertEqual(self.n("rejected"), rejected + 1)

    def test_q62_duplicate_only_for_the_same_op_and_content(self):
        first = self.send(HOLD, "h")
        self.assertEqual(self.send(HOLD, "h"), {"status": "duplicate", "seq": first["seq"]})
        self.assertEqual(self.send(dict(reason="r", kind="HOLD"), "h"), {"status": "duplicate", "seq": first["seq"]})      # the order of the keys is no content
        self.assertEqual(self.n("rejected"), 0)

    def test_q62_a_refused_action_retried_after_another_took_its_order_is_not_duplicate(self):
        """The sender was never told it happened: A refused (not on record), B takes the order, A retried: refused, not 'duplicate'."""
        self.assertEqual(self.send(HOLD, "h")["status"], "accepted")
        self.assertEqual(self.send(HOLD, "h2")["status"], "rejected")           # on hold already: the machine refuses
        self.assertEqual(self.send({"kind": "HEADER_EDITED"}, "h2")["status"], "accepted")      # another action takes h2
        got = self.send(HOLD, "h2")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("already used by HEADER_EDITED", got["reason"])

    def test_the_refusal_writes_no_event_and_the_row_rebuilds_to_itself(self):
        self.assertEqual(self.send(HOLD, "h")["status"], "accepted")
        was = [tuple(r) for r in self.con.execute("SELECT * FROM events ORDER BY seq")]
        row = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        self.assertEqual(self.send({"kind": "HEADER_EDITED"}, "h")["status"], "rejected")
        self.assertEqual(([tuple(r) for r in self.con.execute("SELECT * FROM events ORDER BY seq")], [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]), (was, row))
        self.assertFalse(self.con.in_transaction)
        before, after = ledger.rebuild(self.con, XE)
        self.assertEqual(before, after)

    def test_the_order_of_another_ticket_is_free(self):
        self.assertEqual(self.send(HOLD, "h")["status"], "accepted")
        other = put(self.con, XT(3), "1501")
        self.assertEqual(ledger.submit(other, {"ticket": "1501", "event": {"kind": "HEADER_EDITED"}, "signed_by": "FDE", "order_ref": "h", "ts": self.ts + 5}, XE)["status"], "accepted")

    def test_q41_the_same_event_under_a_new_order_is_still_the_machines_word(self):
        self.assertEqual(self.send(HOLD, "h")["status"], "accepted")
        got = self.send(HOLD, "h-new")
        self.assertEqual(got["status"], "rejected")
        self.assertNotIn("already used", got["reason"])                         # the machine's refusal (on hold already), not the key's


class TheSameImportAgain(unittest.TestCase):
    """An import order names the row and the hash of the row as read (importer.py, its head): the same copy again is the same import, wherever the copy lies now.
    (A pin: 'duplicate' on the base too, which said it of anything; it is the importer's _as_recorded that keeps it under the key of Q62.)"""

    def setUp(self):
        self.con = db.migrate(db.connect())
        self.addCleanup(self.con.close)

    def imp(self, source, n):
        return importer.import_rows(self.con, [dict(ROW)], source, 1_700_000_000 + n, XE, append=True)

    def test_the_same_copy_from_another_folder_is_a_duplicate_and_nothing_is_refused(self):
        out = self.imp("../data/c.json", 1)
        self.assertEqual((out["imported"], out["duplicate"], out["rejected"]), (1, 0, []))
        was = [[tuple(r) for r in self.con.execute(f"SELECT * FROM {t}")] for t in ("events", "tickets", "rejected")]
        out = self.imp("/another/folder/c.json", 2)
        self.assertEqual((out["imported"], out["duplicate"], out["rejected"]), (0, 1, []))
        self.assertEqual([[tuple(r) for r in self.con.execute(f"SELECT * FROM {t}")] for t in ("events", "tickets", "rejected")], was)

    def test_another_event_under_an_import_order_is_refused_aloud(self):
        self.imp("c.json", 1)
        ref = self.con.execute("SELECT order_ref FROM events WHERE json_extract(event, '$.kind') = 'MIGRATED'").fetchone()[0]
        got = ledger.submit(self.con, {"ticket": "9", "event": {"kind": "HEADER_EDITED"}, "signed_by": "Head", "order_ref": ref, "ts": 1_700_000_100}, XE)
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("already used by MIGRATED", got["reason"])


if __name__ == "__main__":
    unittest.main()
