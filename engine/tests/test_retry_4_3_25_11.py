"""Lang's list 6 (25-11): D1 a CLI command undone through ANY door is a new command the next time, not "already applied"; D6 an import that stopped between a row and its facts is completed by the retry;
D7 a row that changes and changes back is imported each time; D8 a cut started again under the same name is alerted again. D2 and D3 (one key per order or per op) are not built: to be ruled.
LIMIT: the same command that arrives LATE, after it was undone on purpose, cannot be told from a new one."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, scheduler  # noqa: E402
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

    def test_undone_by_an_event_then_again_is_applied_again_and_a_plain_retry_is_not(self):
        for name, (argv, undo) in CMDS.items():
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.cli(argv)[0], 0)
                held, n = {k: self.ctx()[k] for k in ("owner", "release", "disposition", "verdict", "size_reason", "pinned")}, self.n()
                rc, out = self.cli(argv)
                self.assertEqual((rc, self.n(), "already applied" in out), (0, n, True), "a retry")
                for kind, data in undo:
                    self.now += 60
                    self.send("Head", dict(data, kind=kind), f"u{self.now}", self.now)
                n = self.n()
                rc, out = self.cli(argv)
                self.assertEqual((rc, self.n(), "already applied" in out), (0, n + 1, False), out)
                strip = lambda d: {k: ({a: b for a, b in v.items() if a != "ts"} if isinstance(v, dict) else v) for k, v in d.items()}
                self.assertEqual(strip({k: self.ctx()[k] for k in held}), strip(held))

    def test_unpin_and_size_reason_clear_the_other_way_round(self):
        self.send("Head", {"kind": "PIN", "reason": "a", "expires": int(EXP)}, "p1", self.now)
        u = ["unpin", "1500", "--reason", "u", "--by", "w"]
        self.assertEqual(self.cli(u)[0], 0)
        self.send("Head", {"kind": "PIN", "reason": "b", "expires": int(EXP)}, "p2", self.now + 1)
        self.assertEqual(self.cli(u)[0], 0)
        self.assertIsNone(self.ctx()["pinned"])
        self.send("Head", {"kind": "SIZE_REASON", "reason": "x"}, "s1", self.now + 2)
        c = ["sizereason", "1500", "--clear", "--by", "w"]
        self.assertEqual(self.cli(c)[0], 0)
        self.send("Head", {"kind": "SIZE_REASON", "reason": "y"}, "s2", self.now + 3)
        self.assertEqual(self.cli(c)[0], 0)
        self.assertIsNone(self.ctx()["size_reason"])

    def test_a_retry_with_something_unrelated_in_between_is_still_a_retry(self):
        for name, (argv, _) in CMDS.items():
            self.setUp()
            self.cli(argv)
            self.now += 60
            self.send("FDE", {"kind": "ACTIVITY", "what": "a push"}, f"a{self.now}", self.now)
            n = self.n()
            rc, out = self.cli(argv)
            self.assertEqual((rc, self.n(), "already applied" in out), (0, n, True), name)

    def test_a_late_write_whose_twin_got_in_first_is_already_applied_or_applied_again_if_that_was_undone(self):
        argv, undo = CMDS["own"]
        for undone in (False, True):
            self.setUp()
            n, box = self.n(), []

            class Between:
                versions = XE.versions

                def decide(me, s, by, ev, ts, **k):                                # the dry decide of the CLI: after its read, before its write
                    if not box:
                        box.append(1)
                        self.assertEqual(cli.main(list(argv) + ["--apply"], con=self.con, engine=XE, out=lambda x: None, now=self.now + 1), 0)
                        if undone:
                            self.send("Head", dict(undo[0][1], kind=undo[0][0]), "u", self.now + 2)
                    return XE.decide(s, by, ev, ts, **k)
            out = []
            self.assertEqual(cli.main(list(argv) + ["--apply"], con=self.con, engine=Between(), out=out.append, now=self.now + 60), 0)
            self.assertEqual((self.n(), self.ctx()["owner"], "already applied" in " ".join(out)), (n + (3 if undone else 1), "cap", not undone))

    def test_the_same_pin_with_another_expiry_or_reason_is_a_new_command(self):
        argv, _ = CMDS["pin"]
        self.cli(argv)
        n = self.n()
        other = argv[:-1] + ["4000000001"]
        self.assertEqual((self.cli(other)[0], self.n(), self.ctx()["pinned"]["expires"]), (0, n + 1, 4000000001))


class Import(unittest.TestCase):
    R = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s"}
    M = {"row": 9, "stage": 7, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s", "pr": 5}

    def imp(self, con, row, engine=XE, ts=1_700_000_000):
        return importer.import_rows(con, [row], "f.json", ts, engine, append=True)

    def ctx(self, con):
        return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]

    def kinds(self, con):
        return [json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events ORDER BY seq")]

    def test_d6_a_stop_between_the_row_and_its_fact_is_completed(self):
        class Dies:
            versions = XE.versions

            def decide(self, s, by, ev, ts, **k):
                if ev["kind"] == "MERGE_FACT_IMPORTED":
                    raise RuntimeError("the box went down")
                return XE.decide(s, by, ev, ts, **k)
        con = db.migrate(db.connect())
        with self.assertRaises(RuntimeError):
            self.imp(con, self.M, Dies())
        self.assertIsNone(self.ctx(con)["merged"])
        self.imp(con, self.M)
        self.assertEqual((self.ctx(con)["merged"]["pr"], self.kinds(con)), (5, ["CREATED", "MIGRATED", "MERGE_FACT_IMPORTED"]))
        out = self.imp(con, self.M)
        self.assertEqual((out["duplicate"], out["rejected"], len(self.kinds(con))), (1, [], 3))

    def test_d7_changed_and_changed_back_is_imported_each_time_and_a_repeat_never(self):
        con = db.migrate(db.connect())
        owners = []
        for n, o in enumerate(("cap", "stark", "cap", "cap", "stark", "stark", "cap")):
            self.imp(con, dict(self.R, owner=o), ts=1_700_000_000 + n)
            owners.append(self.ctx(con)["owner"])
        self.assertEqual(owners, ["cap", "stark", "cap", "cap", "stark", "stark", "cap"])
        self.assertEqual(self.kinds(con).count("MIGRATED"), 5)
        before = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], before)

    def test_a_stopped_import_whose_row_we_then_took_over_is_left_alone_and_not_reported_as_rejected(self):
        class Dies:
            versions = XE.versions

            def decide(self, s, by, ev, ts, **k):
                if ev["kind"] == "MERGE_FACT_IMPORTED":
                    raise RuntimeError("the box went down")
                return XE.decide(s, by, ev, ts, **k)
        con = db.migrate(db.connect())
        with self.assertRaises(RuntimeError):
            self.imp(con, self.M, Dies())
        ledger.submit(con, {"ticket": "9", "event": {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "b", "ts": 1_700_000_100}, XE)
        n = len(self.kinds(con))
        out = self.imp(con, self.M, ts=1_700_000_200)
        self.assertEqual((out["duplicate"], out["rejected"], len(self.kinds(con))), (1, [], n))

    def test_a_row_our_own_evidence_took_over_gets_no_old_fact_on_a_retry(self):
        con = db.migrate(db.connect())
        self.imp(con, self.R)
        ledger.submit(con, {"ticket": "9", "event": {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "b", "ts": 1_700_000_100}, XE)
        n = len(self.kinds(con))
        out = self.imp(con, self.R, ts=1_700_000_200)
        self.assertEqual((out["duplicate"], out["rejected"], len(self.kinds(con))), (1, [], n))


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
