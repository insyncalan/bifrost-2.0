"""Box 2.14 (plan :76, [changed 24-11 fold]): a head changed after the read sends the row back to stage 4 at once; the same row returning twice escalates
to the Head; a pure merge of main does not return it where the rule keeps the read. Hawkeye's helper o-2-14, 26-11. These tests add to the ones named in
RESULT.md (test_fold_stage5_24_11 BackToFour, test_xstate_scenarios, test_returns_25_11, test_escalations_25_11); they pin what those leave open:
- the first return: at once (one event, no loop counter of stage 4 or 5 written, nobody escalated, the Head not told);
- the second return: one escalation line on /api/escalations, at the time of the second push; a third push keeps one line, not two;
- a pure merge of main: the read is KEPT (carried to the new head), also after a first return; and the keeping comes from the rule (READ.json
  not_voided_by): a copy of the rules where READ voids on MERGE_OF_MAIN_PURE sends the row back to 4 with the read void.
NOT pinned here (QUESTION FOR THE HEAD in RESULT.md): the box words 'no counter written' against flags.back_to_4_from_5 == 1 (D4, Alan R3 25-11 12:47)."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

H3, H4 = "c" * 40, "d" * 40


def push(t, head, **kw):
    t.do("CI", dict({"kind": "NEW_COMMIT", "head": head, "size": 50}, **kw))


def back_to_5(t, head):
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


class FirstReturn(unittest.TestCase):
    def test_one_push_at_5_lands_at_4_with_no_loop_counter_and_no_escalation(self):
        t = XT(6)
        self.assertEqual(t.stage, 5)
        n = len(t.log)
        push(t, H2)
        self.assertEqual(len(t.log), n + 1)                                         # at once: the push alone, no second event
        self.assertEqual((t.stage, t.s["last_void"]["event"], t.s["last_void"]["to_stage"]), (4, "NEW_COMMIT", 4))
        self.assertEqual(t.s["loops"], {})                                          # no loop counter of In reads or Ready to merge is written
        self.assertNotIn("escalated", t.s["flags"])
        self.assertEqual(t.s["last_void"]["notify"], ["FDE", "Head", "Product Manager"])      # the rule lines' notify (MERGE_ARGOS.json:25-29 Head, READ.json:21-26): told, not escalated
        self.assertNotIn("pushed_at_5", t.s["flags"])                               # the one-event marker is taken away (core.mjs:357)

    def test_the_first_return_puts_nothing_on_the_escalation_list(self):
        con = db.migrate(db.connect())
        t = XT(6)
        push(t, H2)
        load(con, "F1", t)
        self.assertEqual(readapi.escalations(con), [])


class SecondReturn(unittest.TestCase):
    def test_the_second_return_is_one_line_for_the_head_at_the_time_of_the_second_push(self):
        con = db.migrate(db.connect())
        t = XT(6)
        push(t, H2)
        back_to_5(t, H2)
        self.assertEqual(t.stage, 5)
        push(t, H3)
        second_ts = t.ts
        load(con, "S2", t)
        rows = readapi.escalations(con)
        self.assertEqual([(r["ticket"], r["kind"], r["to"], r["since_ts"]) for r in rows], [("S2", "back_to_4_from_5", "Head", second_ts)])
        self.assertIn("twice", rows[0]["why"])

    def test_a_push_at_the_held_4_after_the_second_return_keeps_one_line(self):
        con = db.migrate(db.connect())
        t = XT(6)
        push(t, H2)
        back_to_5(t, H2)
        push(t, H3)
        back_to_5(t, H3)                                                            # ruling A: held at 4 with the read
        self.assertEqual(t.stage, 4)
        push(t, H4)
        load(con, "S3", t)
        self.assertEqual(len([r for r in readapi.escalations(con) if r["ticket"] == "S3"]), 1)
        self.assertEqual(t.s["flags"]["escalated"]["role"], "Head")


class PureMergeOfMain(unittest.TestCase):
    def test_the_read_is_kept_and_carried_to_the_new_head(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["last_void"]), (5, None, None))
        self.assertEqual((t.s["read"]["head8"], t.s["read"]["carried_from"], t.s["read"]["verdict"]), (H2[:8], H1[:8], "APPROVE"))
        self.assertEqual(t.s["pr"]["head"], H2)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_after_one_return_a_pure_merge_is_no_second_return(self):
        t = XT(6)
        push(t, H2)
        back_to_5(t, H2)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["flags"]["back_to_4_from_5"]), (5, 1))
        self.assertNotIn("escalated", t.s["flags"])
        self.assertEqual(t.s["read"]["head8"], H3[:8])

    def test_the_keeping_comes_from_the_rule_file(self):
        """Where READ.json does not keep the read (a copy with MERGE_OF_MAIN_PURE moved to voided_by, to 4), the pure merge sends the row to 4."""
        with tempfile.TemporaryDirectory(dir=str(ROOT.parent)) as tmp:
            for f in (ROOT / "rulesets").glob("*.json"):
                shutil.copy(f, tmp)
            p = Path(tmp) / "READ.json"
            r = json.loads(p.read_text())
            self.assertIn("MERGE_OF_MAIN_PURE", [x["event"] for x in r["not_voided_by"]])      # the real file keeps the read
            r["not_voided_by"] = [x for x in r["not_voided_by"] if x["event"] != "MERGE_OF_MAIN_PURE"]
            r["voided_by"].append({"event": "MERGE_OF_MAIN_PURE", "text": "copy for the test", "to_stage": 4, "notify": ["FDE"], "blocked_by": "merge of main", "source": "page"})
            p.write_text(json.dumps(r, indent=2))
            x = XEngine(rulesets_dir=Path(tmp))
            self.addCleanup(x.close)
            t = XT(6, engine=x)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
            self.assertEqual((t.stage, t.s["read"], t.s["blocked_by"]), (4, None, "merge of main"))


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


if __name__ == "__main__":
    unittest.main()
