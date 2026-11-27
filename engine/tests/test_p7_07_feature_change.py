"""P7-07: `feature-change ROW --by ROLE --reason TEXT --db FILE [--head SHA] [--apply]` takes the specialist's report that a fix needs a real feature change.
Without --apply nothing is written (dry run). With --apply the FEATURE_CHANGE_NEEDED envelope goes to the outbox of the ledger file (dume.queue_out); the replay holds the row (T23).
Run: cd engine && python3 -m unittest tests.test_p7_07_feature_change"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
H = "b" * 40


class FeatureChange(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate, feature_change_cmd
        self.dume, self.cmd = dume, feature_change_cmd
        self.dir = tempfile.TemporaryDirectory(prefix="p707-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.n = T0, 0
        self.gw = dume.Gateway(self.path, now=lambda: self.now, decide=engine_gate.decide)
        self.addCleanup(self.gw.close)

    def put(self, ticket, kind, **body):
        self.n += 1
        self.now += 60
        got = self.gw.append({"ticket": ticket, "seq": self.gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.n), "event": dict(body, kind=kind),
                              "actor": "dume-bot", "role": "Engine", "ts": self.now})
        self.assertEqual(got["status"], "accepted", got)

    def to_rework(self, ticket="1712"):
        self.put(ticket, "TICKET_CREATED")
        for kind, body in (("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGE_FAILED", {})):
            self.put(ticket, kind, **body)

    def run_cmd(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.cmd.main(list(argv), now=self.now)
        return code, out.getvalue()

    def outbox(self):
        con = self.gw.con
        return con.execute("SELECT count(*) FROM outbox").fetchone()[0]

    def test_1_dry_run_names_the_notice_and_writes_nothing(self):
        self.to_rework()
        code, out = self.run_cmd("1712", "--by", "Merge specialist", "--reason", "needs a new setting", "--db", self.path, "--head", H)
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertIn("Wanda", out)
        self.assertIn("Alan", out)
        self.assertEqual(self.outbox(), 0)

    def test_2_apply_queues_one_envelope_and_the_replay_holds_the_row(self):
        self.to_rework()
        code, out = self.run_cmd("1712", "--by", "Merge specialist", "--reason", "needs a new setting", "--db", self.path, "--head", H, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.outbox(), 1)
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"]), (1, 0), res)
        row = self.gw.con.execute("SELECT stage, sub_state, work_state FROM ticket_state WHERE ticket = '1712'").fetchone()
        self.assertEqual(tuple(row), (4, "rework", "hold"))
        ev = json.loads(self.gw.con.execute("SELECT body FROM event_log WHERE ticket = '1712' ORDER BY id DESC LIMIT 1").fetchone()[0])
        self.assertEqual((ev["kind"], ev["why"], ev["head_sha"]), ("FEATURE_CHANGE_NEEDED", "needs a new setting", H))

    def test_3_the_same_report_twice_is_one_envelope(self):
        self.to_rework()
        a = ("1712", "--by", "Merge specialist", "--reason", "needs a new setting", "--db", self.path, "--apply")
        self.assertEqual(self.run_cmd(*a)[0], 0)
        code, out = self.run_cmd(*a)
        self.assertEqual(code, 0, out)
        self.assertIn("already", out)
        self.assertEqual(self.outbox(), 1)

    def test_4_refused_and_nothing_written(self):
        self.to_rework()
        self.put("1800", "TICKET_CREATED")                                    # a row that is not in Rework
        base = ["--db", self.path, "--apply"]
        cases = {
            "empty reason": ["1712", "--by", "Merge specialist", "--reason", "  "] + base,
            "no reason": ["1712", "--by", "Merge specialist"] + base,
            "a person's name": ["1712", "--by", "Thor", "--reason", "x"] + base,
            "a decider role": ["1712", "--by", "Alan", "--reason", "x"] + base,
            "no row number": ["abc", "--by", "Merge specialist", "--reason", "x"] + base,
            "row not in the ledger": ["9999", "--by", "Merge specialist", "--reason", "x"] + base,
            "row not in Rework": ["1800", "--by", "Merge specialist", "--reason", "x"] + base,
            "short head": ["1712", "--by", "Merge specialist", "--reason", "x", "--head", "abc"] + base,
        }
        for name, argv in cases.items():
            code, out = self.run_cmd(*argv)
            self.assertEqual(code, 1, (name, out))
            self.assertIn("REFUSED", out, name)
        self.assertEqual(self.outbox(), 0)

    def test_5_a_ledger_that_is_not_there_is_not_checked_and_not_made(self):
        missing = os.path.join(self.dir.name, "nope.db")
        code, out = self.run_cmd("1712", "--by", "Merge specialist", "--reason", "x", "--db", missing, "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertFalse(os.path.exists(missing))


if __name__ == "__main__":
    unittest.main()
