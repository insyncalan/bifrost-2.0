"""R9c Q2, ruled: Jarvis 26-11 07:38 (WO-M22720, Bifrost HEAD): "R9c Q2: YES, a held, waiting or paused row gets no read (sweeps skip it; ledger plan :197 'pause every clock')."
The read is the EVIDENCE_READ of R9c (785638e, PROVISIONAL, Wanda 26-11 03:41). 'Paused' in the code: the sweep paused by the circuit breaker (SWEEP_PAUSED, scheduler.sweep_rests) and a
held row ("A held ticket is paused", scheduler.py docstring). Q1 (past-dated evidence told late) is NOT ruled: nothing here is about its dating; Lang's S+6h tests are not touched. [26-11 11:27 Dubai: STALE label, ruled final: Alan 26-11 ~09:22 Q26 = R9c Q1 (Wanda WO-M22992): 'No: only evidence dated ahead; past-dated evidence keeps its own date' (leads/Lang-r9q1-6a3ee89-26-11.md:6); Lang stale-labels-6a3ee89]
Held and waiting: the sweep skipped them already (scheduler.due) and the door refused them already (machine.mjs D2 check, core.mjs EVIDENCE_READ): pinned here.
Paused: the sweep skipped it already (run_once, twice); the door accepted a hand-sent EVIDENCE_READ while the sweep was paused: now refused (ledger.submit)."""
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, rulesets, scheduler  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from test_breaker_item6_25_11 import ON, folder  # noqa: E402
from test_clocks_r9_r10_25_11 import B, H, HOLD, WAIT  # noqa: E402
from test_evidence_ahead_25_11 import LOG, PUSH  # noqa: E402
from test_l6_r9c_b_26_11 import mark, reads  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

SWEEPS = (6, 6.5, 7, 9, 12)                                              # every one of them, without the stay, would read the push dated 1000 h (test_l6_r9c_b: the 6 h sweep does)


def rejected(con):
    return [r for (r,) in con.execute("SELECT reason FROM rejected ORDER BY rowid")]


def owed_kinds(t, h):
    return [e["event"]["kind"] for e in scheduler.due("T", t.s, t.sec(h))]


class HeldAndWaiting(unittest.TestCase):
    def stay(self, ev):
        t = B(("log", 2), ("log", 5))
        self.assertEqual(t.at("Head", dict(ev), 5.5), "accepted")
        t.add(("push", 1000))
        for h in SWEEPS:
            self.assertNotIn("EVIDENCE_READ", owed_kinds(t, h), (ev["kind"], h))      # the sweep does not ask for it
            t.hour(h)
        self.assertEqual((reads(t), rejected(t.con)), ([], []), ev["kind"])      # none written, none sent and refused (a refusal counts for the breaker)
        return t

    def test_a_held_row_gets_no_read(self):
        t = self.stay(HOLD)
        self.assertEqual(t.at("Scheduler", mark(t, 12.5, 1000), 12.5), "rejected")      # sent by hand: the door refuses it
        self.assertEqual(rejected(t.con), ["EVIDENCE_READ: the ticket is on hold, its clocks are paused"])
        self.assertEqual(t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 13), "accepted")
        t.hour(13.5)
        self.assertEqual(reads(t), [("Scheduler", 13.5, "T", 1000.0, 13.5)])      # control: the first sweep after the clear reads it

    def test_a_waiting_row_gets_no_read(self):
        t = self.stay(WAIT)
        self.assertEqual(t.at("Scheduler", mark(t, 12.5, 1000), 12.5), "rejected")
        self.assertEqual(rejected(t.con), ["a held or waiting build is not decided: no sweep reads its evidence"])
        self.assertEqual(t.at("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"}, 13), "accepted")
        for h in (13.5, 16.5, 18.5, 19, 19.5):
            t.hour(h)
        self.assertEqual(reads(t), [("Scheduler", 19.0, "T", 1000.0, 19.0)])      # control: 6 h of building after the clear of the wait (R9c-b), then read


class Paused(unittest.TestCase):
    """The sweep paused by the breaker (BUILDER.json circuit_breaker, OFF in the shipped files; N=3 / 1 h in a COPY, as test_breaker_item6_25_11). The pause is carried by another row, P."""

    @classmethod
    def setUpClass(cls):
        cls.dir = folder(ON)
        cls.eng = XEngine(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.eng.close()
        shutil.rmtree(cls.dir, True)

    def setUp(self):
        p = mock.patch.object(rulesets, "RULESETS", self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.con, self.n, self.e = db.migrate(db.connect()), 0, XT(2).s["stage_since"]
        for by, ev, ts in XT(2).log:
            self.assertEqual(self.send("T", by, ev, ts), "accepted")
        for by, ev, h in (("CI", LOG, 2), ("CI", LOG, 5), ("FDE", PUSH, 1000)):
            self.assertEqual(self.send("T", by, dict(ev), self.sec(h)), "accepted")
        for by, ev, ts in XT(4).log:
            self.assertEqual(self.send("P", by, ev, ts), "accepted")

    def sec(self, h):
        return self.e + round(h * H)

    def send(self, ticket, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"q{self.n}", "ts": int(ts)}, self.eng)["status"]

    def pause(self, h):
        self.assertEqual(self.send("P", "Scheduler", {"kind": "SWEEP_PAUSED", "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["A", "B", "C"]}, self.sec(h)), "accepted")
        self.assertEqual([r["ticket"] for r in readapi.sweep_paused(self.con)], ["P"])

    def resume(self, h):
        self.assertEqual(self.send("P", "Head", {"kind": "SWEEP_RESUMED", "reason": "r"}, self.sec(h)), "accepted")

    def read(self, h):
        return {"kind": "EVIDENCE_READ", "row": "T", "evidence_ts": self.sec(1000), "sweep_ts": self.sec(h), "since": self.e, "stage": 2}

    def test_a_paused_sweep_writes_no_read_and_after_the_resume_it_does(self):
        self.pause(5.75)
        for h in SWEEPS:
            res = scheduler.run_once(self.con, self.sec(h), self.eng)
            self.assertEqual((res["emitted"], res.get("paused")), (0, ["P"]), h)
        self.assertEqual((reads(self), rejected(self.con)), ([], []))
        self.resume(12.25)
        scheduler.run_once(self.con, self.sec(12.5), self.eng)
        self.assertEqual(reads(self), [("Scheduler", 12.5, "T", 1000.0, 12.5)])      # control: the first sweep after the resume reads it

    def test_a_pause_that_lands_between_the_read_and_the_write_stops_the_read(self):
        landed = []

        def between():
            if not landed:
                landed.append(1)
                self.pause(6)
        res = scheduler.run_once(self.con, self.sec(6), self.eng, between=between)      # rows P, T in that order: the pause lands before T's envelopes are sent
        self.assertEqual((res.get("paused"), reads(self), rejected(self.con)), (["P"], [], []))

    def test_the_door_refuses_a_read_while_the_sweep_is_paused(self):
        """New with R9c Q2 (Jarvis 26-11 07:38): on b6682c5 this read, sent by hand while the sweep was paused, was ACCEPTED (and counted the push at 9.25 h)."""
        self.pause(5.75)
        self.assertEqual(self.send("T", "Scheduler", self.read(9.25), self.sec(9.25)), "rejected")
        self.assertEqual(rejected(self.con), ["EVIDENCE_READ: sweep breaker paused (on P): no sweep reads evidence until SWEEP_RESUMED"])
        self.assertEqual(reads(self), [])
        self.resume(9.5)
        self.assertEqual(self.send("T", "Scheduler", self.read(9.75), self.sec(9.75)), "accepted")      # control: the same read after the resume
        self.assertEqual(reads(self), [("Scheduler", 9.75, "T", 1000.0, 9.75)])

    def test_the_refusal_is_the_doors_only_a_rebuild_folds_the_log(self):
        self.send("T", "Scheduler", self.read(6), self.sec(6))           # read before the pause
        self.pause(6.5)
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, self.eng)
        self.assertEqual([tuple(r) for r in self.con.execute("SELECT * FROM tickets")], was)
        self.assertEqual(reads(self), [("Scheduler", 6.0, "T", 1000.0, 6.0)])


if __name__ == "__main__":
    unittest.main()
