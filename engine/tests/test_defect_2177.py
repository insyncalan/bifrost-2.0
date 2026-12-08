"""Row 2177: exit_check passes when the ticket is missing on both sides, and the exit driver drops or mixes rows silently. Stub inputs only: no real row is moved or stamped."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import exit_check, exit_driver  # noqa: E402
import exit_tick  # noqa: E402

H, OLD = "a" * 40, "b" * 40
NAMED = ["engine/tests/test_x.py::A::test_1"]


def facts(ticket="12", head=H, sig_ticket="12", **over):
    f = {"ticket": ticket, "head": head, "ready_for_qa": {"head": head, "pr": 7, "ticket": sig_ticket, "actor": "x", "time": "t"},
         "named_tests": NAMED, "tests_in_change": NAMED, "tests_changed": NAMED,
         "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}
    f.update(over)
    return f


def row(stage=2, signal=None, builder="Parker"):
    return {"stage": stage, "ready_for_qa": {"head": H} if signal is None else signal, "builder": builder}


class Defect2177(unittest.TestCase):
    def test_a_missing_ticket_is_never_a_pass(self):
        passes = fails = 0
        for ft, st in ((None, None), (None, "None")):
            got = exit_check.exit_check(facts(ticket=ft, sig_ticket=st))
            passes += got["result"] == "pass"
            fails += got["result"] == "fail"
            self.assertTrue(any(x["check"] == "done_signal" and x["why"].startswith("not checked: ") for x in got["failing"]), got)
        self.assertEqual((passes, fails), (0, 2))

    def test_the_facts_key_must_equal_the_facts_ticket(self):
        rep = exit_driver.drive_exit({"12": row()}, lambda t: facts(ticket="13", sig_ticket="13"))
        self.assertEqual((rep["events"], rep["jobs"], rep["checked"]), ([], [], []))
        self.assertEqual(len(rep["not_checked"]), 1)
        self.assertEqual(rep["not_checked"][0]["ticket"], "12")
        self.assertIn("field ticket", rep["not_checked"][0]["why"])

    def test_tickets_mode_uses_the_apply_signal_source(self):
        with tempfile.TemporaryDirectory() as d:
            p = lambda n: os.path.join(d, n)      # noqa: E731
            Path(p("tickets.json")).write_text(json.dumps({"12": row(signal={"head": OLD, "pr": 7, "ticket": "12", "actor": "x", "time": "t"})}))
            Path(p("facts.json")).write_text(json.dumps({"12": facts(head=H)}))       # stale facts head AAAA, ticket signal BBBB
            out = []
            rc = exit_tick.main(["--tickets", p("tickets.json"), "--facts", p("facts.json")], out=out.append)
        self.assertEqual(rc, 2, out)
        self.assertFalse([x for x in out if "BUILD_EXIT_CHECKED pass" in x], out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 12: the facts are for head aaaaaaaa, the ticket's ready_for_qa is for head bbbbbbbb") for x in out), out)

    def test_a_dropped_row_prints_a_not_checked_line(self):
        cases = [("stage", "2"), ("stage", "02"), ("stage", True),
                 ("ready_for_qa", {}), ("ready_for_qa", False), ("ready_for_qa", 0), ("ready_for_qa", "")]
        lines = 0
        for field, val in cases:
            with self.subTest(field=field, value=val):
                r = row()
                r[field] = val
                rep = exit_driver.drive_exit({"12": r}, lambda t: facts())
                self.assertEqual((rep["events"], rep["checked"]), ([], []))
                self.assertEqual(len(rep["not_checked"]), 1)
                n = rep["not_checked"][0]
                self.assertEqual(n["ticket"], "12")
                self.assertIn("field " + field, n["why"])
                lines += 1
        self.assertEqual(lines, 7)

    def test_a_well_formed_row_still_passes_2177(self):
        rep = exit_driver.drive_exit({"12": row()}, lambda t: facts())
        self.assertEqual(rep["not_checked"], [])
        self.assertEqual([e["event"]["result"] for e in rep["events"]], ["pass"])
        self.assertEqual(exit_check.exit_check(facts())["result"], "pass")


if __name__ == "__main__":
    unittest.main()
