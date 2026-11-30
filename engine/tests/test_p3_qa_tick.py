"""P3 (row 1818, plan C7f): the QA tick, one pass that runs the five QA steps in order for every ticket at stage 3. Shadow first (plan O8)."""
import unittest

from bifrost import qa_tick as q

H = "a" * 40
B = "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n"
ADDED = ["tests/test_p3_x.py::test_one"]
AT = "2026-11-30T01:00:00+00:00"
LINES = [{"check": c, "ticket": "T1", "head": H, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]


def good(t="T1"):
    return {"start": {"repo": "/r", "head": H, "base": B, "verdict_heads": [], "facts_verdict": False},
            "named": {"body": BODY, "added": ADDED},
            "reads": {"head": H, "need": NEED, "reads": [], "oks": [], "author": "x"},
            "order": {"head": H, "need": NEED, "lines": LINES},
            "apply": {"head": H, "need": NEED, "lines": LINES}}


def tickets(**kw):
    return {k: {"stage": v} for k, v in kw.items()}


class Rec:
    def __init__(self):
        self.calls = []

    def steps(self):
        return {k: (lambda *a, _k=k: self.calls.append(_k)) for k in ("start", "named", "reads", "order", "apply")}


class Tick(unittest.TestCase):
    def test_the_five_steps_run_in_order_for_a_ticket_in_qa(self):
        r = Rec()
        rep = q.qa_tick(tickets(T1=3), lambda t: good(t), live=True, steps=r.steps())
        self.assertEqual(r.calls, ["start", "named", "order", "apply"])   # reads writes only when a line is made (none needed here)
        self.assertEqual([x["step"] for x in rep["items"][0]["results"]], ["start", "named", "reads", "order", "apply"])
        self.assertEqual(len(rep["items"][0]["results"]), 5)
        self.assertEqual(rep["started"], [("T1", H)])
        self.assertEqual(rep["applied"], ["T1"])

    def test_other_stages_are_not_looked_at(self):
        seen = []
        rep = q.qa_tick(tickets(T1=2, T2=4), lambda t: seen.append(t))
        self.assertEqual(seen, [])
        self.assertEqual(rep["items"], [])

    def test_a_not_checked_step_skips_its_dependants_only(self):
        def facts(t):
            f = good(t)
            if t == "T1":
                f["named"] = None
            return f
        r = Rec()
        rep = q.qa_tick(tickets(T1=3, T2=3), facts, live=True, steps=r.steps())
        it = {i["ticket"]: i for i in rep["items"]}
        res = {x["step"]: x for x in it["T1"]["results"]}
        self.assertEqual(res["named"]["result"], q.NC)
        self.assertEqual(res["order"]["result"], "skipped")
        self.assertEqual(res["apply"]["result"], "skipped")
        self.assertEqual(res["start"]["result"], "ok")
        self.assertIn("named", res["order"]["why"])
        self.assertEqual([s["ticket"] for s in rep["skipped"]], ["T1", "T1"])
        self.assertTrue(all(x["result"] != q.NC and x["result"] != "skipped" for x in it["T2"]["results"]))
        self.assertEqual(rep["applied"], ["T2"])

    def test_a_raising_callback_is_listed_and_the_rest_run(self):
        r = Rec()
        s = r.steps()

        def boom(*a):
            raise RuntimeError("disk full")
        s["named"] = boom
        rep = q.qa_tick(tickets(T1=3, T2=3), lambda t: good(t), live=True, steps=s)
        self.assertEqual([(n["ticket"], n["step"]) for n in rep["not_checked"]], [("T1", "named"), ("T2", "named")])
        self.assertIn("disk full", rep["not_checked"][0]["why"])
        self.assertEqual(rep["applied"], [])             # order and apply depend on named: skipped
        self.assertEqual(r.calls.count("start"), 2)

    def test_a_facts_error_is_not_checked_for_that_ticket_only(self):
        def facts(t):
            if t == "T1":
                raise OSError("gone")
            return good(t)
        rep = q.qa_tick(tickets(T1=3, T2=3), facts)
        self.assertEqual(rep["not_checked"][0]["ticket"], "T1")
        self.assertEqual(len(rep["items"]), 2)


class State(unittest.TestCase):
    def test_the_same_tick_twice_starts_and_applies_once(self):
        r = Rec()
        st = {}
        a = q.qa_tick(tickets(T1=3), lambda t: good(t), live=True, steps=r.steps(), state=st)
        b = q.qa_tick(tickets(T1=3), lambda t: good(t), live=True, steps=r.steps(), state=st)
        self.assertEqual(r.calls.count("start"), 1)
        self.assertEqual(r.calls.count("apply"), 1)
        self.assertEqual((len(a["started"]), len(a["applied"])), (1, 1))
        self.assertEqual((len(b["started"]), len(b["applied"])), (0, 0))
        self.assertTrue(st["start_done"] and st["apply_done"])


class Shadow(unittest.TestCase):
    def test_shadow_calls_nothing_and_live_names_each_missing_callback(self):
        r = Rec()
        rep = q.qa_tick(tickets(T1=3), lambda t: good(t), steps=r.steps())
        self.assertEqual(r.calls, [])
        self.assertTrue(rep["shadow"])
        s = r.steps()
        del s["order"]
        del s["apply"]
        with self.assertRaises(q.DriverError) as c:
            q.qa_tick(tickets(T1=3), lambda t: good(t), live=True, steps=s)
        self.assertIn("order", str(c.exception))
        self.assertIn("apply", str(c.exception))
        self.assertNotIn("named", str(c.exception))
        with self.assertRaises(q.DriverError):
            q.qa_tick(tickets(T1=3), lambda t: good(t), live=True)


class Line(unittest.TestCase):
    def test_one_line_counts_and_names_the_not_checked(self):
        def facts(t):
            f = good(t)
            if t == "T2":
                f["reads"] = {"head": "x"}
            return f
        rep = q.qa_tick(tickets(T1=3, T2=3, T3=1), facts, live=True, steps=Rec().steps())
        line = q.tick_line(rep)
        self.assertNotIn("\n", line)
        self.assertIn("seen 2", line)
        self.assertIn("started 2", line)
        self.assertIn("applied 1", line)
        self.assertIn("not checked 1", line)
        self.assertIn("T2 reads", line)


if __name__ == "__main__":
    unittest.main()
