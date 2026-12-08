"""P2 (row 1811, plan C6): the exit driver checks every stage 2 ticket whose PR was marked Ready for QA and writes BUILD_EXIT_CHECKED, pass or fail.
A fail also gives the builder one job naming each failing check. Shadow: nothing is written until Jarvis switches it live."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import exit_driver  # noqa: E402

H = "a" * 40
OLD = "b" * 40
T = "1811"
NAMED = ["tests/test_x.py::A::test_one"]


def facts(head=H, signal_head=None, **over):
    f = {"ticket": T, "head": head, "ready_for_qa": {"head": signal_head or head, "pr": 7, "ticket": T, "actor": "clark", "time": "t"},
         "named_tests": NAMED, "tests_in_change": NAMED, "tests_changed": NAMED,
         "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}
    f.update(over)
    return f


def tk(stage=2, signal=True, builder="Stark"):
    return {"stage": stage, "ready_for_qa": {"head": H} if signal else None, "builder": builder}


class Recorder:
    def __init__(self, fail_on=()):
        self.items, self.fail_on = [], fail_on

    def write(self, item):
        if item["ticket"] in self.fail_on:
            raise OSError("down")
        self.items.append(item)


class Drive(unittest.TestCase):
    def test_a_green_head_gets_one_passing_exit_event(self):
        rep = exit_driver.drive_exit({T: tk()}, lambda t: facts())
        self.assertEqual(len(rep["events"]), 1)
        ev = rep["events"][0]["event"]
        self.assertEqual((ev["type"], ev["result"], ev["head"]), ("BUILD_EXIT_CHECKED", "pass", H))
        self.assertEqual(rep["jobs"], [])

    def test_a_failing_fact_gets_a_fail_event_and_one_job(self):
        f = facts(scan={"head": H, "result": "dirty"}, tests_in_change=[])
        rep = exit_driver.drive_exit({T: tk()}, lambda t: f)
        self.assertEqual(len(rep["events"]), 1)
        self.assertEqual(rep["events"][0]["event"]["result"], "fail")
        self.assertEqual(len(rep["jobs"]), 1)
        job = rep["jobs"][0]
        self.assertEqual((job["ticket"], job["lead"], job["kind"]), (T, "Stark", "exit_check_failed"))
        self.assertEqual(sorted(x["check"] for x in job["failing"]), ["named_tests_in_change", "scan_clean"])

    def test_a_signal_on_an_old_head_fails(self):
        rep = exit_driver.drive_exit({T: tk()}, lambda t: facts(signal_head=OLD))
        self.assertEqual(rep["events"][0]["event"]["result"], "fail")
        self.assertEqual([x["check"] for x in rep["jobs"][0]["failing"]], ["done_signal"])

    def test_other_stages_and_no_signal_are_not_looked_at(self):
        seen = []
        tickets = {"1": tk(stage=1), "2": tk(stage=3), "3": tk(signal=False), "4": "junk"}
        rep = exit_driver.drive_exit(tickets, lambda t: seen.append(t) or facts())
        self.assertEqual((rep["events"], rep["jobs"], rep["not_checked"], seen), ([], [], [], []))

    def test_the_same_head_is_checked_once(self):
        first = exit_driver.drive_exit({T: tk()}, lambda t: facts())
        second = exit_driver.drive_exit({T: tk()}, lambda t: facts(), done=first["checked"])
        self.assertEqual(len(first["events"]) + len(second["events"]), 1)
        third = exit_driver.drive_exit({T: tk()}, lambda t: facts(head=OLD, signal_head=OLD), done=first["checked"])
        self.assertEqual(len(third["events"]), 1)                 # a new head is checked again

    def test_unread_facts_are_not_checked_never_a_pass(self):
        for got in (None, "junk", facts(head="short")):
            rep = exit_driver.drive_exit({T: tk()}, lambda t, g=got: g)
            self.assertEqual((rep["events"], rep["jobs"]), ([], []))
            self.assertEqual(len(rep["not_checked"]), 1)
            self.assertEqual(rep["not_checked"][0]["ticket"], T)


class Shadow(unittest.TestCase):
    def test_shadow_writes_nothing_and_live_needs_a_writer(self):
        w = Recorder()
        rep = exit_driver.drive_exit({T: tk()}, lambda t: facts(), write=w.write)
        self.assertEqual((rep["shadow"], rep["writes"], w.items), (True, 0, []))
        self.assertEqual(len(rep["events"]), 1)
        with self.assertRaises(exit_driver.DriverError):
            exit_driver.drive_exit({T: tk()}, lambda t: facts(), live=True)
        live = exit_driver.drive_exit({T: tk(), "2": tk()}, lambda t: facts(ticket=t), live=True, write=w.write)
        self.assertEqual((live["shadow"], live["writes"], len(w.items)), (False, 2, 2))
        bad = Recorder(fail_on=("2",))
        rep = exit_driver.drive_exit({T: tk(), "2": tk()}, lambda t: facts(ticket=t), live=True, write=bad.write)
        self.assertEqual([i["ticket"] for i in bad.items], [T])
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["2"])
        self.assertEqual([e["ticket"] for e in rep["events"]], [T])
        self.assertEqual(rep["checked"], [(T, H)])                # the failed write is retried next sweep


class Note(unittest.TestCase):
    def test_the_note_is_head_and_result_and_refuses_a_short_head(self):
        self.assertEqual(exit_driver.pre_ci_note(H, "pass"), {"head": H, "result": "pass"})
        for bad in ("abc123", H.upper(), None, H + "0"):
            with self.assertRaises(exit_driver.DriverError):
                exit_driver.pre_ci_note(bad, "pass")


if __name__ == "__main__":
    unittest.main()
