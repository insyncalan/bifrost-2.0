"""P0 piece 2 (AP3, AP4): the Team field and the Released status value. Fakes only: no live board."""
import unittest

from bifrost import board_extra, board_writer
from tests.p0_helpers import FIELDS, ITEMS, OPTS, Fake, Notifier, mem, move, orders


class Team(unittest.TestCase):
    def test_a_builder_sets_the_team_field(self):
        con = mem()
        move(con, "T1", 0)
        self.assertTrue(board_extra.queue_team(con, "T1", "Stark", 5))
        self.assertFalse(board_extra.queue_team(con, "T1", "Stark", 6))      # the same assignment twice is one order
        self.assertEqual([o for _, o, _ in orders(con)][-1], {"field": "team", "value": "Stark"})
        fake = Fake()
        board_writer.send_pending(con, 7, fake, ITEMS, FIELDS, options=OPTS)
        self.assertEqual(fake.board["PVTI_1"][FIELDS["team"]], "tm_stark")

    def test_an_empty_builder_or_unknown_team_option_is_refused_with_its_reason(self):
        con = mem()
        move(con, "T1", 0)
        self.assertFalse(board_extra.queue_team(con, "T1", "  ", 5))
        board_extra.queue_team(con, "T1", "Nobody", 5)
        note = Notifier()
        board_writer.send_pending(con, 7, Fake(), ITEMS, FIELDS, options=OPTS, notifier=note)
        self.assertEqual(note.msgs, [("T1", "no option id for team Nobody")])


class Released(unittest.TestCase):
    def test_released_is_a_status_value(self):
        con = mem()
        for n in range(7):
            move(con, "T1", n)
        self.assertEqual(orders(con)[-1][1], {"field": "status", "value": "6 Released"})
        fake = Fake()
        board_writer.send_pending(con, 9, fake, ITEMS, FIELDS, options=OPTS)
        self.assertEqual(fake.board["PVTI_1"][FIELDS["status"]], "o6")
        self.assertEqual(board_extra.missing_status_options(OPTS["status"]), [])
        self.assertEqual(board_extra.missing_status_options({k: v for k, v in OPTS["status"].items() if k != "6 Released"}), ["6 Released"])


if __name__ == "__main__":
    unittest.main()
