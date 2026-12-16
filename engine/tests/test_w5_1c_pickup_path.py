"""W5-1c: the pick-up path (design v2.0, Stage 1 -> 2). The ledger takes PICKUP_REQUESTED in stage 1 (stays 1) and BRANCH_CREATED in stage 2 (stays 2);
tools/pickup_path.py gathers the facts of a row, records the pickup, runs the entry check and, on a pass, orders the branch through Dum-E and records BRANCH_CREATED.
Dry run is the default and writes nothing."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pickup_path as pp  # noqa: E402
from bifrost import db, decide, ledger  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402

HEAD = "c" * 40
QUOTE = "finish the build of Bifrost ... start development on all of the items in Active Sprint"
BODY = "## Five items\nSize: S\nSplit: none\nRisk: none\nTest cases:\n" + "".join("%d. case %d | test: test_c%d\n" % (i, i, i) for i in range(1, 6))


def st(state):
    return {"state": state, "work": "active", "done_check_failed": False}


class Rows(unittest.TestCase):
    def test_pickup_is_taken_in_stage_1_and_stays_there(self):
        got = decide.decide(st("1"), {"type": "PICKUP_REQUESTED"})
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "1"), got)

    def test_pickup_is_refused_outside_stage_1(self):
        for s in ("0", "2", "3", "4", "5"):
            self.assertFalse(decide.decide(st(s), {"type": "PICKUP_REQUESTED"})["ok"], s)

    def test_branch_created_is_taken_in_stage_2_and_stays_there(self):
        got = decide.decide(st("2"), {"type": "BRANCH_CREATED"})
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "2"), got)

    def test_branch_created_is_refused_outside_stage_2(self):
        for s in ("0", "1", "3", "4", "5"):
            self.assertFalse(decide.decide(st(s), {"type": "BRANCH_CREATED"})["ok"], s)


def facts_files(d, **kw):
    """Input files for ticket 1388: queue, claims, deps, files, bodies, ready hashes."""
    h = five_items_hash(BODY)
    data = {"queue": ["1388", "1389"], "claims": {"1388": ["cap"], "1389": ["cap"]}, "deps": {"1388": [{"ticket": "1300", "merged": True}], "1389": []},
            "files": {"1388": ["a.py"], "1389": ["b.py"], "1500": ["z.py"]}, "bodies": {"1388": BODY, "1389": BODY}, "ready_hash": {"1388": h, "1389": h},
            "stamps": {"1388": "current", "1389": "current"}, "adds": {"1388": ["new.py"], "1389": ["new2.py"]}, "on_main": ["old.py"]}
    data.update(kw)
    out = {}
    for k, v in data.items():
        p = os.path.join(d, k + ".json")
        if v is not None:
            with open(p, "w") as fh:
                json.dump(v, fh)
            out[k] = p
    return out


class Tool(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        con = db.migrate(db.connect(self.path))
        for t in ("1388", "1389", "1500"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                assert ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, i), "event": e, "actor": "dume", "role": "Dum-E", "ts": i})["status"] == "accepted"
        ledger.submit(con, {"ticket": "1500", "source": "gh", "source_id": "1500-3", "event": {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, "actor": "dume", "role": "Dum-E", "ts": 3})
        con.close()
        self.sent = []

    def client(self, op, payload, key):
        self.sent.append((op, payload, key))
        return {"status": "done"}

    def run_tool(self, tickets=("1388",), submit=False, client=True, **kw):
        files = facts_files(self.d, **kw)
        return pp.run(self.path, list(tickets), head=HEAD, quote=QUOTE, inputs=files, submit=submit, now=1700000000, client=self.client if client else None)

    def kinds(self, t):
        con = db.connect(self.path)
        try:
            return [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]
        finally:
            con.close()

    def failing(self, out):
        return [x["check"] for x in out["rows"][0]["check"]["failing"]]

    def ok_client(self, op, payload, key):
        self.sent.append((op, payload, key))
        return {"status": "done"}

    def test_the_dume_client_has_no_switch_gate(self):
        import types
        calls = []
        fake = types.ModuleType("dume_client")
        fake.switch_on = lambda name: False      # a switch file with no pickup key must change nothing
        fake.send = lambda op, repo, target, payload, by, key, **kw: calls.append((op, repo, payload, key)) or {"status": "done"}
        old = sys.modules.get("dume_client")
        sys.modules["dume_client"] = fake
        try:
            c = pp._dume_client()
            self.assertIsNotNone(c)
            self.assertEqual(c("git.ref.create", {"ref": "refs/heads/row-1", "sha": HEAD}, "k"), {"status": "done"})
        finally:
            if old is None:
                del sys.modules["dume_client"]
            else:
                sys.modules["dume_client"] = old
        self.assertEqual(calls, [("git.ref.create", "code", {"ref": "refs/heads/row-1", "sha": HEAD}, "k")])

if __name__ == "__main__":
    unittest.main()
