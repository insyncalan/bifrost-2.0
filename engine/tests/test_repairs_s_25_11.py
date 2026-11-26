"""25-11 14:15, the readers of the repairs (s45 to s50) and of R4 (s60): repairs of fc61a44, bfb6851, 12b94c5, af7e921 and 3d6b1c1. A log of older code that dropped a part by TWO namings (ruling g, with no mark) folds as it did; a push told while the row holds a CLOSED PR is of the next PR, not of the closed one;
a not-planned look of an older log (no mark) folds as it did; a withdrawal ends the mark of a tag to be checked again, as it did before; a row that was closed is not "quiet" for the time it was shut (R4; READING: its reopening is activity); `pr: null` of an alarm is no PR, in the machine too."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

H3 = "c" * 40
REOPEN = {"kind": "REOPEN"}


def unmark(con, key):
    """The same log with no mark, as older code wrote it, in a new ledger."""
    new = db.migrate(db.connect())
    for r in con.execute("SELECT * FROM events ORDER BY seq").fetchall():
        ev = {k: v for k, v in json.loads(r["event"]).items() if k != key}
        put(new, r["signed_by"], ev, r["order_ref"], r["ts"], r["rulesets"], r["from_state"], r["to_state"])
    return new


def put(con, by, ev, ref, ts, rulesets="{}", was="S7", now="S7"):
    con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", db.canon(ev), by, ref, ts, rulesets, was, now))


def merged(t, pr, head, reader):
    """The row's next PR up to its merge: the reason it stops, or None."""
    for by, ev in (("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}), ("CI", {"kind": "CI_SCAN_GREEN", "head": head}),
                   *[("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")], ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}),
                   ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", {"kind": "MERGED", "head": head, "merge_sha": pr * 1 and f"{pr:040d}"})):
        why = t.do(by, ev)
        if why:
            return why
    return None


class DroppedTwice(unittest.TestCase):
    def test_an_old_log_that_named_the_parts_twice(self):
        t = L(7)
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}))
        for _ in range(2):
            self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}))
        self.assertEqual(t.s["stage"], 6)
        con = unmark(t.con, "drops")
        ledger.rebuild(con, XE)
        self.assertEqual(view(ledger.load_state(con, "T"))["stage"], 6)
        self.assertNotIn("disagree", view(ledger.load_state(con, "T"))["flags"])

    def test_it_is_refused_at_the_door_all_the_same(self):
        t = L(7)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        for _ in range(2):
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertIn("its parts are settled", t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}) or "")

    def test_a_row_folded_from_one_naming_is_settled_at_the_door(self):
        t = L(7)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        t.con = unmark(t.con, "drops")
        ledger.rebuild(t.con, XE)
        self.assertEqual(t.s["stage"], 6)
        self.assertIn("its parts are settled", t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}) or "")


class Pushed(unittest.TestCase):
    def test_a_push_while_the_row_holds_a_closed_pr_is_of_the_next_one(self):
        for log in (("CI", {"kind": "BUILD_LOG", "branch_exists": True, "commits_since_last": 1, "lines_added": 1, "lines_removed": 0, "tests_run": 0, "pr_number": None}), ("FDE", {"kind": "ACTIVITY", "what": "pushed", "actor": "bob"})):
            t = L(2)
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"})
            self.assertIsNone(t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 9}))
            self.assertIsNone(t.do("CI", {"kind": "PR_CLOSED_UNMERGED"}))
            self.assertIsNone(t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "bob", "points_hash": "v1"}))
            self.assertIsNone(t.do(log[0], {**log[1], **({"branch_ts": t.ts + 60} if log[1]["kind"] == "BUILD_LOG" else {})}))
            self.assertIsNone(merged(t, 2200, H2, "r8"))
            self.assertIsNone(t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "carl", "points_hash": "v1"}))
            self.assertIsNone(merged(t, 2300, H3, "bob"), log)
            self.assertTrue(t.rebuilt_equal())

    def test_the_closed_one_opened_again_is_theirs(self):
        for number in (2100, 2200):
            t = L(2)
            t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 9})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "bob", "points_hash": "v1"})
            t.do("FDE", {"kind": "ACTIVITY", "what": "pushed", "actor": "bob"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "carl", "points_hash": "v1"})
            self.assertIn("builder", merged(t, number, H1, "bob") or "", number)


class Looks(unittest.TestCase):
    def row(self):
        t = L(8)
        for ev in ({"state": "closed", "reason": "completed"}, {"state": "closed", "reason": "not_planned"}, {"state": "closed", "reason": "completed"}):
            t.do("CI", {"kind": "ISSUE_OBSERVED", "seen_ts": t.ts + 60, **ev})
        return t

    def test_an_old_log_with_no_mark_folds_as_it_did(self):
        t = L(8)
        for reason in ("completed", "not_planned"):
            self.assertIsNone(t.do("CI", {"kind": "ISSUE_OBSERVED", "seen_ts": t.ts + 60, "state": "closed", "reason": reason}))
        self.assertIsNone(view(ledger.load_state(t.con, "T"))["tag"]["verified"])                      # of today: a new tag check
        con = unmark(t.con, "opens")
        ledger.rebuild(con, XE)
        self.assertTrue(view(ledger.load_state(con, "T"))["tag"]["verified"])
        for i, (by, ev) in enumerate((("CI", {"kind": "ISSUE_OBSERVED", "seen_ts": t.ts + 60, "state": "closed", "reason": "completed"}), ("CI", {"kind": "PR_REVERTED"}), ("Head", dict(REOPEN)))):
            put(con, by, ev, f"old-{i}", t.ts + 60 * (i + 1))
        ledger.rebuild(con, XE)
        self.assertIsNone(view(ledger.load_state(con, "T"))["closed"])

    def test_a_marked_one_and_the_live_row_are_the_same(self):
        t = self.row()
        self.assertTrue(t.rebuilt_equal())


class Again(unittest.TestCase):
    def test_a_withdrawal_ends_the_mark(self):
        for opened in (False, True):
            con, ts = db.migrate(db.connect()), [1_700_000_000]
            row = {"row": 7, "stage": 8, "title": "t", "owner": "cap", "release": "1.3.3", "src": "release.json", "pr": 5, "tagged": True}
            importer.import_rows(con, [row], "f.json", ts[0], XE)

            def do(by, ev):
                ts[0] += 60
                ev = dict({"seen_ts": ts[0]} if ev["kind"] == "ISSUE_OBSERVED" else {}, **ev)
                r = ledger.submit(con, {"ticket": "7", "event": ev, "signed_by": by, "order_ref": f"o{ts[0]}", "ts": ts[0]}, XE)
                self.assertEqual(r["status"], "accepted", r)
            do("Head", {"kind": "TAG_CHECK", "passed": True})
            if opened:
                do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
                do("Head", dict(REOPEN))
                self.assertTrue(view(ledger.load_state(con, "7"))["tag"]["again"])
            do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})
            self.assertNotIn("again", view(ledger.load_state(con, "7"))["tag"])
            importer.import_rows(con, [{**row, "title": "t2", "release": "1.3.4"}], "g.json", ts[0] + 60, XE, append=True)
            self.assertEqual(view(ledger.load_state(con, "7"))["tag"]["name"], "v1.3.4", opened)


class Shut(unittest.TestCase):
    def sweep(self, t, now):
        return [e["event"]["kind"] for e in scheduler.due("T", t.s, now)]

    def test_the_time_it_was_shut_is_no_quiet_time(self):
        t = XT(1)
        t.do("Head", dict(CLOSE))
        t.ts += 100 * 3600
        t.do("Head", dict(REOPEN))
        opened = t.ts
        for now, said in ((opened + 1, False), (opened + 4 * 3600 - 1, False), (opened + 4 * 3600, True)):
            self.assertEqual("READY_ESCALATED" in self.sweep(t, now), said, now - opened)
            u = XE.decide
            try:
                u(t._st, "Scheduler", {"kind": "READY_ESCALATED", "hours": 4}, now)
                ok = True
            except Exception as e:
                self.assertIn("no activity", str(e))
                ok = False
            self.assertEqual(ok, said)
        self.assertEqual(view(XE.decide(t._st, "Scheduler", {"kind": "READY_ESCALATED", "hours": 4}, opened + 5 * 3600))["flags"]["ready_escalated"]["hours"], 5)

    def test_a_row_never_shut_as_before(self):
        t = XT(1)
        self.assertNotIn("READY_ESCALATED", self.sweep(t, t.s["stage_since"] + 4 * 3600 - 1))
        self.assertIn("READY_ESCALATED", self.sweep(t, t.s["stage_since"] + 4 * 3600))


class Machine:
    """The machine alone, with no ledger, behind the same `do`."""

    def __init__(self, step):
        self.x = XT(step)

    def do(self, by, ev):
        return self.x.refused(by, ev)

    s = property(lambda self: self.x.s)
    ts = property(lambda self: self.x.ts)


class NullPr(unittest.TestCase):
    def test_an_alarm_with_pr_null_is_of_the_one_merged_then_in_the_machine_too(self):
        for named in ({}, {"pr": None}):
            for make in (L, Machine):
                t = make(7)
                t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
                self.assertIsNone(merged(t, 2200, H2, "r8"))
                for by, ev in (("Product Manager", {"kind": "DONE_CHECK", "head8": H2[:8], "acceptance_verified_sha": "m" * 40}), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True})):
                    self.assertIsNone(t.do(by, ev), ev)
                self.assertIsNone(t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts + 60}))
                t.do("CI", {"kind": "PR_REVERTED", **named})
                t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open", "reason": None, "seen_ts": t.ts + 60})
                t.do("CI", {"kind": "DRIFT_DETECTED", "pr": 2100})
                merged(t, 2300, H3, "r8")
                t.do("Head", dict(CLOSE))
                t.do("Head", dict(REOPEN))
                self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2300], (named, make))


if __name__ == "__main__":
    unittest.main()
