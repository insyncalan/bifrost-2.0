"""26-11, Lang: two read-API facts of plan box 8.1 that no test pinned at 6a3ee89 / 14777f2
(leads/Lang-tick-8.1-6a3ee89-26-11.md table rows 2 and 4; leads/Lang-tick-skeptic3-6a3ee89-26-11.md "8.1: NO holds").

Box (docs/bifrost-2.0-build-plan-24-11.md:152): "Read API: current state, history, rejected, stuck, pinned, per-gate counts."

P2c: history() gives, for each event, WHO signed it (signed_by) as stored in the events table, not the order_ref.
     readapi.py:166-170 (docstring :167 "who signed it, the order that caused it"). Mutant P2c (signed_by := r["order_ref"])
     survived the 36 readapi files (675 tests): test_readapi_8_1.py:76 checks only that both are truthy.
P4b: stuck() lists super alerts before plain alerts ("worst first", readapi.py:179 docstring, sort key :181), and within one level
     the row stuck longest (smallest since) first. Mutant P4b (key `!= "super"` -> `== "super"`, alerts first) survived the 675:
     test_readapi_8_1.py:87 checks only the set of levels.
     The test does not rest on the stuck hours (scheduler.py:11: the 4 h checks are ruling 3.5, Wanda 26-11 09:53, PROVISIONAL): it
     sweeps hour by hour until one super and two alerts are open at the same time, whatever the hours are.
     The order "super before alert" rests on the readapi.py docstring only; no ruling names the order of the stuck list.

Own scratch database in a temp dir; the shared engine XE is never closed. BUILD = $BIFROST_BUILD or the folder above tests/.
Expected on 14777f2: all green."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(BUILD))
sys.path.insert(0, str(BUILD / "tests"))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
LATE = 5 * H                    # the second row enters its stage this much later than the first


def submit_log(con, ticket, t, shift=0, tag="o"):
    for i, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{tag}{ticket}-{i}", "ts": ts + shift}, XE)
        assert r["status"] == "accepted", r


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "h.db")
        cls.con = db.migrate(db.connect(cls.path))
        cls.t = XT(5)
        submit_log(cls.con, "4001", cls.t)
        cls.ro = readapi.open_readonly(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.ro.close()
        cls.con.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_p2c_history_gives_the_signer_of_each_event_not_its_order(self):
        h = readapi.history(self.ro, "4001")
        self.assertEqual(len(h), len(self.t.log))
        self.assertEqual([e["signed_by"] for e in h], [by for by, _, _ in self.t.log])
        self.assertEqual([e["order_ref"] for e in h], [f"o4001-{i}" for i in range(len(self.t.log))])
        stored = [tuple(r) for r in self.con.execute("SELECT signed_by, order_ref FROM events WHERE ticket='4001' ORDER BY seq")]
        self.assertEqual([(e["signed_by"], e["order_ref"]) for e in h], stored)
        self.assertTrue(all(e["signed_by"] != e["order_ref"] for e in h))


class StuckOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "s.db")
        cls.con = db.migrate(db.connect(cls.path))
        submit_log(cls.con, "4101", XT(4))                                # enters its stage first
        submit_log(cls.con, "4102", XT(4), shift=LATE)                    # the same stage, LATE seconds later
        submit_log(cls.con, "4103", XT(4), shift=LATE - 600)              # and one more, ten minutes before 4102 (since order is not ticket order)
        since = json.loads(cls.con.execute("SELECT snapshot FROM tickets WHERE ticket='4101'").fetchone()[0])["context"]["stage_since"]
        cls.mixed = None
        for h in range(1, 49):                                            # hour by hour until one super and two alerts are open together
            scheduler.run_once(cls.con, since + h * H, XE)
            levels = [r["stuck"] for r in readapi.stuck(cls.con)]
            if levels.count("super") == 1 and levels.count("alert") == 2:
                cls.mixed = h
                break
        cls.ro = readapi.open_readonly(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.ro.close()
        cls.con.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_p4b_stuck_lists_super_first_then_alert_oldest_first(self):
        self.assertIsNotNone(self.mixed, "no sweep hour had one super and two alerts open together")
        s = readapi.stuck(self.ro)
        self.assertEqual([r["stuck"] for r in s], ["super", "alert", "alert"])
        self.assertEqual([r["ticket"] for r in s], ["4101", "4103", "4102"])
        levels = [r["stuck"] for r in s]
        self.assertEqual(levels, sorted(levels, key=lambda v: v != "super"), "every super comes before every alert")
        alerts = [r["since"] for r in s if r["stuck"] == "alert"]
        self.assertEqual(alerts, sorted(alerts), "within a level the oldest stay first")


if __name__ == "__main__":
    unittest.main()
