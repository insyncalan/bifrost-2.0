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
