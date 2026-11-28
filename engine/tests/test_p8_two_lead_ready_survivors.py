"""P8-17 / P8-18: five tests for the survivors the reviewer's mutation sweep found in engine/release/cut_ready.py (tests only, nothing existing touched).
LIMIT: plain-data snapshots and a scratch ledger written through the real ledger gateway."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from tests import test_p8_two_lead_ready as base

SHA, cut_ready, gate, says = base.SHA, base.cut_ready, base.gate, base.says


class Survivors(unittest.TestCase):
    def test_three_distinct_ready_leads_let_the_cut_go_on(self):               # mutant: len(ready_leads) < 2 -> != 2
        g = gate(ready=[says("lead-a"), says("lead-b"), says("lead-c")])
        self.assertTrue(g["ok"], g)
        self.assertEqual(g["ready_leads"], ["lead-a", "lead-b", "lead-c"])

    def test_lead_names_differing_by_an_inner_space_are_two_leads_only_case_and_edge_spaces_are_folded(self):    # mutant: .replace(' ', '') added to the name
        g = gate(ready=[says("ann lee"), says("annlee")])
        self.assertTrue(g["ok"], g)
        self.assertEqual(g["ready_leads"], ["ann lee", "annlee"])
        g = gate(ready=[says("Ann Lee"), says(" ann lee ")])                   # case and edge spaces only: one lead
        self.assertFalse(g["ok"], g)
        self.assertEqual(g["ready_leads"], ["ann lee"])

    def test_a_ready_on_an_upper_case_copy_of_the_sha_does_not_count_the_sha_is_compared_exactly(self):          # mutant: .lower() added on one or both sides of the sha compare
        g = gate(ready=[says("lead-a"), says("lead-b", sha=SHA.upper())])
        self.assertFalse(g["ok"], g)
        self.assertEqual(g["ready_leads"], ["lead-a"])
        both_upper = [says("lead-a", sha=SHA.upper()), says("lead-b", sha=SHA.upper())]
        self.assertFalse(cut_ready.gate({"ready": both_upper, "epics": []}, SHA)["ok"])
        self.assertFalse(cut_ready.gate({"ready": [says("lead-a"), says("lead-b")], "epics": []}, SHA.upper())["ok"])


class SurvivorsLedger(unittest.TestCase):
    write = base.FromTheLedger.write

    def test_a_shadow_with_more_epics_than_the_live_list_is_allowed_and_a_live_epic_the_shadow_lacks_refuses(self):    # mutant: live_keys <= set(last) -> ==
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l.db")
            self.write(p, [("EPIC_SPLIT", {"epic": str(i), "title": "Epic - 2 Features x", "parts": ["1", "2"]}, str(i)) for i in (1, 2, 3)])
            self.assertEqual(len(cut_ready.epics_from_ledger(p, [], live_epics=["1"])), 3)            # strict subset (shadow has more): allowed
            self.assertEqual(len(cut_ready.epics_from_ledger(p, [], live_epics=["1", "2", "3"])), 3)   # equal: allowed
            with self.assertRaises(cut_ready.EpicsNotChecked):
                cut_ready.epics_from_ledger(p, [], live_epics=["1", "9"])

    def test_both_readers_open_the_ledger_mode_ro_and_a_write_through_that_connection_fails(self):    # mutant: mode=ro -> mode=rw (lines 106 and 132)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l.db")
            self.write(p, [("CUT_READY", says("lead-a")), ("EPIC_SPLIT", {"epic": "1", "title": "Epic - 2 Features x", "parts": ["1", "2"]}, "1")])
            real = sqlite3.connect
            for call in (lambda: cut_ready.ready_from_ledger(p), lambda: cut_ready.epics_from_ledger(p, [])):
                seen = {"uris": [], "write": []}

                class Probe:
                    def __init__(self, con):
                        self.con = con

                    def execute(self, *a):
                        try:
                            self.con.execute("CREATE TABLE zz (x)")
                            seen["write"].append("written")
                        except sqlite3.OperationalError as e:
                            seen["write"].append(str(e))
                        return self.con.execute(*a)

                    def close(self):
                        self.con.close()

                def spy(target, *a, **kw):
                    seen["uris"].append(target)
                    return Probe(real(target, *a, **kw))
                with mock.patch.object(cut_ready.sqlite3, "connect", spy):
                    call()
                self.assertEqual(len(seen["uris"]), 1)
                self.assertIn("mode=ro", seen["uris"][0])
                self.assertEqual(len(seen["write"]), 1)
                self.assertIn("readonly", seen["write"][0], seen)
            con = real(p)
            self.assertEqual(con.execute("SELECT count(*) FROM sqlite_master WHERE name = 'zz'").fetchone()[0], 0)
            con.close()


if __name__ == "__main__":
    unittest.main()
