"""25-11 06:14, the reader of next20 (80bd2d2): 1, 2 a builder replaced or released, on an open, a merged or a reverted PR, and on a row stored by older code, never reads the change; 3 the same PR number opened again is the same change
(the safe side); 6 a value that looks like an actor, in an old log, has no effect and stops no rebuild; 7 a withdrawal stored by 0083983 or 2cd7a68 ends by a new tag and its check; 10, 11 a frozen row is folded again before the sweep and
the CLI look at it. LIMIT: 8, 9, 12 (old logs that end on an event today's rules refuse) are the replay split, ALAN. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R2 (line 10 / the replay split): 'keep (b) for now; what cannot be applied stops that ticket only' (alan-box-lang-25-11.md:11 item 10 'ANSWERED R2'); Lang stale-labels-6a3ee89]"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, readapi, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def assign(t, who):
    return t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})


def evidence(t, reader, head=H1):
    for by, e in [("CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, e)
    return t.refused("Head", dict(MERGE, head=head))


class Builders(unittest.TestCase):
    def test_2_replaced_while_the_pr_is_merged(self):
        t = XT(7)
        assign(t, "fde-7")
        t.do("CI", {"kind": "PR_REVERTED"})
        assign(t, "fde-5")
        for who in ("fde-9", "fde-7", "fde-5"):
            self.assertIsNotNone(evidence(t, who), who)
        self.assertIsNone(evidence(t, "r9"))

    def test_2_replaced_twice_while_the_pr_is_merged(self):
        t = XT(7)
        assign(t, "fde-7")
        assign(t, "fde-5")
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual(t.s["pr"]["builders"], ["fde-9", "fde-7", "fde-5"])
        for who in ("fde-9", "fde-7", "fde-5"):
            self.assertIsNotNone(evidence(t, who), who)
        self.assertIsNone(evidence(t, "r9"))

    def test_2_released_and_another_assigned(self):
        t = XT(4)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        assign(t, "fde-7")
        for who in ("fde-9", "fde-7"):
            self.assertIsNotNone(evidence(t, who), who)

    def test_2_a_scope_change_and_another_builder(self):
        t = XT(4)
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        h = t.s["body_hash"]
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": h})
        assign(t, "fde-7")
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertIsNotNone(evidence(t, "fde-9"))
        self.assertIsNone(evidence(t, "r9"))

    def test_1_a_row_stored_before_the_list_existed(self):
        for first in ("assign", "release"):
            t = XT(4)
            del t._st["context"]["pr"]["builders"]
            if first == "release":
                t.do("Head", {"kind": "BUILDER_RELEASED"})
            assign(t, "fde-7")
            self.assertIsNotNone(evidence(t, "fde-9"), first)
            self.assertIsNone(evidence(t, "r9"), first)

    def test_3_the_same_pr_number_again_is_the_same_change_and_another_one_is_not(self):
        for number, head, who, ok in ((None, H1, "fde-9", False), (9999, H1, "fde-9", False), (9999, H2, "fde-9", False), (None, H1, "r9", True), (9999, H1, "r9", True), (9999, H2, "r9", True)):       # (the same head under another number: the model, 06:22; another PR whose builder pushed: 07:17, PROVISIONAL)
            t = XT(4)
            pr = t.s["pr"]["number"]
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            assign(t, "fde-7")
            t.do("CI", {"kind": "PR_OPENED", "pr": number or pr, "head": head, "size": 9})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            self.assertEqual(evidence(t, who, head) is None, ok, (number, head, who))
        t = XT(4)                                                                                      # the same head under another number, by one of whom no push is on the row: the head alone bars them
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t._st["context"]["pr"]["pushed"] = []
        assign(t, "fde-7")
        t.do("CI", {"kind": "PR_OPENED", "pr": 9999, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertIsNotNone(evidence(t, "fde-9", H1))

    def test_assigned_and_replaced_while_the_pr_is_closed_or_closed_on_a_row_stored_before_the_list(self):      # the reader of 06:27, 15 and 16
        for stored in (False, True):
            t = XT(4)
            pr = t.s["pr"]["number"]
            if stored:
                del t._st["context"]["pr"]["builders"]
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            assign(t, "fde-5")
            assign(t, "fde-7")
            t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": H1, "size": 9})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            for who in ("fde-9", "fde-5", "fde-7"):
                self.assertIsNotNone(evidence(t, who), (stored, who))
            self.assertIsNone(evidence(t, "r9"))

    def test_the_one_who_fixed_it_before_it_was_closed_does_not_read_the_same_pr_again(self):
        t = XT(4)
        pr = t.s["pr"]["number"]
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r9"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertIsNotNone(evidence(t, "r9", H2))
        self.assertIsNone(evidence(t, "r8", H2))


class Old(unittest.TestCase):
    def stored(self, t):
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        return con

    def add(self, con, by, ev, n):
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,?,?,ts+60,rulesets,to_state,to_state FROM events ORDER BY seq DESC LIMIT 1", (db.canon(ev), by, f"a{n}"))

    def test_6_a_value_like_an_actor_in_an_old_log_stops_no_rebuild(self):
        for bad in ({"xstate$$type": 1, "id": "constructor"}, {"sessionId": 1, "send": 1, "ref": 1, "id": "x"}):
            con = self.stored(XT(5))
            self.add(con, "CI", {"kind": "ARGOS_RESULT", "result": bad}, 1)
            self.add(con, "Head", {"kind": "OWNER_SET", "owner": "banner"}, 2)
            ledger.rebuild(con, XE)
            s = readapi.ticket(con, "T")
            self.assertEqual((view(ledger.load_state(con, "T"))["owner"], [x["what"] for x in s["rule_changed"]]), ("banner", ["event"]))
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "z", "ts": 2_000_000_000}, XE)["status"], "accepted")

    def test_6_an_edit_in_an_old_log_with_such_a_value_beside_it_is_still_an_edit(self):      # the reader of 06:27, 14
        for beside in ({"x": {"xstate$$type": 1, "id": "c"}, "y": [{"sessionId": 1, "send": 1}]}, {"xstate$$type": 1}, {"sessionId": 1, "send": 1}):
            con = self.stored(XT(6))
            self.add(con, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1", "AP2", "AP3"], **beside}, 1)
            ledger.rebuild(con, XE)
            s = readapi.ticket(con, "T")
            self.assertEqual(view(ledger.load_state(con, "T"))["points"], ["AP1", "AP2", "AP3"])
            self.assertEqual((s["stage"], view(ledger.load_state(con, "T"))["body_hash"], [x["what"] for x in s["rule_changed"]][-1:]), (0, "v2", ["event"]), beside)
        for ev in ({"kind": "BODY_EDITED", "hash": {"a": {"xstate$$type": 1}}}, {"kind": "AMENDMENT_APPROVED", "hash": [{"xstate$$type": 1}], "actor": "x"}, {"kind": "HOLD", "reason": {"a": {"xstate$$type": 1}}},
                   {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": {"a": {"xstate$$type": 1}}}, {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1", {"xstate$$type": 1}]}):      # the reader of 06:50, 13
            for step in (6, 8):
                con = self.stored(XT(step))
                self.add(con, "Head" if ev["kind"] in ("HOLD", "PARTS_SET") else "FDE", ev, 1)
                ledger.rebuild(con, XE)
                self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "z", "ts": 2_000_000_000}, XE)["status"], "accepted", ev)
        con = self.stored(XT(5))                                                                          # beside it the edit counts, and what the row keeps of it has no such value
        self.add(con, "CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": {"a": {"xstate$$type": 1}}}, 1)
        ledger.rebuild(con, XE)
        self.assertEqual((view(ledger.load_state(con, "T"))["pr"]["head"], view(ledger.load_state(con, "T"))["fixers"]), (H2, []))
        for actor in ([{"xstate$$type": 1}], {"a": {"xstate$$type": 1}}, {"sessionId": 1, "send": 1}):                  # 12: a read by nobody is no read, nor one with such a value beside it
            for ev in ({"actor": actor}, {"actor": "r9", "x": actor}):
                con = self.stored(XT(4))
                self.add(con, "FDE", {"kind": "READ_APPROVE", "head": H1, "points": list(POINTS), **ev}, 1)
                ledger.rebuild(con, XE)
                self.assertEqual((view(ledger.load_state(con, "T"))["read"], readapi.ticket(con, "T")["rule_changed"][0]["what"]), (None, "event"), ev)
        con = self.stored(XT(6))                                                                          # what the event needs is the value itself: no effect, and no rebuild stops
        self.add(con, "FDE", {"kind": "BODY_EDITED", "hash": {"xstate$$type": 1}}, 1)
        ledger.rebuild(con, XE)
        self.assertEqual(readapi.ticket(con, "T")["stage"], 5)

    def test_7_a_withdrawal_stored_by_older_code_ends_by_a_new_tag_and_its_check_and_by_nothing_else(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 9, "stage": 7, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5}], "f.json", 1_700_000_000, XE)
        n = [0]

        def send(by, ev):
            n[0] += 1
            r = ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{n[0]}", "ts": 1_700_000_100 + 60 * n[0]}, XE)
            return con.execute("SELECT stage FROM tickets").fetchone()[0], r["status"]
        send("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"})
        self.assertEqual(send("Head", {"kind": "TAG_CHECK", "passed": True}), (7, "accepted"))
        st = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        st["context"]["merged"]["withdrawn"] = True
        st["context"]["tag"]["verified"] = None
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(st),))
        self.assertEqual(send("Head", {"kind": "TAG_CHECK", "passed": True}), (6, "accepted"))
        self.assertEqual(send("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"})[0], 6)
        self.assertEqual(send("Head", {"kind": "TAG_CHECK", "passed": True})[0], 6)
        self.assertEqual(send("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.4"})[0], 6)
        self.assertEqual(send("Head", {"kind": "TAG_CHECK", "passed": True})[0], 7)

    def frozen(self):
        t = XT(6)
        con = self.stored(t)
        s = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        s["status"], s["error"] = "error", {"message": "x"}
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(s),))
        self.add(con, "Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}, 1)
        self.add(con, "CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1}, 2)
        return con, t

    def test_10_the_sweep_looks_at_the_row_as_its_log_makes_it(self):
        con, t = self.frozen()
        got = scheduler.run_once(con, t.ts + 10 * 3600, XE)
        self.assertEqual((got["rejected"], got["accepted"] > 0), (0, True), got)
        self.assertEqual(view(ledger.load_state(con, "T"))["stage"], 3)

    def test_10_a_row_whose_log_does_not_fold_is_listed_and_the_others_are_swept(self):
        con, t = self.frozen()
        self.add(con, "FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r", "points": list(POINTS)}, 3)
        u = XT(4)
        for n, (by, ev, ts) in enumerate(u.log):
            ledger.submit(con, {"ticket": "U", "event": ev, "signed_by": by, "order_ref": f"u{n}", "ts": ts}, XE)
        got = scheduler.run_once(con, u.ts + 10 * 3600, XE)
        self.assertEqual((got.get("frozen"), got["rejected"], got["accepted"] > 0), (["T"], 0, True))

    def test_11_the_cli_works_on_it(self):
        from bifrost import cli
        t = XT(6)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "7", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        s = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        s["status"], s["error"] = "error", {"message": "x"}
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(s),))
        self.add(con, "Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}, 1)
        said = []
        code = cli.main(["own", "7", "banner", "--by", "x", "--apply"], con=con, engine=XE, out=said.append, now=t.ts + 900)
        self.assertEqual((code, view(ledger.load_state(con, "7"))["owner"]), (0, "banner"), said)


if __name__ == "__main__":
    unittest.main()
