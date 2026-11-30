"""P3 (row 1813, plan C7a): the named-tests file of the QA driver, made from the ticket's DoD lines and the tests the head adds. Shadow first (plan O8): nothing is written unless live is exactly True.
The file holds what tools/pre_ci.py of the base takes: "tests/<file>.py::<name>". Q1 (Romanoff 30-11 04:15): pre_ci's NAMED pattern has no Class segment (and no engine/ prefix), so a DoD id
engine/tests/f.py::Class::name is written as tests/f.py::name; AP1 and AP4 say so below."""
import unittest

from bifrost import qa_named as q

DOD = ("Intro text\n"
       "DoD-1 | AP1: first | engine/tests/test_a.py::Named::test_one\n"
       "DoD-2 | AP2: second | engine/tests/test_a.py::test_two\n"
       "DoD-3 | AP3: third | engine/tests/test_b.py::Dod::test_three\n")
ADDED = ["tests/test_a.py::test_one", "tests/test_a.py::test_two", "tests/test_b.py::test_three"]


class Dod(unittest.TestCase):
    def test_only_dod_lines_give_ids(self):
        body = ("Test cases:\n1. thing (NEW) | test: engine/tests/test_x.py::Z::test_nope\n"
                "| AP1 | row | engine/tests/test_y.py::test_table\n"
                "DoD-1 | AP1: a | engine/tests/test_a.py::Named::test_one\n"
                "  DoD-9 | indented is not a DoD line | engine/tests/test_z.py::test_indented\n"
                "DoD-2 | AP2: b | engine/tests/test_a.py::test_two\n"
                "Done = AP1 to AP2 met, see engine/tests/test_w.py::test_prose\n")
        self.assertEqual(q.dod_ids(body), ["engine/tests/test_a.py::Named::test_one", "engine/tests/test_a.py::test_two"])
        self.assertEqual(q.dod_ids("no dod here"), [])
        self.assertEqual(q.dod_ids(None), [])


class Named(unittest.TestCase):
    def test_every_added_dod_id_is_written_once_in_ticket_order(self):
        r = q.named_tests(q.dod_ids(DOD) + ["engine/tests/test_a.py::test_two"], list(reversed(ADDED)))     # ticket order, a repeat is written once
        self.assertEqual(r["lines"], ["tests/test_a.py::test_one", "tests/test_a.py::test_two", "tests/test_b.py::test_three"])
        self.assertEqual((r["missing"], r["refused"]), ([], []))
        # Q1: the Class segment and the engine/ prefix are dropped, the form pre_ci takes
        self.assertNotIn("Named", "".join(r["lines"]))
        self.assertFalse(any(l.startswith("engine/") for l in r["lines"]))

    def test_a_dod_id_the_head_does_not_add_is_missing_and_fails(self):
        r = q.named_tests(q.dod_ids(DOD), ADDED[:2])
        self.assertEqual(r["lines"], ADDED[:2])
        self.assertEqual(r["missing"], ["engine/tests/test_b.py::Dod::test_three"])
        out = q.drive_named(["T1"], lambda t: {"body": DOD, "added": ADDED[:2]})
        self.assertEqual(out["items"][0]["result"], "fail")
        self.assertIn("engine/tests/test_b.py::Dod::test_three", out["items"][0]["missing"])

    def test_no_dod_ids_is_not_checked_and_writes_no_file(self):
        wrote = []
        out = q.drive_named(["T1"], lambda t: {"body": "no dod lines", "added": ADDED}, live=True, write=lambda t, lines: wrote.append((t, lines)))
        self.assertEqual(out["items"][0]["result"], "not checked")
        self.assertEqual((wrote, out["writes"]), ([], []))                # never an empty file

    def test_a_badly_shaped_id_is_refused(self):
        bad = ["engine/tests/test_a.py", "tests/test_a.py::", "engine/tests/test_a.py::A::B::test_x", "../tests/test_a.py::test_one", "engine/tests/test_a.py::Named::test_one;rm"]
        r = q.named_tests(bad + ["engine/tests/test_a.py::test_two"], ADDED)
        self.assertEqual(r["lines"], ["tests/test_a.py::test_two"])
        self.assertEqual([x["id"] for x in r["refused"]], bad)
        self.assertTrue(all(x["why"] for x in r["refused"]))
        self.assertEqual(r["missing"], [])
        out = q.drive_named(["T1"], lambda t: {"body": "DoD-1 | a | engine/tests/test_a.py\n", "added": ADDED})
        self.assertEqual(out["items"][0]["result"], "fail")

    def test_added_tests_no_dod_line_names_are_left_out(self):
        r = q.named_tests(q.dod_ids(DOD), ADDED + ["tests/test_other.py::test_extra", "tests/test_a.py::test_three_more"])
        self.assertEqual(r["lines"], ADDED)                               # 0 extra lines


class Drive(unittest.TestCase):
    def test_shadow_writes_nothing_and_live_needs_a_writer(self):
        wrote = []

        def w(t, lines):
            if t == "T2":
                raise OSError("disk")
            wrote.append((t, lines))
        facts = lambda t: {"body": DOD, "added": ADDED}
        shadow = q.drive_named(["T1"], facts, write=w)
        self.assertEqual((shadow["shadow"], shadow["writes"], wrote), (True, [], []))
        self.assertEqual(shadow["items"][0]["lines"], ADDED)              # what it would write
        with self.assertRaises(q.DriverError):
            q.drive_named(["T1"], facts, live=True)
        self.assertEqual(q.drive_named(["T1"], facts, live="yes", write=w)["writes"], [])          # live must be exactly True
        live = q.drive_named(["T1", "T2", "T3"], facts, live=True, write=w)
        self.assertEqual([t for t, _ in wrote], ["T1", "T3"])             # the failing write does not stop the others
        self.assertEqual([n["ticket"] for n in live["not_checked"]], ["T2"])
        self.assertEqual(live["writes"], ["T1", "T3"])

    def test_unread_facts_are_not_checked_never_a_pass(self):
        facts = {"A": None, "B": {"body": DOD}, "C": {"added": ADDED}, "D": {"body": DOD, "added": "x"}, "E": {"body": 5, "added": ADDED}}
        out = q.drive_named(sorted(facts), lambda t: facts[t])
        self.assertEqual([i["result"] for i in out["items"]], ["not checked"] * 5)
        self.assertEqual(len(out["not_checked"]), 5)
        self.assertEqual(out["writes"], [])
        def boom(t):
            raise RuntimeError("gh down")
        self.assertEqual(q.drive_named(["A"], boom)["items"][0]["result"], "not checked")


if __name__ == "__main__":
    unittest.main()
