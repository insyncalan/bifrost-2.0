"""P9b-02 gap pins: two mutants of drift.py and drift_job.py that the drift, job, hourly, alias and issue-state tests left alive (they predate the pins PR).
Run: cd engine && python3 -m unittest tests.test_p9b_drift_gaps"""
import json
import os
import tempfile
import unittest

from bifrost import drift, drift_job, dume

T0 = 1_795_000_000


class Transport:
    def __init__(self, board, states):
        self._board, self._states = board, states

    def board(self):
        return self._board

    def issue_states(self, tickets):
        return self._states

    def github_facts(self, since):
        return []


class Gaps(unittest.TestCase):
    def test_1_a_card_missing_from_the_board_is_ordered_with_the_v_prefix_on_the_release(self):
        got = drift.board_vs_ledger({}, {"1712": {"stage": "2", "release": "1.4", "seq": 3}}, T0)
        values = {f["field"]: f["value"] for f in got["fixes"]}
        self.assertEqual(values, {"status": "2 Build", "release": "v1.4"})      # the board's Release names carry the v, the ledger's do not

    def test_2_exactly_one_issue_state_not_read_is_one_not_checked_line(self):
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(os.path.join(d, "l.db"), now=lambda: T0, alert=lambda a: None)
            self.addCleanup(gw.close)
            gw.append({"ticket": "1712", "seq": 1, "source": "engine", "source_id": "1712-1", "event": {"kind": "TICKET_CREATED"}, "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": T0})
            log = os.path.join(d, "drift.jsonl")
            drift_job.run_hour(Transport({"1": {"status": "0 Backlog", "release": None}}, {}), gw, log, T0, lambda x: None)      # 1712 has no card and its state came back empty
            with open(log, encoding="utf-8") as f:
                lines = [json.loads(x) for x in f if x.strip()]
        text = [l["line"] for l in lines if "line" in l]
        self.assertEqual(text, ["NOT CHECKED: the state of 1 issues that are not on the board was not read, they stay unexplained"])


if __name__ == "__main__":
    unittest.main()
