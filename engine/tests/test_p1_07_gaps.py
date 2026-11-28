"""P1-07 gap tests: what bifrost.hourly_checks.run does with the self-check result, beyond tests.test_p1_07_08_hourly.
Real temp ledger and real ledger_check.selfcheck; the gateway watch is a Mock; no sleep.
Run: cd engine && python3 -m unittest tests.test_p1_07_gaps"""
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from bifrost import dume, hourly_checks, ledger_check
from tests.test_p1_ledger_gateway import env

H = 1_795_000_000 // 3600
T0 = H * 3600 + 60
HOUR = 3600


class SelfCheckGaps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p107g-")
        self.addCleanup(self.dir.cleanup)
        self.ledger = os.path.join(self.dir.name, "l.db")
        gw = dume.Gateway(self.ledger, now=lambda: T0)
        gw.append(env())
        gw.close()
        self.sent, self.said, self.gw = [], [], mock.Mock()

    def go(self, now=T0, state=None, path="ledger", gw=None):
        state = {} if state is None else state
        failed = hourly_checks.run(gw or self.gw, self.ledger if path == "ledger" else path, state, now, self.sent.append, say=self.said.append)
        return state, failed

    def set_stage(self, n):
        c = sqlite3.connect(self.ledger)
        c.execute("UPDATE ticket_state SET stage = ?", (n,))
        c.commit()
        c.close()

    def test_p1_07_gaps(self):
        # clean hour: the one OK line is the real head line, the state keeps the hour, nothing is sent, the run returns no failure
        real = ledger_check.selfcheck(self.ledger)
        state, failed = self.go()
        self.assertEqual(self.said, ["self-check OK: " + real["lines"][0]])
        self.assertIn("1 event(s)", self.said[0])
        self.assertEqual((self.sent, failed, state["selfcheck"]), ([], [], {"hour": H}))
        self.gw.watch.assert_called_once_with(T0)

        # hour edges: the last second of the hour is the same hour, a fractional time too, the next second is the next hour
        with mock.patch.object(ledger_check, "selfcheck", wraps=ledger_check.selfcheck) as s:
            st = {}
            self.go(H * 3600, st)
            self.go(H * 3600 + 3599, st)
            self.go(H * 3600 + 3599.9, st)
            self.assertEqual((s.call_count, st["selfcheck"]["hour"]), (1, H))
            self.go((H + 1) * 3600, st)
            self.assertEqual((s.call_count, st["selfcheck"]["hour"]), (2, H + 1))

        # a problem: one ALERT with the full field set; two problem lines joined by "; "; the told marker is the sha256 of the lines
        gw2 = dume.Gateway(self.ledger, now=lambda: T0)
        gw2.append(env(ticket="1713"))
        gw2.close()
        self.set_stage(5)
        real = ledger_check.selfcheck(self.ledger)
        self.assertEqual(real["code"], 1)
        self.assertEqual(len(real["lines"]), 2, real["lines"])
        self.sent.clear()
        self.said.clear()
        state, failed = self.go()
        told = hashlib.sha256(json.dumps(real["lines"]).encode()).hexdigest()
        self.assertEqual(self.sent, [{"kind": "ALERT", "key": "selfcheck:" + told[:12], "hour": H,
                                      "line": "ledger self-check found a problem: " + "; ".join(real["lines"])}])
        self.assertEqual(state["selfcheck"], {"hour": H, "told": told})
        self.assertEqual((self.said, failed), ([], []))

        # code 2 between two problem hours: NOT CHECKED with its fields, no key, no OK, the told marker survives so the same problem is not told again
        st = {"selfcheck": dict(state["selfcheck"], hour=H)}
        self.sent.clear()
        with mock.patch.object(ledger_check, "selfcheck", return_value={"code": 2, "lines": ["a", "b"]}) as s:
            st, _ = self.go(T0 + HOUR, st)
            self.go(T0 + HOUR + 60, st)          # same hour: not tried again
            self.assertEqual(s.call_count, 1)
        self.assertEqual(self.sent, [{"kind": "SELFCHECK", "hour": H + 1, "line": "NOT CHECKED: a; b"}])
        self.assertEqual(st["selfcheck"]["told"], told)
        self.assertEqual(self.said, [])
        self.sent.clear()
        self.go(T0 + 2 * HOUR, st)
        self.assertEqual(self.sent, [], "the same problem after a not-checked hour is not told twice")

        # a real unreadable ledger path: NOT CHECKED, never OK, no alert
        self.sent.clear()
        self.said.clear()
        self.go(T0 + 5 * HOUR, {}, path=os.path.join(self.dir.name, "gone.db"))
        self.assertEqual([x["kind"] for x in self.sent], ["SELFCHECK"], self.sent)
        self.assertTrue(self.sent[0]["line"].startswith("NOT CHECKED: "), self.sent)
        self.assertEqual(self.said, [])

        # the queue watch runs also when the ledger path is missing, and a watch that raises is a NOT CHECKED text while the self-check still ran
        gw = mock.Mock()
        _, failed = self.go(T0, {}, path=None, gw=gw)
        gw.watch.assert_called_once_with(T0)
        self.assertEqual(len(failed), 1, failed)
        self.assertIn("no ledger path given", failed[0])
        bad = mock.Mock()
        bad.watch.side_effect = RuntimeError("boom")
        self.said.clear()
        _, failed = self.go(T0 + 9 * HOUR, {}, gw=bad)
        self.assertEqual(failed, ["NOT CHECKED: queue watch failed (boom); it is tried again next hour"])
        self.assertEqual(len(self.said) + len([x for x in self.sent if x["hour"] == H + 9]), 1)

    def test_p1_07_gaps_told_again_after_clean_hour(self):
        # hour 1 problem: ALERT; hour 2 same problem: told already, none; hour 3 clean: OK line, no alert, told marker gone; hour 4 same problem: ALERT again, same key
        c = sqlite3.connect(self.ledger)
        good = c.execute("SELECT stage FROM ticket_state").fetchone()[0]
        c.close()
        self.set_stage(5)
        st = {}
        self.go(T0, st)
        self.assertEqual([x["kind"] for x in self.sent], ["ALERT"])
        key = self.sent[0]["key"]
        self.assertIn("told", st["selfcheck"])
        self.go(T0 + HOUR, st)
        self.assertEqual(len(self.sent), 1)
        self.set_stage(good)
        self.said.clear()
        self.go(T0 + 2 * HOUR, st)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.said), 1)
        self.assertTrue(self.said[0].startswith("self-check OK: "))
        self.assertNotIn("told", st["selfcheck"])
        self.assertEqual(st["selfcheck"]["hour"], H + 2)
        self.set_stage(5)
        self.go(T0 + 3 * HOUR, st)
        self.assertEqual([x["kind"] for x in self.sent], ["ALERT", "ALERT"])
        self.assertEqual(self.sent[1]["key"], key)
        self.assertEqual(self.sent[1]["hour"], H + 3)


if __name__ == "__main__":
    unittest.main()
