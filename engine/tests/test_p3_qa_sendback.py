"""1799: QA hour 3 sends the ticket back to stage 1 (event QA_TIMEOUT, transition 3 -> 1) and the 4R rungs carry no job field.
Rulings: one new stage 3 to 1 row in rules/transitions.json, event QA_TIMEOUT (head of team 30-11 15:54); no job on 4R (Product Manager 30-11 15:55).
Rules are data: the event and the job come from rules/sweep.json and rules/transitions.json only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import sweep_runner  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SWEEP_FILE = ROOT / "engine" / "rules" / "sweep.json"
TRANS_FILE = ROOT / "rules" / "transitions.json"
EVENT = "QA_TIMEOUT"
H = 3600
NOW = 1000000


def sweep():
    return json.loads(SWEEP_FILE.read_text())


def rows():
    return json.loads(TRANS_FILE.read_text())["rows"]


def rung(stage, hour):
    return [r for r in sweep()["rungs"] if r["stage"] == stage and r["hour"] == hour]


def from3():
    return {r["event"]: r for r in rows() if "3" in r["from"]}


class Rec:
    def __init__(self):
        self.w = []

    def write(self, x):
        self.w.append(x)


def qa_ticket(hours):
    return {"1": {"stage": 3, "events": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW - hours * H}], "entered": None}}


class QaRung(unittest.TestCase):
    def test_stage_3_hour_3_names_the_send_back_event_and_no_other_rung_changes(self):
        r = rung(3, 3)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["action"]["fail"], {"event": EVENT, "escalate": ["Jarvis", "Wanda"]})
        self.assertEqual(rung(3, 0)[0]["action"], {})
        self.assertEqual(rung(3, 2)[0]["action"], {"fail": {"event": None, "escalate": ["Jarvis"]}})
        self.assertEqual([r["hour"] for r in sweep()["rungs"] if r["stage"] == 3], [0, 2, 3])
        self.assertEqual([r["hour"] for r in sweep()["rungs"] if r["stage"] == 4], [0, 2, 4, 6])
        events = [r["action"]["fail"]["event"] for r in sweep()["rungs"] if "fail" in r["action"] and r["action"]["fail"].get("event")]
        self.assertEqual(sorted(events), sorted(["BUILD_STOPPED", EVENT]))


class Transition(unittest.TestCase):
    def test_stage_3_to_1_exists_for_the_event_and_the_other_exits_stay(self):
        ex = from3()
        self.assertLessEqual({"QA_FAILED", "QA_PASSED", "MERGED"}, set(ex))
        self.assertIn(EVENT, ex)
        self.assertEqual(len(ex), 10)                                # 8 rows leave or touch stage 3 before this row, +1, +1 T42 (MERGED_EXTERNAL, from 3 to 5)
        new = ex[EVENT]
        self.assertEqual((new["from"], new["to"], new["when"], new["ctx"]), (["3"], "1", {}, {}))
        self.assertEqual((ex["QA_FAILED"]["to"], ex["QA_PASSED"]["to"], ex["MERGED"]["to"]), ("2", "4", "5"))
        self.assertEqual([r["id"] for r in rows() if r["event"] == EVENT], [new["id"]])
        ids = [r["id"] for r in rows()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_an_event_not_in_the_table_is_still_refused(self):
        self.assertNotIn("QA_TIMEOUT_X", {r["event"] for r in rows()})
        self.assertEqual([r["to"] for r in rows() if r["event"] == EVENT and "4" in r["from"]], [])


class Runner(unittest.TestCase):
    def test_the_runner_passes_the_send_back_event_and_shadow_writes_nothing(self):
        got = lambda n, t: {"count": 1}
        nv = lambda n, t, d: False
        w = Rec()
        rep = sweep_runner.run(qa_ticket(3), NOW, got, nv, writer=w)          # shadow is the default
        self.assertEqual(w.w, [])
        fails = [x for x in rep["writes"] if "fail" in x]
        self.assertEqual(fails, [{"ticket": "1", "fail": {"event": EVENT, "escalate": ["Jarvis", "Wanda"]}}])
        w2 = Rec()
        sweep_runner.run(qa_ticket(3), NOW, got, nv, writer=w2, live=True)
        self.assertEqual([x for x in w2.w if "fail" in x], fails)
        w3 = Rec()
        sweep_runner.run(qa_ticket(3), NOW, got, nv, writer=w3, live="yes")  # only True is live
        self.assertEqual(w3.w, [])


class FourR(unittest.TestCase):
    def test_both_4r_rungs_match_the_ruling_on_the_job_field(self):
        # ruling: no job on 4R (Product Manager 30-11 15:55)
        found = [r for r in sweep()["rungs"] if r["stage"] == "4R"]
        self.assertEqual([r["hour"] for r in found], [2, 4])
        for r in found:
            with self.subTest(hour=r["hour"]):
                self.assertNotIn("job", r["action"]["fail"])
                self.assertNotIn("job", r)


class Pin(unittest.TestCase):
    def test_sweep_json_pins_the_send_back_and_the_4r_job_together(self):
        ev = rung(3, 3)[0]["action"]["fail"]["event"]
        self.assertEqual(ev, EVENT)
        self.assertEqual([r["to"] for r in rows() if r["event"] == ev and r["from"] == ["3"]], ["1"])
        for r in sweep()["rungs"]:
            if r["stage"] == "4R":
                self.assertNotIn("job", r["action"]["fail"])
        self.assertEqual(len([r for r in sweep()["rungs"] if "job" in r["action"].get("fail", {})]), 3)   # stages 0, 1, 2 only


class Data(unittest.TestCase):
    def test_runner_code_has_no_literal_for_the_event_or_job(self):
        text = (Path(__file__).resolve().parent.parent / "bifrost" / "sweep_runner.py").read_text()
        for lit in (EVENT, "make_it_compliant", '"job"', "'job'"):
            self.assertNotIn(lit, text)


if __name__ == "__main__":
    unittest.main()
