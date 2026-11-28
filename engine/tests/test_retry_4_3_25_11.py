"""Lang's list 6 (25-11): D1 a CLI command undone through ANY door is a new command the next time, not "already applied"; D6 an import that stopped between a row and its facts is completed by the retry;
D7 a row that changes and changes back is imported each time; D8 a cut started again under the same name is alerted again. D2 and D3 (one key per order or per op) are not built: to be ruled.
LIMIT: the same command that arrives LATE, after it was undone on purpose, cannot be told from a new one."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
EXP = "4000000000"
CMDS = {"own": (["own", "1500", "cap", "--by", "w"], [("OWNER_SET", {"owner": "stark"})]),
        "release": (["release", "1500", "1.3.9", "--by", "w"], [("RELEASE_SET", {"release": "none"})]),
        "dispose": (["dispose", "1500", "shipped", "--ref", "f", "--reason", "r", "--by", "w"], [("DISPOSED", {"disposition": "superseded", "ref": "g", "reason": "x"})]),
        "verdict": (["verdict", "1500", "DONE", "--ref", "f", "--by", "w"], [("VERDICT", {"value": "PARTIAL", "ref": "g"})]),
        "sizereason": (["sizereason", "1500", "--reason", "big", "--by", "w"], [("SIZE_REASON", {"clear": True})]),
        "pin": (["correct", "1500", "3", "--reason", "k", "--by", "w", "--pin", "--expires", EXP], [("UNPIN", {"reason": "u"})])}


class D1(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(XT(3).log):
            self.send(by, ev, f"o{n}", ts)
        self.now = 1_700_100_000

    def send(self, by, ev, ref, ts):
        r = ledger.submit(self.con, {"ticket": "1500", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)
        assert r["status"] == "accepted", r

    def cli(self, argv):
        self.now += 60
        out = []
        return cli.main(list(argv) + ["--apply"], con=self.con, engine=XE, out=out.append, now=self.now), " ".join(out)

    def n(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def ctx(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]







class Import(unittest.TestCase):
    R = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s"}
    M = {"row": 9, "stage": 7, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s", "pr": 5}

    def ctx(self, con):
        return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]

    def kinds(self, con):
        return [json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events ORDER BY seq")]


class D8(unittest.TestCase):
    def test_the_same_cut_name_started_again_is_alerted_again_and_each_start_once(self):
        con = db.migrate(db.connect())
        t = XT(7)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        now = t.ts
        for k in range(2):
            now += H
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "CUT_STARTED", "cut": "v1.3.12"}, "signed_by": "Head", "order_ref": f"c{k}", "ts": now}, XE)["status"], "accepted")
            for h in (6, 7, 9):
                scheduler.run_once(con, now + h * H, XE)
            now += 10 * H
            ledger.submit(con, {"ticket": "T", "event": {"kind": "CUT_DONE"}, "signed_by": "Head", "order_ref": f"d{k}", "ts": now}, XE)
        self.assertEqual([json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events")].count("CUT_ALERT"), 2)


if __name__ == "__main__":
    unittest.main()
