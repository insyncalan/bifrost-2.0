"""Row 1914 (G11 C17): bifrost/auto_stamp.py. Pure; every handle is a fake."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import auto_stamp, ready  # noqa: E402

BODY = """Intro text.

## Five items
Size: M
Split: one piece
Risk: none
Test cases:
1. a | test: t.py::A::a
2. b | test: t.py::A::b
3. c | test: t.py::A::c
4. d | test: t.py::A::d
5. e | test: t.py::A::e
"""
CODES = ["L1", "L2", "L3", "L8"]
H = ready.five_items_hash(BODY)


def results(**over):
    r = {c: True for c in CODES + ["READY"]}
    r.update(over)
    return [{"code": c, "ok": ok} for c, ok in r.items()]


def decide(res=None, body=BODY, h=H, **kw):
    return auto_stamp.stamp_decision(body, h, results() if res is None else res, CODES, ticket="9", lead="lead-a", **kw)


class Stamp(unittest.TestCase):
    def test_a_pass_writes_the_stamp_on_that_hash_with_the_engine_as_actor(self):
        d = decide()
        self.assertEqual(d["stamps"], [{"ticket": "9", "hash": H, "actor": "engine"}])
        self.assertEqual(d["jobs"], [])

    def test_a_fail_sends_the_lead_a_make_it_compliant_job(self):
        d = decide(results(L2=False, READY=False))
        self.assertEqual(d["stamps"], [])
        self.assertEqual(len(d["jobs"]), 1)
        j = d["jobs"][0]
        self.assertEqual((j["ticket"], j["lead"], j["job"]), ("9", "lead-a", "make it compliant"))
        self.assertEqual(j["codes"], ["L2", "READY"])

    def test_a_fail_writes_no_stamp(self):
        d = decide(results(L2=False, READY=False))
        self.assertEqual(d["stamps"], [])
        self.assertTrue(d["jobs"])
        self.assertEqual(d["jobs"][0]["codes"], ["L2", "READY"])
        writes, sends = [], []
        t = {"9": {"body": BODY, "lint": results(L2=False), "expected": CODES, "lead": "lead-a"}}
        rep = auto_stamp.drive(t, live=True, write=writes.append, send=sends.append)
        self.assertEqual(writes, [])
        self.assertEqual(rep["written"], [])
        self.assertEqual(len(sends), 1)

    def test_any_body_change_voids_the_stamp(self):
        st = decide()["stamps"][0]
        self.assertTrue(auto_stamp.stamp_valid(st, ready.five_items_hash(BODY)))
        changed = BODY.replace("Size: M", "Size: S")
        self.assertFalse(auto_stamp.stamp_valid(st, ready.five_items_hash(changed)))
        self.assertFalse(auto_stamp.stamp_valid(st, None))
        self.assertFalse(auto_stamp.stamp_valid(None, H))

    def test_no_lint_rule_is_weakened(self):
        for gone in ("L1", "L2", "L3", "READY"):
            with self.assertRaisesRegex(ValueError, "not checked"):
                decide([r for r in results() if r["code"] != gone])
        with self.assertRaisesRegex(ValueError, "not checked"):
            decide([dict(r, ok=None) if r["code"] == "L3" else r for r in results()])
        with self.assertRaisesRegex(ValueError, "not checked"):
            decide([dict(r, skipped=True) if r["code"] == "L1" else r for r in results()])
        self.assertEqual(decide(results(L1=False))["stamps"], [])


class Hostile(unittest.TestCase):
    def test_l8_only_failing_is_a_pass(self):
        self.assertEqual(len(decide(results(L8=False))["stamps"]), 1)

    def test_l8_missing_is_fine(self):
        self.assertEqual(len(decide([r for r in results() if r["code"] != "L8"])["stamps"]), 1)

    def test_bad_hash_refused(self):
        for h in (None, float("nan"), "", "x" * 64, 5):
            with self.assertRaisesRegex(ValueError, "not checked"):
                decide(h=h)

    def test_body_without_section_refused(self):
        with self.assertRaisesRegex(ValueError, "not checked"):
            decide(body="nothing", h=None)

    def test_fail_without_lead_refused(self):
        with self.assertRaisesRegex(ValueError, "not checked"):
            auto_stamp.stamp_decision(BODY, H, results(L1=False), CODES, ticket="9", lead=None)

    def test_empty_expected_refused(self):
        with self.assertRaisesRegex(ValueError, "not checked"):
            auto_stamp.stamp_decision(BODY, H, results(), [], ticket="9", lead="x")

    def test_non_list_results_refused(self):
        with self.assertRaisesRegex(ValueError, "not checked"):
            decide(res="ok")


    def test_duplicate_code_fail_then_pass_is_not_checked(self):
        with self.assertRaisesRegex(ValueError, "not checked: lint code L2 has conflicting results"):
            decide([{"code": "L2", "ok": False}] + results())

    def test_duplicate_code_pass_then_fail_is_not_checked(self):
        with self.assertRaisesRegex(ValueError, "not checked: lint code L2 has conflicting results"):
            decide(results() + [{"code": "L2", "ok": False}])

    def test_identical_duplicate_pass_is_one_stamp(self):
        d = decide(results() + [{"code": "L2", "ok": True}])
        self.assertEqual(len(d["stamps"]), 1)

    def test_non_str_code_in_lint_is_not_checked_not_typeerror(self):
        for bad in (["L1"], {"a": 1}, None, 5):
            with self.assertRaisesRegex(ValueError, "not checked"):
                decide(results() + [{"code": bad, "ok": True}])

    def test_non_str_code_in_expected_is_not_checked_not_typeerror(self):
        for bad in (["L1"], {"a": 1}, None, 5):
            with self.assertRaisesRegex(ValueError, "not checked"):
                auto_stamp.stamp_decision(BODY, H, results(), CODES + [bad], ticket="9", lead="lead-a")


class Drive(unittest.TestCase):
    def tick(self, **kw):
        return {"9": dict({"body": BODY, "lint": results(), "expected": CODES, "lead": "lead-a"}, **kw)}

    def test_shadow_writes_nothing(self):
        w = []
        rep = auto_stamp.drive(self.tick(), write=w.append, send=w.append)
        self.assertTrue(rep["shadow"])
        self.assertEqual((w, rep["written"], len(rep["items"])), ([], [], 1))

    def test_live_without_writer_refused(self):
        with self.assertRaises(auto_stamp.DriverError):
            auto_stamp.drive(self.tick(), live=True, send=print)
        with self.assertRaises(auto_stamp.DriverError):
            auto_stamp.drive(self.tick(), live=True, write=print)

    def test_live_truthy_is_not_live(self):
        self.assertTrue(auto_stamp.drive(self.tick(), live=1, write=None)["shadow"])

    def test_same_hash_twice_is_one_stamp(self):
        w = []
        def ok(x):
            w.append(x)
            return True
        r1 = auto_stamp.drive(self.tick(), live=True, write=ok, send=print)
        r2 = auto_stamp.drive(self.tick(), live=True, write=ok, send=print, done=r1["done"])
        self.assertEqual(len(w), 1)
        self.assertEqual((r1["written"], r2["written"], r2["skipped"]), (["9"], [], ["9"]))

    def test_changed_body_is_a_new_stamp(self):
        w = []
        r1 = auto_stamp.drive(self.tick(), live=True, write=w.append, send=print)
        b2 = BODY.replace("Size: M", "Size: S")
        auto_stamp.drive(self.tick(body=b2), live=True, write=w.append, send=print, done=r1["done"])
        self.assertEqual([x["hash"] for x in w], [H, ready.five_items_hash(b2)])

    def test_failing_writer_is_listed_and_not_marked_done(self):
        def boom(s):
            raise OSError("down")
        rep = auto_stamp.drive(self.tick(), live=True, write=boom, send=print)
        self.assertEqual(rep["written"], [])
        self.assertEqual(rep["done"], [])
        self.assertEqual(rep["not_checked"][0]["ticket"], "9")
        self.assertIn("write failed", rep["not_checked"][0]["why"])

    def test_missing_lint_is_listed_not_stamped(self):
        w = []
        rep = auto_stamp.drive(self.tick(lint=None), live=True, write=w.append, send=w.append)
        self.assertEqual(w, [])
        self.assertEqual(len(rep["not_checked"]), 1)

    def test_fail_sends_one_job_once(self):
        sent = []
        def ok(x):
            sent.append(x)
            return True
        t = self.tick(lint=results(L2=False))
        r1 = auto_stamp.drive(t, live=True, write=ok, send=ok)
        auto_stamp.drive(t, live=True, write=ok, send=ok, done=r1["done"])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["job"], "make it compliant")

    def test_malformed_tickets_argument_is_not_checked(self):
        for bad in (None, [1], "abc", 5):
            with self.assertRaises(ValueError, msg=repr(bad)) as c:
                auto_stamp.drive(bad)
            self.assertIn("not checked", str(c.exception))

    def test_non_dict_ticket_entry_is_listed_others_still_processed(self):
        t = self.tick()
        t["8"] = 1
        rep = auto_stamp.drive(t)
        self.assertEqual([i["ticket"] for i in rep["items"]], ["9"])
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["8"])

    def test_malformed_done_is_not_checked(self):
        for bad in (5, [[1]], None, "abc", {1: 2}, [1]):
            with self.assertRaises(ValueError, msg=repr(bad)) as c:
                auto_stamp.drive(self.tick(), done=bad)
            self.assertIn("not checked", str(c.exception))
        auto_stamp.drive(self.tick(), done={"a"})
        auto_stamp.drive(self.tick(), done=("a",))


if __name__ == "__main__":
    unittest.main()
