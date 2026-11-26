"""26-11 (Lang, surv-ledger on 6b2bbf9): two places of bifrost/ledger.py that read rows in order and whose ORDER BY no test noticed (gap mutants 134, 142). SQLite promises no order
for a SELECT without ORDER BY; PRAGMA reverse_unordered_selects is SQLite's own check for code that leans on one: it turns every such read round. With it on, the ledger must
do what it does without it. Asked of the ledger (unchanged): a refusal of a closed row lands only at the opening that ends that close (test_f18_25_11 LIMIT: a row reopened by older
code is not looked at again), and the amendments refused while the row was closed are kept in the order they were told (M20257, test_gaps_led_25_11)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from test_gaps_led_25_11 import EDIT, REOPEN, SAYS, kinds, put, raw  # noqa: E402


def turned(t, on):
    """Every read without ORDER BY comes back in the other order."""
    t.con.execute(f"PRAGMA reverse_unordered_selects = {'ON' if on else 'OFF'}")
    return t


class ReadInOrder(unittest.TestCase):
    def test_a_refusal_of_an_earlier_close_does_not_land_at_a_later_opening(self):
        """134: the opening before this close is the LAST opening of the log, also when SQLite would hand the events back newest first."""
        for on in (False, True):
            t = L(6)
            raw(t, "Head", dict(CLOSE))
            raw(t, "Head", dict(REOPEN))                                     # opening a
            raw(t, "Head", dict(CLOSE))
            self.assertEqual(t.do("FDE", dict(EDIT)), SAYS)                  # refused in the close that b ends
            raw(t, "Head", dict(REOPEN))                                     # opening b, by older code: nothing landed
            raw(t, "Head", dict(CLOSE))
            turned(t, on)
            self.assertIsNone(t.do("Head", dict(REOPEN)))                    # opening c: only what came after b lands
            self.assertEqual((kinds(t)[-1], t.s["body_hash"]), ("REOPEN", "v1"), on)

    def test_the_amendments_are_kept_in_the_order_they_were_told(self):
        """142: the refusals are read in the order they were written, also when SQLite would hand them back newest first."""
        for on in (False, True):
            t = turned(L(6), on)
            t.do("Head", dict(CLOSE))
            for h in ("v2", "v3"):
                put(t, "FDE", {"kind": "AMENDMENT_APPROVED", "hash": h, "actor": "fde-5"}, h)
            put(t, "Head", dict(REOPEN), "r")
            self.assertEqual(t.s["flags"]["amendment_refused"], ["v2", "v3"], on)


if __name__ == "__main__":
    unittest.main()
