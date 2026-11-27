"""P3 sweep: a ticket the SEED put at stage 3 has no read checks, so the stage-3 rungs (hours 1, 2, 4: blocking_checks_have_result) say "not checked" for it: no
QA_CHECK_START_DUE, no QA_CHECK_RERUN_DUE, no ESCALATED. A ticket that is not seeded and has no checks is still judged False (the rule's purpose), and a seeded ticket
that has a `checks` dict is judged by it as before. Temp files only; the ledger is made with bifrost.seed.main, and the sweep only reads it.
LIMIT: the seed's state key `seed` ({"title", "owner"}) is written by the seed's decide on branch p9b-seed-fix, not on this base; the test gives the seed the same key through
a patched seed.decide (as that branch does), so it holds on both. A `checks` dict is put in the state by a stand-in decide (as tests/test_p3_sweep.py does): nothing in the
fold of this base turns QA_CHECK_RESULT into state yet.
Run: cd engine && python3 -m unittest tests.test_p3_sweep_seeded_checks"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import dume, seed, sweep  # noqa: E402

T0, H = 1_795_000_000, 3600
BAD = ("QA_CHECK_START_DUE", "QA_CHECK_RERUN_DUE", "ESCALATED")


def seeding_decide(state, env):
    st = dume.fold(state, env)
    ev = env["event"]
    if ev["kind"] == "SEEDED_FROM_OLD_LEDGER":
        st["seed"] = {"title": ev.get("title") or "", "owner": ev.get("owner") or ""}
    if "checks" in ev:
        st["checks"] = ev["checks"]
    return st


class Seeded(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(prefix="p3s-")
        self.addCleanup(self.d.cleanup)

    def seeded(self, name="a"):
        src, db = os.path.join(self.d.name, name + ".json"), os.path.join(self.d.name, name + ".db")
        rows = [{"row": 1900, "stage": 3, "release": "none", "owner": "x", "hold": "", "pr": None, "title": "t", "src": "x", "ts": T0}]
        Path(src).write_text(json.dumps({"rows": rows}), encoding="utf-8")
        with mock.patch.object(seed, "decide", seeding_decide), redirect_stdout(io.StringIO()):
            self.assertEqual(seed.main([src, "--ledger", db, "--apply"], now=lambda: T0 + 10), 0)
        return db

    def add_checks(self, db, checks):
        gw = dume.Gateway(db, now=lambda: T0 + 20, decide=seeding_decide, backup=False, catch_up=False)
        try:
            got = gw.append({"ticket": "1900", "seq": gw.last_seq("1900") + 1, "source": "engine", "source_id": "1900-checks", "event": {"kind": "QA_CHECK_RESULT", "checks": checks},
                             "actor": "dume-bot", "role": "Engine", "ts": T0 + 20})
            self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def plain(self):
        """A ticket that did not come from the seed: the gateway's own events, a stage-3 clock, no checks."""
        db = os.path.join(self.d.name, "plain.db")
        gw = dume.Gateway(db, now=lambda: T0, backup=False, catch_up=False)
        try:
            for n, (kind, stage) in enumerate((("TICKET_CREATED", 0), ("BRANCH_CREATED", 2), ("BUILD_EXIT_CHECKED", 3)), 1):
                got = gw.append({"ticket": "1901", "seq": n, "source": "engine", "source_id": f"1901-{n}", "event": {"kind": kind}, "actor": "dume-bot", "role": "Engine", "ts": T0, "stage": stage})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()
        return db

    def state(self, db):
        con = sqlite3.connect(db)
        try:
            return json.loads(con.execute("SELECT state FROM ticket_state").fetchone()[0])
        finally:
            con.close()

    def at(self, db, hours):
        return sweep.sweep(db, T0 + hours * H + 60)

    def kinds(self, out):
        return [e["event"]["kind"] for e in out]


class SeededChecks(Seeded):
    def test_s1_a_seeded_stage_3_ticket_with_no_checks_is_not_checked_at_hours_1_2_and_4(self):
        db = self.seeded()
        st = self.state(db)
        self.assertEqual((st["stage"], "seed" in st, "checks" in st), (3, True, False))
        for hours in (1, 2, 4):
            out = self.at(db, hours)
            self.assertEqual([k for k in self.kinds(out) if k in BAD], [], hours)
            ticks = [e for e in out if e["event"]["kind"] == "HOURLY_TICK" and e["event"].get("verify") == "blocking_checks_have_result"]
            self.assertTrue(ticks, hours)
            self.assertEqual({e["result"] for e in ticks}, {"not checked"}, hours)

    def test_s2_a_ticket_not_from_the_seed_with_no_checks_still_gets_the_rungs_and_the_escalation(self):
        db = self.plain()
        self.assertNotIn("seed", self.state(db))
        self.assertIn("QA_CHECK_START_DUE", self.kinds(self.at(db, 1)))
        self.assertIn("QA_CHECK_RERUN_DUE", self.kinds(self.at(db, 2)))
        out = self.at(db, 4)
        esc = [e for e in out if e["event"]["kind"] == "ESCALATED"]
        self.assertEqual([e["event"]["to"] for e in esc], [["Jarvis", "Wanda"]])

    def test_s3_a_seeded_ticket_with_checks_is_judged_by_them_as_before(self):
        res = {}
        for name, checks in (("ok", {"ci": {"result": "pass", "blocking": True}}), ("red", {"ci": {"result": "fail", "blocking": True}}),
                             ("open", {"ci": {"result": None, "blocking": True}})):
            db = self.seeded(name)
            self.add_checks(db, checks)
            res[name] = [k for k in self.kinds(self.at(db, 4)) if k in BAD]
        self.assertEqual(res["ok"], [])
        self.assertEqual(res["red"], [])                                # a fail is a result: the rule asks for a result, not a pass
        self.assertEqual(res["open"], ["QA_CHECK_START_DUE", "QA_CHECK_RERUN_DUE", "ESCALATED"])

    def test_s4_the_same_now_twice_gives_the_same_output(self):
        db = self.seeded()
        for hours in (1, 4):
            self.assertEqual(json.dumps(self.at(db, hours), sort_keys=True), json.dumps(self.at(db, hours), sort_keys=True))


if __name__ == "__main__":
    unittest.main()
