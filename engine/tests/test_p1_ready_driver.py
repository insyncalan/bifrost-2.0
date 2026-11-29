"""P1 (row 1802, plan R1 + C2): the Ready driver checks every stage 0 and stage 1 ticket each sweep and gives a failing one ONE make-it-compliant job to its lead.
A compliant Backlog ticket is proposed for Ready, a compliant Ready ticket gets nothing. Shadow: nothing is written until Jarvis switches it live."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import ready, ready_driver  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FX / "pass_ten.md").read_text()
GOOD_HASH = ready.five_items_hash(GOOD)
BAD = (FX / "fail_four.md").read_text()
OK_LINT = {"pass": True, "codes": [], "stamp": "current"}


def t(stage=0, body=GOOD, lead="Wanda", lint=OK_LINT, stored=GOOD_HASH, created=0):
    return {"stage": stage, "body": body, "lead": lead, "lint": lint, "stored_hash": stored, "created": created}


class Recorder:
    def __init__(self):
        self.sent, self.moved = [], []

    def send(self, job):
        self.sent.append(job)

    def move(self, ticket):
        self.moved.append(ticket)


class Jobs(unittest.TestCase):
    def test_each_failing_ticket_gets_one_compliance_job(self):
        edited = GOOD.replace("Size: M", "Size: S")           # live hash differs from the stored one
        tickets = {
            "1": t(0, BAD),                                                       # failing lint, Backlog
            "2": t(1, BAD, lead="Romanoff"),                                      # failing lint, Ready
            "3": t(0, lint={"pass": True, "codes": [], "stamp": "stale"}),        # stale stamp
            "4": t(1, lint={"pass": True, "codes": [], "stamp": "none"}),         # no stamp
            "5": t(1, edited),                                                    # live hash differs from stored
            "6": t(0, lint={"pass": False, "codes": ["L8"], "stamp": "current"}),  # board lint fails
        }
        rep = ready_driver.drive(tickets, now=0, live=False)
        self.assertEqual(sorted(j["ticket"] for j in rep["jobs"]), ["1", "2", "3", "4", "5", "6"])
        self.assertEqual(len(rep["jobs"]), len(tickets))                          # exactly one each
        by = {j["ticket"]: j for j in rep["jobs"]}
        self.assertEqual(by["2"]["lead"], "Romanoff")
        self.assertIn("READY_LINT", by["1"]["reasons"])
        self.assertIn("CASES_COUNT", by["1"]["codes"])
        self.assertIn("STAMP_STALE", by["3"]["reasons"])
        self.assertIn("STAMP_NONE", by["4"]["reasons"])
        self.assertIn("HASH_DIFFERS", by["5"]["reasons"])
        self.assertIn("BOARD_LINT", by["6"]["reasons"])
        self.assertTrue(all(j["kind"] == "make_it_compliant" for j in rep["jobs"]))

    def test_one_ticket_failing_three_ways_is_still_one_job(self):
        rep = ready_driver.drive({"7": t(1, BAD, lint={"pass": False, "codes": ["L7"], "stamp": "stale"}, stored="x" * 64)}, now=0, live=False)
        self.assertEqual(len(rep["jobs"]), 1)
        self.assertEqual(len(rep["jobs"][0]["reasons"]), 4)

    def test_an_open_job_is_not_sent_twice(self):
        rep = ready_driver.drive({"1": t(0, BAD)}, now=0, live=False, open_jobs={"1"})
        self.assertEqual(rep["jobs"], [])
        self.assertEqual(rep["held"], ["1"])

    def test_a_ticket_with_no_lead_is_not_checked_not_dropped(self):
        rep = ready_driver.drive({"8": t(0, BAD, lead=None)}, now=0, live=False)
        self.assertEqual(rep["jobs"], [])
        self.assertEqual(rep["not_checked"][0]["ticket"], "8")

    def test_a_missing_body_or_verdict_is_not_checked_never_compliant(self):
        rep = ready_driver.drive({"9": t(0, body=None), "10": t(1, lint=None)}, now=0, live=False)
        self.assertEqual(rep["moves"], [])
        self.assertEqual(sorted(x["ticket"] for x in rep["not_checked"]), ["10", "9"])

    def test_a_ticket_past_stage_1_gets_no_job(self):
        rep = ready_driver.drive({"11": t(2, BAD), "12": t(3, BAD)}, now=0, live=False)
        self.assertEqual((rep["jobs"], rep["moves"], rep["not_checked"]), ([], [], []))

    def test_a_ready_ticket_with_no_stored_hash_fails(self):
        rep = ready_driver.drive({"13": t(1, stored=None)}, now=0, live=False)
        self.assertIn("HASH_NOT_STORED", rep["jobs"][0]["reasons"])

    def test_a_compliant_ticket_gets_no_job(self):
        rep = ready_driver.drive({"20": t(0), "21": t(1)}, now=0, live=False)
        self.assertEqual(rep["jobs"], [])
        self.assertEqual(rep["not_checked"], [])
        self.assertEqual(rep["moves"], ["20"])                # compliant Backlog is proposed for Ready; a Ready one needs nothing
        self.assertEqual(rep["held"], [])


class Time(unittest.TestCase):
    def test_a_new_ticket_is_ready_or_held_within_5_minutes(self):
        """Sweeps run every SWEEP_SECONDS; whatever second a Backlog ticket is made in, the first sweep after it ends with a move to Ready or a job to a named lead."""
        self.assertLessEqual(ready_driver.SWEEP_SECONDS, 300)
        for body, expect in ((GOOD, "ready"), (BAD, "held")):
            for made in (0, 1, 149, 299, 300, 301, 599):
                with self.subTest(made=made, expect=expect):
                    sweep_at = -(-made // ready_driver.SWEEP_SECONDS) * ready_driver.SWEEP_SECONDS      # first sweep at or after creation
                    self.assertLessEqual(sweep_at - made, 300)
                    rep = ready_driver.drive({"30": t(0, body, created=made)}, now=sweep_at, live=False)
                    if expect == "ready":
                        self.assertEqual(rep["moves"], ["30"])
                    else:
                        self.assertEqual([(j["ticket"], j["lead"]) for j in rep["jobs"]], [("30", "Wanda")])

    def test_a_ticket_made_after_the_sweep_started_waits_for_the_next(self):
        rep = ready_driver.drive({"31": t(0, created=10)}, now=5, live=False)
        self.assertEqual((rep["moves"], rep["jobs"], rep["not_checked"]), ([], [], []))
        self.assertEqual(rep["later"], ["31"])


class Shadow(unittest.TestCase):
    def test_shadow_writes_nothing(self):
        rec = Recorder()
        tickets = {"1": t(0, BAD), "2": t(0), "3": t(1, BAD)}
        rep = ready_driver.drive(tickets, now=0, send=rec.send, move=rec.move)           # default is shadow
        self.assertEqual((rec.sent, rec.moved), ([], []))
        self.assertTrue(rep["shadow"])
        self.assertEqual(rep["writes"], 0)
        self.assertEqual(len(rep["jobs"]), 2)                # it still reports what it would do
        self.assertEqual(rep["moves"], ["2"])
        rep = ready_driver.drive(tickets, now=0, live=False, send=rec.send, move=rec.move)
        self.assertEqual((rec.sent, rec.moved, rep["writes"]), ([], [], 0))

    def test_only_the_value_true_switches_it_live(self):
        for notlive in (None, 0, 1, "yes", "true", [1]):
            rec = Recorder()
            ready_driver.drive({"1": t(0, BAD)}, now=0, live=notlive, send=rec.send, move=rec.move)
            self.assertEqual(rec.sent, [], notlive)

    def test_live_sends_the_jobs_and_the_moves(self):
        rec = Recorder()
        rep = ready_driver.drive({"1": t(0, BAD), "2": t(0)}, now=0, live=True, send=rec.send, move=rec.move)
        self.assertEqual(([j["ticket"] for j in rec.sent], rec.moved, rep["writes"], rep["shadow"]), (["1"], ["2"], 2, False))

    def test_live_without_a_writer_is_refused(self):
        with self.assertRaises(ready_driver.DriverError):
            ready_driver.drive({"1": t(0, BAD)}, now=0, live=True)

    def test_a_failing_write_is_reported_not_swallowed(self):
        def boom(job):
            raise OSError("down")
        rep = ready_driver.drive({"1": t(0, BAD)}, now=0, live=True, send=boom, move=lambda x: None)
        self.assertEqual(rep["writes"], 0)
        self.assertEqual(rep["not_checked"][0]["ticket"], "1")


if __name__ == "__main__":
    unittest.main()
