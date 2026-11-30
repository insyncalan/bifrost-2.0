"""P4 (row 1820, plan C9): the Rework driver. Each sweep it takes every ticket at stage 4R whose work-state is active, reads the REWORK_SUBMITTED event the caller gathered
(rework.submit), gives the ticket's build lead ONE job naming the failing step on a fail, and asks for MERGE_QUEUED on a pass. Shadow first: nothing is written until live."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import rework, rework_driver  # noqa: E402

H = "a" * 40
OLD = "b" * 40
T = "1820"
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}


def tk(stage="4R", work="active", lead="Stark"):
    return {"stage": stage, "work": work, "lead": lead}


def failing():
    return rework.submit(T, OLD, H, ["a.py"], ["a.py"], {"honesty": H, "named_tests": OLD, "affected_tests": H}, H)


def passing():
    return rework.submit(T, OLD, H, ["a.py"], ["a.py"], GOOD, H)


class Recorder:
    def __init__(self, fail_on=()):
        self.items, self.fail_on = [], fail_on

    def write(self, item):
        if item["ticket"] in self.fail_on:
            raise OSError("down")
        self.items.append(item)


class Jobs(unittest.TestCase):
    def test_a_failed_merge_gives_the_lead_one_job_naming_the_failing_step(self):
        rep = rework_driver.drive_rework({T: tk()}, lambda t: failing())
        self.assertEqual(len(rep["jobs"]), 1)
        job = rep["jobs"][0]
        self.assertEqual((job["ticket"], job["lead"], job["kind"]), (T, "Stark", rework_driver.KIND))
        self.assertIn("named_tests not passed on the fixed head", job["failing"])

    def test_a_ticket_with_an_open_job_gets_no_second_job(self):
        rep = rework_driver.drive_rework({T: tk()}, lambda t: failing(), open_jobs={T})
        self.assertEqual((rep["jobs"], rep["held"]), ([], [T]))


class Queue(unittest.TestCase):
    def test_a_passing_rework_goes_back_to_the_queue_with_no_job(self):
        rep = rework_driver.drive_rework({T: tk()}, lambda t: passing())
        self.assertEqual((rep["jobs"], rep["queue"]), ([], [{"ticket": T, "event": "MERGE_QUEUED"}]))

    def test_a_failing_rework_stays_in_rework_with_the_reasons(self):
        ev = rework.submit(T, OLD, OLD, ["a.py"], ["b.py"], {}, OLD)
        rep = rework_driver.drive_rework({T: tk()}, lambda t: ev)
        self.assertEqual((len(rep["jobs"]), rep["queue"]), (1, []))
        self.assertEqual(rep["jobs"][0]["failing"], ev["reasons"])
        self.assertIn("file not in the PR: b.py", rep["jobs"][0]["failing"])


class Hold(unittest.TestCase):
    def test_a_held_ticket_is_not_chased(self):
        rep = rework_driver.drive_rework({T: tk(work="hold"), "9": tk(stage="4")}, lambda t: failing())
        self.assertEqual((rep["jobs"], rep["queue"], rep["not_checked"]), ([], [], []))


class Shadow(unittest.TestCase):
    def test_shadow_writes_nothing_and_live_needs_a_writer(self):
        rec = Recorder()
        rep = rework_driver.drive_rework({T: tk()}, lambda t: failing(), write=rec.write)
        self.assertEqual((rep["shadow"], rep["writes"], rec.items, len(rep["jobs"])), (True, 0, [], 1))
        for live in (False, None, 1, "yes"):
            self.assertTrue(rework_driver.drive_rework({T: tk()}, lambda t: failing(), live=live, write=rec.write)["shadow"])
        self.assertEqual(rec.items, [])
        with self.assertRaises(rework_driver.DriverError):
            rework_driver.drive_rework({T: tk()}, lambda t: failing(), live=True)
        rep = rework_driver.drive_rework({T: tk()}, lambda t: failing(), live=True, write=rec.write)
        self.assertEqual((rep["shadow"], rep["writes"], len(rec.items)), (False, 1, 1))


class NotChecked(unittest.TestCase):
    def test_no_lead_or_no_facts_is_listed_never_a_pass(self):
        ts = {"1": tk(lead=None), "2": tk(lead="  "), "3": tk(), "4": tk()}
        rep = rework_driver.drive_rework(ts, lambda t: {"3": None, "4": {"type": "REWORK_SUBMITTED"}}.get(t, failing()))
        self.assertEqual(rep["jobs"] + rep["queue"], [])
        self.assertEqual(sorted(n["ticket"] for n in rep["not_checked"]), ["1", "2", "3", "4"])

    def test_a_failed_write_is_not_a_sent_job(self):
        rec = Recorder(fail_on=(T,))
        rep = rework_driver.drive_rework({T: tk(), "2": tk()}, lambda t: failing(), live=True, write=rec.write)
        self.assertEqual([j["ticket"] for j in rep["jobs"]], ["2"])
        self.assertEqual((rep["writes"], [n["ticket"] for n in rep["not_checked"]]), (1, [T]))


if __name__ == "__main__":
    unittest.main()
