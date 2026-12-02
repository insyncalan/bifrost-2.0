"""Row 1960: the queued Team order (builder_assign_tick --outbox FILE) is sent to the board by board_tick --send. A fake KV, a fake items file, a fake client, a temp outbox file; nothing real is opened or sent."""
import os
import re
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import test_g11_board_tick as bt  # noqa: E402
from bifrost import board_extra, notifier  # noqa: E402

TEAM_FIELD = 777
TEAM_OPTIONS = dict(bt.OPTIONS, team={"alpha": "TOPT_A"})
ROOT = Path(__file__).resolve().parents[2]


class Team(bt.Base):
    def queue(self, *pairs):
        path = os.path.join(self.sd, "team-outbox.sqlite")
        con = notifier.open_outbox(path)
        for ticket, builder in pairs:
            board_extra.queue_team(con, ticket, builder, 1)
        con.close()
        return path

    def team_send(self, path, field=TEAM_FIELD):
        extra = ["--send", "--status-field", str(bt.FIELD), "--team-outbox", path]
        if field is not None:
            extra += ["--team-field", str(field)]
        return self.run_it(extra)

    def setup_one(self):
        self.setup({"1": bt.row(3)}, [bt.item(1, "3 QA")], options=TEAM_OPTIONS)

    def test_a_queued_team_order_is_sent_once(self):
        self.setup_one()
        path = self.queue(("1", "alpha"), ("1", "alpha"))
        rc, out = self.team_send(path)
        self.assertEqual(rc, 0, out)
        self.assertEqual([(c[0], c[1], c[2]) for c in self.client.calls],
                         [("project.field.set", {"project": 3, "item_id": "PVTI_1", "field_id": TEAM_FIELD, "value": "TOPT_A"}, "BOARD_SET:1:team:alpha")])
        rc, out = self.team_send(path)      # the next run: the order is already sent
        self.assertEqual((rc, len(self.client.calls)), (0, 1), out)
        # dry (no --send): nothing is sent for a new order
        path2 = self.queue(("1", "alpha"))
        rc, out = self.run_it(["--team-outbox", path2])
        self.assertEqual((rc, len(self.client.calls)), (0, 1), out)

    def test_a_missing_team_id_is_refused_with_its_reason(self):
        self.setup_one()
        path = self.queue(("1", "alpha"))
        rc, out = self.team_send(path, field=None)
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("no field id for team", out)
        self.setup({"1": bt.row(3)}, [bt.item(1, "3 QA")], options=TEAM_OPTIONS)
        path = self.queue(("1", "ghost"))
        rc, out = self.team_send(path)
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("no option id for team ghost", out)

    def test_no_team_id_is_hard_coded(self):
        for rel in ("tools/board_tick.py", "engine/bifrost/board_tick.py"):
            src = (ROOT / rel).read_text()
            self.assertEqual(re.findall(r"\b\d{6,}\b|PVT[A-Z]*_\w+", src), [], rel)
        self.setup_one()
        path = self.queue(("1", "alpha"))
        rc, out = self.team_send(path, field=888)
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.client.calls[0][1]["field_id"], self.client.calls[0][1]["value"]), (888, "TOPT_A"))


if __name__ == "__main__":
    unittest.main()
