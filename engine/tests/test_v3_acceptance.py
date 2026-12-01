"""V3 acceptance piece (a): the judge. Each test names its Done-when (DW) from the row text."""
import unittest

from bifrost import board_queue, v3_acceptance as v

T = "T9"


def led(path=(0, 1, 2, 3, 4, 5, 6), over=None):
    over = over or {}
    out = []
    for i, st in enumerate(path):
        e = {"ticket": T, "seq": i + 1, "kind": "X", "stage": st, "source": "gh", "role": "Builder", "result": None}
        out.append(dict(e, **over.get(i, {})) if isinstance(over.get(i), dict) else e)
    return out


def brd(path=(0, 1, 2, 3, 4, 5, 6)):
    return [{"ticket": T, "kind": "BOARD_SET", "idem_key": "BOARD_SET:%s:status:seq%d" % (T, i + 1),
             "payload": {"field": "status", "value": board_queue.status_text(st, None)}} for i, st in enumerate(path)]


def note(status="sent", lead="LeadA", t=T):
    return {"ticket": t, "kind": "NOTIFY", "status": status, "payload": {"lead": lead, "reason": "r", "deadline": "d"}}


def run(l=None, b=None, n=(), m=(), **kw):
    return v.check(T, led() if l is None else l, brd() if b is None else b, list(n), list(m), read_at=5, **kw)


class Pass(unittest.TestCase):
    def test_full_run_passes(self):
        r = run()
        self.assertEqual(r["verdict"], "PASS", r["why"])
        self.assertEqual(len(r["moves"]), 6)
        self.assertTrue(all(m["in_ledger"] and m["in_board"] for m in r["moves"]))
        self.assertEqual(r["failure_notified"], "no failure")
        self.assertEqual(r["read_at"], 5)

    def test_other_ticket_rows_are_ignored(self):
        r = run(l=led() + [{"ticket": "OTHER", "seq": 1, "stage": 2, "source": "back-move"}], m=[{"ticket": "OTHER"}])
        self.assertEqual(r["verdict"], "PASS")


class Moves(unittest.TestCase):
    def test_missing_ledger_move_fails(self):          # DW: every move in the ledger
        r = run(l=led((0, 1, 2, 4, 5, 6)))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn(False, [m["in_ledger"] for m in r["moves"]])

    def test_missing_board_order_fails(self):          # DW: every move on the board
        r = run(b=[x for x in brd() if not x["idem_key"].endswith("seq4")])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual([m["to"] for m in r["moves"] if m["in_board"] is False], [3])

    def test_wrong_board_text_fails(self):
        b = brd()
        b[2]["payload"]["value"] = board_queue.status_text(5, None)
        self.assertEqual(run(b=b)["verdict"], "FAIL")

    def test_json_string_payload_is_read(self):
        b = brd()
        import json
        for x in b:
            x["payload"] = json.dumps(x["payload"])
        self.assertEqual(run(b=b)["verdict"], "PASS")

    def test_not_starting_at_backlog_fails(self):
        self.assertEqual(run(l=led((1, 2, 3, 4, 5, 6)))["verdict"], "FAIL")

    def test_backward_move_fails(self):
        self.assertEqual(run(l=led((0, 1, 2, 3, 2, 3, 4, 5, 6)), b=brd((0, 1, 2, 3, 2, 3, 4, 5, 6)))["verdict"], "FAIL")

    def test_rework_substate_is_not_a_move(self):
        self.assertEqual(run(l=led((0, 1, 2, 3, 4, 4, 5, 6)), b=brd((0, 1, 2, 3, 4, 4, 5, 6)))["verdict"], "PASS")

    def test_run_that_stops_short_fails(self):
        r = run(l=led((0, 1, 2, 3)))
        self.assertEqual(r["verdict"], "FAIL")


class People(unittest.TestCase):
    def test_person_message_fails(self):               # DW: no person message touched it
        r = run(m=[{"ticket": T, "text": "go"}])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(len(r["person_messages"]), 1)

    def test_hand_move_fails(self):
        r = run(l=led(over={3: {"source": "back-move"}}))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(r["person_messages"][0]["seq"], 4)

    def test_person_role_fails(self):
        self.assertEqual(run(l=led(over={1: {"role": "Alan"}}))["verdict"], "FAIL")


class Failure(unittest.TestCase):
    L = led(over={2: {"result": "fail"}})

    def test_failure_with_notifier_event_passes(self):  # DW: failure matched by a notifier event to the lead
        r = run(l=self.L, n=[note()])
        self.assertEqual((r["verdict"], r["failure_notified"]), ("PASS", "yes"))

    def test_failure_without_notifier_event_fails(self):
        r = run(l=self.L, n=[note(t="OTHER")])
        self.assertEqual((r["verdict"], r["failure_notified"]), ("FAIL", "no"))

    def test_pending_or_leadless_notice_is_not_a_notice(self):
        self.assertEqual(run(l=self.L, n=[note("pending")])["verdict"], "FAIL")
        self.assertEqual(run(l=self.L, n=[note(lead=" ")])["verdict"], "FAIL")

    def test_notified_twice_fails(self):
        self.assertEqual(run(l=self.L, n=[note(), note(lead="LeadB")])["verdict"], "FAIL")

    def test_notifier_not_read_is_not_checked(self):
        r = v.check(T, self.L, brd(), None, [])
        self.assertEqual((r["verdict"], r["failure_notified"]), ("NOT CHECKED", "NOT CHECKED"))


class NotChecked(unittest.TestCase):                    # DW: an unread fact is NOT CHECKED, never PASS
    def test_each_unread_fact(self):
        for args in ((None, brd(), [], []), (led(), None, [], []), (led(), brd(), [], None)):
            r = v.check(T, *args)
            self.assertEqual(r["verdict"], "NOT CHECKED", r)
            self.assertTrue(any(w.startswith("NOT CHECKED") for w in r["why"]))

    def test_board_not_read_moves_are_none(self):
        r = v.check(T, led(), None, [], [])
        self.assertTrue(all(m["in_board"] is None for m in r["moves"]))

    def test_ledger_not_read_failure_is_not_checked(self):
        self.assertEqual(v.check(T, None, brd(), [], [])["failure_notified"], "NOT CHECKED")

    def test_fail_beats_not_checked(self):
        self.assertEqual(v.check(T, led((0, 1)), None, [], [])["verdict"], "FAIL")

    def test_seq_missing_is_not_checked(self):
        l = led()
        del l[2]["seq"]
        self.assertEqual(v.check(T, l, brd(), [], [])["verdict"], "NOT CHECKED")


class WrongType(unittest.TestCase):                     # a wrong-typed input is NOT CHECKED, never PASS or FAIL
    def _nc(self, r, word):
        self.assertEqual(r["verdict"], "NOT CHECKED", r)
        self.assertTrue(any(w.startswith("NOT CHECKED") and word in w for w in r["why"]), r["why"])

    def test_ledger_wrong_types(self):
        for bad in ("abc", {"a": 1}, 5, True):
            self._nc(v.check(T, bad, brd(), [], []), "ledger events are not a list")

    def test_board_wrong_types(self):
        for bad in ("abc", {"a": 1}, 5):
            self._nc(v.check(T, led(), bad, [], []), "board rows are not a list")

    def test_notifier_wrong_types(self):
        for bad in ("abc", {"a": 1}, 5):
            self._nc(v.check(T, led(), brd(), bad, []), "notifier events are not a list")

    def test_notifier_wrong_type_with_failure(self):
        r = v.check(T, led(over={2: {"result": "fail"}}), brd(), "abc", [])
        self._nc(r, "notifier events are not a list")
        self.assertEqual(r["failure_notified"], "NOT CHECKED")

    def test_messages_wrong_types(self):
        for bad in ("abc", {"a": 1}, 5):
            self._nc(v.check(T, led(), brd(), [], bad), "messages are not a list")

    def test_items_not_dicts(self):
        self._nc(v.check(T, ["x"], brd(), [], []), "ledger events have an item that is not a dict")
        self._nc(v.check(T, led(), [1], [], []), "board rows have an item that is not a dict")
        self._nc(v.check(T, led(), brd(), ["x"], []), "notifier events have an item that is not a dict")
        self._nc(v.check(T, led(), brd(), [], ["x"]), "messages have an item that is not a dict")

    def test_wrong_type_is_not_also_not_read(self):
        r = v.check(T, "abc", brd(), [], [])
        self.assertFalse(any("not read" in w for w in r["why"]), r["why"])

    def test_wrong_type_does_not_hide_a_fail(self):
        self.assertEqual(v.check(T, led((0, 1)), "abc", [], [])["verdict"], "FAIL")

    def test_stage_not_a_whole_number_is_not_checked(self):
        r = v.check(T, led(over={3: {"stage": "3"}}), brd(), [], [])
        self.assertNotEqual(r["verdict"], "PASS")
        self.assertIn("NOT CHECKED: a ledger event has a stage that is not a whole number", r["why"])


class Order(unittest.TestCase):
    def _fails(self, r):
        return [w for w in r["why"] if w.startswith("FAIL")]

    def test_first_event_not_stage_0_is_its_own_failure(self):    # only reason: the first-stage line
        p = (None, 0, 1, 2, 3, 4, 5, 6)             # every move 0->1..5->6 is present and on the board
        r = v.check(T, led(p), brd(p), [], [])
        self.assertEqual(self._fails(r), ["FAIL: the first ledger event is at stage None, not 0 (Backlog)"])
        self.assertEqual(r["verdict"], "FAIL")

    def test_path_starting_at_stage_1_names_the_first_event(self):
        r = run(l=led((1, 2, 3, 4, 5, 6)))
        self.assertIn("FAIL: the first ledger event is at stage 1, not 0 (Backlog)", r["why"])

    def test_skip_then_back(self):                       # 0,1,3,2,3,4,5,6
        r = run(l=led((0, 1, 3, 2, 3, 4, 5, 6)), b=brd((0, 1, 3, 2, 3, 4, 5, 6)))
        self.assertEqual(r["verdict"], "FAIL")
        # today: 1->3 and 3->2 fail; the later 2->3 is accepted as the first entry into 3 from 2; 1->2 is then missing from the ledger
        self.assertEqual(self._fails(r), ["FAIL: a move 1 -> 3 is not the next stage", "FAIL: a move 3 -> 2 is not the next stage",
                                          "FAIL: move 1 -> 2 is not in the ledger"])

    def test_repeat_stage_is_not_a_move_but_skip_is(self):      # 0,2,2,3 ...: 0->2 is a skip, 2->2 is not a move
        r = run(l=led((0, 2, 2, 3, 4, 5, 6)), b=brd((0, 2, 2, 3, 4, 5, 6)))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(self._fails(r), ["FAIL: a move 0 -> 2 is not the next stage", "FAIL: move 0 -> 1 is not in the ledger",
                                          "FAIL: move 1 -> 2 is not in the ledger"])

    def test_reentering_a_stage_is_each_time_a_failure(self):   # 0,1,2,1,2,3,4,5,6: 2->1 and the second 1->2 both fail
        r = run(l=led((0, 1, 2, 1, 2, 3, 4, 5, 6)), b=brd((0, 1, 2, 1, 2, 3, 4, 5, 6)))
        self.assertEqual([w for w in r["why"] if "not the next stage" in w],
                         ["FAIL: a move 2 -> 1 is not the next stage", "FAIL: a move 1 -> 2 is not the next stage"])
        self.assertEqual([(m["from"], m["to"]) for m in r["moves"][:2]], [(2, 1), (1, 2)])      # the two extra (failing) moves come first
        self.assertEqual(self._fails(r), [w for w in r["why"] if "not the next stage" in w])
        # the real 1 -> 2 move is the FIRST entry (seq 3), the board is checked against that seq
        real = [m for m in r["moves"] if m["from"] == 1 and m["to"] == 2][0]
        self.assertTrue(real["in_board"])


class Stage(unittest.TestCase):
    def test_stage_above_6_fails(self):
        r = run(l=led((0, 1, 2, 3, 4, 5, 6, 7)), b=brd((0, 1, 2, 3, 4, 5, 6, 7)))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("FAIL: stage 7 is outside 0..6", r["why"])

    def test_stage_below_0_fails(self):
        r = run(l=led((0, 1, 2, 3, 4, 5, 6, -1)))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("FAIL: stage -1 is outside 0..6", r["why"])


class Lead(unittest.TestCase):
    L = led(over={2: {"result": "fail"}})

    def test_blank_leads_are_not_a_lead(self):
        for lead in ("", " ", "0", False, 0, None):
            r = run(l=self.L, n=[note(lead=lead)])
            self.assertEqual((r["verdict"], r["failure_notified"]), ("FAIL", "no"), lead)


class UnreadOne(unittest.TestCase):                     # the loop test split, one test per unread fact
    def _nc(self, *args):
        r = v.check(T, *args)
        self.assertEqual(r["verdict"], "NOT CHECKED", r)
        self.assertTrue(any(w.startswith("NOT CHECKED") for w in r["why"]))

    def test_unread_ledger(self):
        self._nc(None, brd(), [], [])

    def test_unread_board(self):
        self._nc(led(), None, [], [])

    def test_unread_messages(self):
        self._nc(led(), brd(), [], None)


if __name__ == "__main__":
    unittest.main()
