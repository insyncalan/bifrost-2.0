"""P2-18a: view() lives in common.py (survives the xengine removal); the six consumers take it from there."""
import importlib
import unittest

from bifrost import common


class ViewHome(unittest.TestCase):
    def test_consumers_use_common_view(self):
        for name in ("cli", "importer", "ledger", "readapi", "replay", "scheduler"):
            with self.subTest(module=name):
                self.assertIs(importlib.import_module(f"bifrost.{name}").view, common.view)

    def test_xengine_reexport(self):
        from bifrost import xengine
        self.assertIs(xengine.view, common.view)


class ViewBehaviour(unittest.TestCase):
    def test_none_stays_none(self):
        self.assertIsNone(common.view(None))

    def test_a_persisted_snapshot_gives_its_context(self):
        c = {"stage": 2}
        self.assertIs(common.view({"context": c, "status": "x"}), c)

    def test_a_dict_with_context_but_no_status_is_returned_as_it_is(self):
        d = {"context": {"stage": 2}}
        self.assertIs(common.view(d), d)

    def test_a_plain_dict_is_returned_as_it_is(self):
        d = {"stage": 2}
        self.assertIs(common.view(d), d)

    def test_a_dict_with_status_but_no_context_is_returned_as_it_is(self):
        d = {"status": "x", "stage": 2}
        self.assertIs(common.view(d), d)
