"""Rulings 7, 2 and 6 of Wanda M18865 (25-11 01:17, as Lang copied it, M19188; provisional until the Human confirms).
 7 a shard failure escalates to the Head and does NOT hold the row (macOS never blocks). 2 an edit of a merged or released row is recorded and alarmed; the stage stays.
LIMIT: "file the P0 in 1.3" is the action text, no row is filed by the machine; the alarm of 2 has no event that ends it (not ruled)."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, rulesets  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"


class Shard(unittest.TestCase):
    def test_it_escalates_and_the_row_still_moves_on(self):
        t = XT(7)
        t.do("CI", {"kind": "SHARD_FAILED"})
        e = t.s["loops"]["6"]["escalated"]
        self.assertEqual((e["to"], e["visible_to"], t.stage), ("Head", ["wanda"], 6))
        self.assertEqual(t.s["blocked_by"], "waiting for the done-check on the merged head")      # the real reason, not the escalation
        t.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertEqual(t.s["blocked_by"], "waiting for the done-check on the merged head")      # and after the next event too
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        self.assertEqual(t.stage, 7)

    def test_it_stays_on_the_list_until_the_head_resolves_it_also_when_released(self):
        t = XT(7)
        t.do("CI", {"kind": "SHARD_FAILED"})
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        con = db.migrate(db.connect())
        load(con, "T", t)
        self.assertEqual([(r["stage"], r["loop_stage"], r["to"]) for r in readapi.escalations(con)], [(7, 6, "Head")])
        ledger.submit(con, {"ticket": "T", "event": {"kind": "LOOP_RESOLVED", "stage": 6, "reason": "P0 filed"}, "signed_by": "Head", "order_ref": "r", "ts": t.ts + 60}, XE)
        self.assertEqual(readapi.escalations(con), [])

    def test_only_that_loop_does_not_hold_and_the_file_says_so(self):
        self.assertEqual({g: rs["loop"].get("holds", True) for g, rs in rulesets.load_all().items()}, dict({g: True for g in rulesets.load_all()}, DONE=False))
        for bad in (0, "no", None):
            rs = dict(rulesets.load_all()["DONE"])
            rs["loop"] = dict(rs["loop"], holds=bad)
            self.assertTrue(any("holds" in p for p in rulesets.validate(rs)), bad)
        t = XT(6)
        for _ in (1, 2):
            t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_the_stage_column_is_still_the_derived_stage(self):
        t = XT(7)
        t.do("CI", {"kind": "SHARD_FAILED"})
        self.assertEqual(XE.derive(t._st)[0], t.stage)


class NewHeadAtFive(unittest.TestCase):
    """Ruling 6: the stage 5 loop counts NEW_COMMIT after the read, cap 2, to the Head. A real new head leaves 5, so the count is the count of returns (it holds at 4, ruling A); a pure merge of main or
    an identical patch, and a new head of a PARTIAL row's part, stay at 5 and are never counted."""

    def again(self, t, head):
        t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head)
        t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-2", "points": list(POINTS)})

    def test_it_is_rule_data_with_the_ruled_cap_and_target(self):
        lp = rulesets.load_all()["MERGE_ARGOS"]["loop"]
        self.assertEqual((lp["counts"], lp["cap"], lp["escalate_to"], lp["resolved_by"]), (["MERGE_REFUSED", "NEW_COMMIT"], 2, "Head", ["Head"]))

    def test_the_cap_comes_from_the_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for f in (ROOT / "rulesets").glob("*.json"):
            shutil.copy(f, d)
        p = Path(d) / "MERGE_ARGOS.json"
        rs = json.loads(p.read_text())
        rs["loop"]["cap"] = 3
        p.write_text(json.dumps(rs))
        e = XEngine(d)
        self.addCleanup(e.close)
        t = XT(6, engine=e)
        for n, head in enumerate(("b" * 40, "c" * 40, "d" * 40), 1):
            self.again(t, head)
            self.assertEqual(t.stage, 5 if n < 3 else 4, n)

    def test_a_pure_merge_an_identical_patch_and_a_part_are_never_counted(self):
        for f in ("pure_merge_of_main", "identical_patch"):
            t = XT(6)
            for h in "bcdef":
                t.do("CI", {"kind": "NEW_COMMIT", "head": h * 40, f: True})
            self.assertEqual((t.stage, t.s["loops"].get("5"), t.s["flags"].get("escalated")), (5, None, None), f)
        p = XT().reach(6, parts=(1, 2))
        p.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        p.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": "b" * 40, "size": 40})
        for h in "cdef":
            p.do("CI", {"kind": "NEW_COMMIT", "head": h * 40, "size": 50})
        self.assertEqual((p.stage, p.s["loops"].get("5"), p.s["flags"].get("escalated")), (5, None, None))

    def test_merge_refused_still_counts_by_itself(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual(t.s["loops"]["5"]["attempts"], {"_": 1})


class EditAfterTheMerge(unittest.TestCase):
    EDITS = (("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]}), ("Head", {"kind": "SCOPE_CHANGE"}), ("Product Manager", {"kind": "POINT_MARKED_PROPOSAL"}))

    def test_the_stage_stays_and_the_head_has_an_alarm(self):
        for step in (7, 8):
            for by, ev in self.EDITS:
                t = XT(step)
                stage, merged = t.stage, t.s["merged"]
                t.do(by, dict(ev))
                self.assertEqual((t.stage, t.s["merged"]), (stage, merged), ev["kind"])
                a = t.s["edit_alarm"]
                self.assertIn(ev["kind"], a["text"])
                self.assertEqual((a["to"], a["since"]), ("Head", t.ts))

    def test_before_the_merge_there_is_no_alarm_and_the_files_decide(self):
        for step in (1, 2, 4, 6):
            t = XT(step)
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]})
            self.assertEqual((t.stage, t.s["edit_alarm"]), (0, None), step)

    def test_it_is_on_the_alarm_list(self):
        t = XT(7)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]})
        con = db.migrate(db.connect())
        load(con, "T", t)
        self.assertEqual([(r["ticket"], r["alarm"]["to"]) for r in readapi.alarms(con)], [("T", "Head")])


if __name__ == "__main__":
    unittest.main()
