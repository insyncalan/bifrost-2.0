"""P9b shadow sink: the shadow file of the hourly script (what the drift check WOULD have done) gets one run record per run and survives a torn last line.
Fixtures only: no network, no token, no board. Run: cd engine && python3 -m unittest tests.test_p9b_shadow_sink"""
import json
import os
import tempfile
import unittest

from bifrost import hourly
from tests.test_p9b_hourly import Http, T0


def lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().split("\n")


class ShadowSink(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b-sink-")
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        self.ledger, self.drift, self.shadow, self.state = (os.path.join(d, n) for n in ("l.db", "drift.jsonl", "shadow.jsonl", "state.json"))
        self.argv = ["--ledger", self.ledger, "--drift-log", self.drift, "--shadow", self.shadow, "--state", self.state]
        self.env = {"BIFROST_GH_TOKEN": "tok-fixture"}

    def run_it(self, now=T0, env=None):
        return hourly.main(self.argv, http=Http(), env=self.env if env is None else env, now=lambda: now)

    def records(self):
        out = []
        for l in lines(self.shadow):
            try:
                o = json.loads(l)
            except ValueError:      # a torn line is not a record
                continue
            if o.get("kind") == "RUN":
                out.append(o)
        return out

    def test_1_a_run_leaves_one_run_record_now_and_exit(self):
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.records(), [{"kind": "RUN", "now": T0, "exit": 0}])

    def test_2_each_run_adds_one_record_and_none_is_rewritten(self):
        self.run_it(T0)
        self.run_it(T0 + 3600)
        self.assertEqual([(r["now"], r["exit"]) for r in self.records()], [(T0, 0), (T0 + 3600, 0)])

    def test_3_a_torn_last_line_stays_on_its_own_line_and_the_next_run_parses(self):
        with open(self.shadow, "w", encoding="utf-8") as f:
            f.write('{"kind": "ALERT", "text": "cut o')        # a crash in the middle of a write: no newline
        self.run_it()
        got = [l for l in lines(self.shadow) if l.strip()]
        self.assertEqual(got[0], '{"kind": "ALERT", "text": "cut o')
        self.assertEqual(self.records(), [{"kind": "RUN", "now": T0, "exit": 0}])
        self.assertEqual(len(got), 2)

    def test_4_no_token_writes_no_record_and_no_shadow_file(self):
        self.assertEqual(self.run_it(env={}), 2)
        self.assertFalse(os.path.exists(self.shadow))

    def test_5_the_sink_module_writes_sorted_json_lines_and_reads_no_board(self):
        from bifrost import shadow_sink
        p = os.path.join(self.dir.name, "s.jsonl")
        with shadow_sink.Sink(p) as s:
            s.emit({"b": 1, "a": 2})
            s.run_record(T0, 0)
        self.assertEqual(lines(p), ['{"a": 2, "b": 1}', json.dumps({"exit": 0, "kind": "RUN", "now": T0}), ""])

    def test_run_record_writes_the_exit_it_is_given(self):
        from bifrost import shadow_sink
        p = os.path.join(self.dir.name, "r.jsonl")
        with shadow_sink.Sink(p) as s:
            s.run_record(100, 2)
        self.assertEqual(lines(p), [json.dumps({"exit": 2, "kind": "RUN", "now": 100}, sort_keys=True), ""])


if __name__ == "__main__":
    unittest.main()
