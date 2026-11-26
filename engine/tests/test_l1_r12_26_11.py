"""Lang W1 item 1 (R2-R12, +B1), 26-11. Red tests written from Lang's quoted failure: 'replay: seq 13 of T1 no longer folds: a read needs stage 4 ...' (ledger.py:363-365 raised RuntimeError).
R2 (ALAN 25-11 12:47, M20968): "what cannot be applied stops that ticket only". R12 (ALAN 12:47): "yes, build Lang B" = list the row, may not merge without a fresh scan;
ALAN 14:31 item 7 (WO-M21175): "R12 read before the fresh scan does not count": that point only; the rest of Lang B stays PROVISIONAL [corrected 26-11, Lang 08:11]."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, REQ, XE  # noqa: E402

START = (("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm-1"}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}),
         ("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"}))
PR = ("CI", {"kind": "PR_OPENED", "pr": 3100, "head": H1, "size": 100})
SCAN = ("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
MAP = ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
CHECKS = tuple(("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1}) for n in REQ)
END = (("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1}), ("CI", {"kind": "MERGE_STATE", "state": "clean"}))
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def read(actor):
    return ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)})


EARLY = (*START, PR, SCAN, MAP, *CHECKS, read("reader-1"), *END)            # Lang B: the scan came before the map (code before 05:19 kept it)
USUAL = (*START, PR, MAP, SCAN, *CHECKS, read("reader-1"), *END)


class File:
    """A ledger file as older code wrote it: each event stored with the row older code made (MAP_DRAFTED kept a scan given before it)."""

    def __init__(self):
        self.con, self.ts, self.n, self.st = db.migrate(db.connect()), 1_700_000_000, 0, {}

    def old(self, t, by, ev):
        self.ts, self.n = self.ts + 60, self.n + 1
        was = self.st.get(t)
        st = XE.decide(was, by, ev, self.ts, fold=True)
        if ev["kind"] == "MAP_DRAFTED" and not view(was)["map"]:
            c = view(st)
            c["ci_scan"] = view(was)["ci_scan"]
            c["stage"], c["blocked_by"] = XE.derive(st)
        self.st[t] = st
        self.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,'{}',?,?)",
                         (t, db.canon(ev), by, f"{t}-old-{self.n}", self.ts, f"S{view(was)['stage']}" if was else None, f"S{view(st)['stage']}"))
        self.con.execute(ledger._UPSERT, ledger.row_for(t, st))
        return self

    def log(self, t, events):
        for by, ev in events:
            self.old(t, by, ev)
        return self

    def raw(self, t, ev):
        """An accepted event that no machine can apply (a kind that does not exist)."""
        self.ts += 60
        return self.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets) VALUES (?,?,'Head',?,?,'{}')", (t, db.canon(ev), f"{t}-raw-{self.ts}", self.ts)).lastrowid

    def do(self, t, by, ev):
        self.ts, self.n = self.ts + 60, self.n + 1
        r = ledger.submit(self.con, {"ticket": t, "event": ev, "signed_by": by, "order_ref": f"{t}-new-{self.n}", "ts": self.ts}, XE)
        return None if r["status"] == "accepted" else r["reason"]

    def s(self, t):
        return view(ledger.load_state(self.con, t))

    def seq(self, t, kind):
        return self.con.execute("SELECT seq FROM events WHERE ticket=? AND json_extract(event,'$.kind')=? ORDER BY seq", (t, kind)).fetchone()[0]


class R2ThatTicketOnly(unittest.TestCase):
    def test_c1_c2_the_rebuild_goes_on_and_the_ticket_is_kept_with_its_place(self):
        f = File().log("T1", USUAL).log("T2", USUAL)
        seq = f.raw("T1", {"kind": "NO_SUCH_KIND"})
        was = f.con.execute("SELECT snapshot FROM tickets WHERE ticket='T1'").fetchone()[0]
        try:
            ledger.rebuild(f.con, XE)
        except RuntimeError as e:
            self.fail(f"C1: the whole rebuild stopped: {e}")
        self.assertEqual(f.s("T2")["stage"], 5)                                                        # C1: the other ticket is rebuilt
        row = readapi.ticket(f.con, "T1")
        self.assertIn(f"seq {seq}", row["blocked_by"] or "")                                           # C2: the place is said
        self.assertIn("no longer folds", row["blocked_by"] or "")
        self.assertEqual(view(__import__("json").loads(was))["stage"], f.s("T1")["stage"])            # C2: the stored row kept
        self.assertEqual([r["ticket"] for r in readapi.rule_changed(f.con)], ["T1"])                 # C2: listed


class R12LangB(unittest.TestCase):
    def rebuilt(self):
        f = File().log("T1", EARLY).log("T2", USUAL)
        try:
            ledger.rebuild(f.con, XE)
        except RuntimeError as e:
            self.fail(f"C3: Lang's failure: {e}")
        return f

    def test_c3_listed_and_the_rebuild_goes_on(self):
        f = self.rebuilt()
        listed = [x for x in f.s("T1").get("rule_changed") or [] if x.get("what") == "scan"]
        self.assertEqual([x["seq"] for x in listed], [f.seq("T1", "MAP_DRAFTED")])
        self.assertEqual(ledger.load_state(f.con, "T1")["status"], "active")
        self.assertEqual((f.s("T2")["stage"], f.s("T2").get("rule_changed") or []), (5, []))
        self.assertIn("T1", [r["ticket"] for r in readapi.rule_changed(f.con)])

    def test_c4_no_merge_without_a_fresh_scan(self):
        f = self.rebuilt()
        self.assertIsNotNone(f.do("T1", "Head", dict(MERGE)))
        self.assertIn("scan after the map", f.s("T1")["blocked_by"] or "")

    def test_c5_the_read_before_the_fresh_scan_does_not_count(self):
        f = self.rebuilt()
        self.assertIsNone(f.do("T1", *SCAN))
        self.assertIsNotNone(f.do("T1", "Head", dict(MERGE)))                                          # the old read does not count
        self.assertEqual(f.s("T1")["stage"], 5)
        self.assertIsNone(f.do("T1", *read("reader-8")))
        self.assertIsNone(f.do("T1", "Head", dict(MERGE)))
        self.assertEqual(f.s("T1")["stage"], 6)

    def test_c5_a_read_after_the_map_but_before_the_fresh_scan_does_not_count_either(self):
        f = self.rebuilt()
        self.assertIsNone(f.do("T1", *read("reader-7")))
        self.assertIsNone(f.do("T1", *SCAN))
        self.assertIsNotNone(f.do("T1", "Head", dict(MERGE)))

    def test_c6_the_usual_order_is_not_listed_and_merges(self):
        f = self.rebuilt()
        self.assertIsNone(f.do("T2", "Head", dict(MERGE)))
        self.assertEqual(f.s("T2")["stage"], 6)


if __name__ == "__main__":
    unittest.main()
