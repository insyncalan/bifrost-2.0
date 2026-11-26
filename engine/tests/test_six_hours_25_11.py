"""25-11 13:14, Jarvis, tests only (scheduler.py due(), the ruled hours of Building: BUILDER.json stage_hours 2 = [2, 5, 6]): at exactly 6 h what is said is the decision: no review (DEEP_DIVE) any more, also when the 5 h one was not done. As built."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import scheduler  # noqa: E402

S, H = 1_700_000_000, 3600


def due(el, done, sh):
    flags = {} if done is None else {"sched_step": done}
    st = {"exists": True, "closed": None, "held": None, "stage": 2, "stage_since": S, "flags": flags, "builder": {"actor": "fde-9"}, "work_state": "active", "evidence_ts": S + el, "build_logs": []}
    return [(e["event"]["kind"], e["event"].get("step")) for e in scheduler.due("T1", st, S + el, hours={2: sh} if sh else None, stall={}) if e["event"]["kind"] in ("DEEP_DIVE", "BUILD_NOT_CHECKED")]


class SixHours(unittest.TestCase):
    def test_no_review_from_the_decision_on(self):
        self.assertEqual(scheduler.file_stage_hours()[2], [2, 5, 6])
        for done in (None, -1, 0):
            for sh, at in ((None, 6 * H), ([2, 5, 6], 6 * H), ([1, 2, 3], 3 * H)):
                self.assertEqual(due(at - 1, done, sh), [("DEEP_DIVE", 1)], (done, sh))                # one second before: the 5 h one is owed
                for late in (0, 1, 3600):
                    self.assertEqual(due(at + late, done, sh), [("BUILD_NOT_CHECKED", None)], (done, sh, late))


if __name__ == "__main__":
    unittest.main()
