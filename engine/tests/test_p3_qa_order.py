"""P3 (row 1814, plan C7b): the order file for tools/qa_submit.py, made from the check lines of one ticket on its exact head. Shadow first (plan O8): nothing is written unless live is exactly True."""
import unittest

from bifrost import qa_order as q

H = "a" * 40
OLD = "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}


def ln(check, head=H, result="pass", run_id=1, at="2026-11-30T01:00:00+00:00", **more):
    return dict({"check": check, "ticket": "T1", "head": head, "result": result, "run_id": run_id, "finished_at": at}, **more)


ALL = [ln("test_honesty"), ln("scope"), ln("ci")]


class Order(unittest.TestCase):
    def test_the_order_holds_only_lines_of_the_current_head(self):
        r = q.build_order(1, H, NEED, ALL + [ln("ci", head=OLD, run_id=9)])
        self.assertEqual(set(r["order"]), {"ticket", "need", "lines"})
        self.assertEqual(r["order"]["ticket"], "1")
        self.assertEqual(r["order"]["need"], NEED)
        self.assertEqual(len(r["order"]["lines"]), 3)
        self.assertTrue(all(x["head"] == H for x in r["order"]["lines"]))

    def test_a_line_of_another_head_is_left_out_and_listed_stale(self):
        r = q.build_order("T1", H, NEED, ALL + [ln("ci", head=OLD, run_id=9)])
        self.assertEqual([x for x in r["order"]["lines"] if x["head"] != H], [])
        self.assertEqual(len(r["stale"]), 1)
        self.assertEqual((r["stale"][0]["check"], r["stale"][0]["head"], r["stale"][0]["run_id"]), ("ci", OLD, 9))

    def test_one_line_a_check_the_newest(self):
        lines = ALL + [ln("ci", result="fail", run_id=2, at="2026-11-30T02:00:00+00:00"), ln("ci", result="pass", run_id=3, at="2026-11-30T00:30:00+00:00"),
                       ln("scope", result="fail", run_id=5), ln("scope", result="pass", run_id=6)]       # same time: the later in the list
        r = q.build_order("T1", H, NEED, lines)
        got = {x["check"]: x for x in r["order"]["lines"]}
        self.assertEqual(len(r["order"]["lines"]), 3)
        self.assertEqual((got["ci"]["run_id"], got["ci"]["result"]), (2, "fail"))
        self.assertEqual(got["scope"]["run_id"], 6)

    def test_a_needed_check_with_no_line_is_owed_and_waiting(self):
        r = q.build_order("T1", H, dict(NEED, read=True), ALL[:2] + [ln("ci", head=OLD)])
        self.assertEqual(r["owed"], ["ci", "read"])
        self.assertEqual(r["result"], "waiting")
        self.assertNotEqual(q.build_order("T1", H, NEED, ALL)["result"], "waiting")
        self.assertEqual(q.build_order("T1", H, NEED, ALL)["owed"], [])

    def test_a_not_checked_line_stays_and_extra_files_are_kept(self):
        scope = ln("scope", extra_files=["x.py"], changed=["a.py"], run_id=7)
        r = q.build_order("T1", H, NEED, [ln("test_honesty", result="not checked"), scope, ln("ci")])
        got = {x["check"]: x for x in r["order"]["lines"]}
        self.assertEqual(got["test_honesty"]["result"], "not checked")
        self.assertEqual(got["scope"], scope)                          # copied whole
        self.assertEqual(r["result"], "waiting")                       # never a pass


class Need(unittest.TestCase):
    def test_a_need_that_lowers_what_blocks_every_ticket_is_refused(self):
        for bad in (dict(NEED, ci=False), dict(NEED, scope=None), {"test_honesty": True, "scope": True, "ci": True, "read": "yes", "by_eye": False},
                    {k: v for k, v in NEED.items() if k != "ci"}, None, []):
            with self.assertRaises(ValueError):
                q.build_order("T1", H, bad, ALL)
        self.assertIn("order", q.build_order("T1", H, dict(NEED, read=True, by_eye=True), ALL))


class Drive(unittest.TestCase):
    def test_shadow_writes_nothing_and_live_needs_a_writer(self):
        wrote = []

        def w(t, order):
            if t == "T2":
                raise OSError("disk")
            wrote.append((t, order))
        facts = lambda t: {"head": H, "need": NEED, "lines": ALL}
        shadow = q.drive_order(["T1"], facts, write=w)
        self.assertEqual((shadow["shadow"], shadow["writes"], wrote), (True, [], []))
        self.assertEqual(len(shadow["items"][0]["order"]["lines"]), 3)
        with self.assertRaises(q.DriverError):
            q.drive_order(["T1"], facts, live=True)
        self.assertEqual(q.drive_order(["T1"], facts, live="yes", write=w)["writes"], [])
        live = q.drive_order(["T1", "T2", "T3"], facts, live=True, write=w)
        self.assertEqual([t for t, _ in wrote], ["T1", "T3"])
        self.assertEqual(wrote[0][1]["ticket"], "T1")
        self.assertEqual([n["ticket"] for n in live["not_checked"]], ["T2"])
        self.assertEqual(live["writes"], ["T1", "T3"])
        wrote.clear()
        none = q.drive_order(["T1"], lambda t: {"head": H, "need": NEED, "lines": [ln("ci", head=OLD)]}, live=True, write=w)
        self.assertEqual((wrote, none["writes"]), ([], []))            # no line on the head: no file

    def test_unread_facts_are_not_checked_never_a_pass(self):
        facts = {"A": None, "B": {"need": NEED, "lines": ALL}, "C": {"head": H, "lines": ALL}, "D": {"head": H, "need": NEED}, "E": {"head": H, "need": NEED, "lines": "x"},
                 "F": {"head": H, "need": dict(NEED, ci=False), "lines": ALL}}
        out = q.drive_order(sorted(facts), lambda t: facts[t])
        self.assertEqual([i["result"] for i in out["items"]], ["not checked"] * 6)
        self.assertEqual((len(out["not_checked"]), out["writes"]), (6, []))

        def boom(t):
            raise RuntimeError("gh down")
        self.assertEqual(q.drive_order(["A"], boom)["items"][0]["result"], "not checked")


if __name__ == "__main__":
    unittest.main()
