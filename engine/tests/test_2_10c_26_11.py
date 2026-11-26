"""Box 2.10, done-check side, as Jarvis ruled 26-11 08:38 (WO-M22793, Bifrost HEAD), verbatim:
  "2.10 conflict: the void CLEARS the done-check / tag evidence but LEAVES the stage: a merged row stays 7, a released row stays 8 (a merge and a
  release are facts; DR9 FINAL and CHECKLIST:186 stand). The row gets a flag 'done-check void: <BODY_EDITED|SCOPE_CHANGE> at <time>', shown in every
  report, and the issue close (and any tag step) is refused until a new done-check + Romanoff APPROVE-DONECHECK is recorded. So no 7->6 fold: the 8
  'stage stays' tests stay as they are; your 4 BUILD reds become 'evidence cleared + flag set + close refused, stage unchanged'."
The ruling's 7 and 8 are the OLD ledger's ids (7 Merged, 8 Released); this build's are 6 Merged and 7 Released (core.mjs:6), used below.
APPROVE-DONECHECK is the DONE_CHECK event signed by the Product Manager (DONE.json:7 "the done-check by the Product Manager (APPROVE-DONECHECK
head8 by Romanoff, naming the merged head)"; core.mjs EVENT_SIGNERS DONE_CHECK: ["Product Manager"]): one event, no second record exists.
The gate files carry the void (core.mjs:2: voids are read from the ruleset files): DONE.json and TAG.json, BODY_EDITED and SCOPE_CHANGE, to_stage "stays"."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, readapi, rulesets, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, H2, XE, XT  # noqa: E402

RULES = Path(__file__).resolve().parent.parent / "rulesets"
EDITS = {"BODY_EDITED": ("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), "SCOPE_CHANGE": ("Head", {"kind": "SCOPE_CHANGE"})}
FLAG = re.compile(r"^done-check void: (BODY_EDITED|SCOPE_CHANGE) at \d\d-\d\d-\d{4} \d\d:\d\d Dubai$")
DONE = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "n" * 40}
TAG_CHECK = {"kind": "TAG_CHECK", "passed": True}


def merged_checked():
    """Merged (6), the done-check recorded, no tag yet."""
    t = XT(7)
    t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
    return t


def released_unchecked():
    """Released (7), the tag observed, its check not yet passed (Lang's DONE set-up)."""
    t = merged_checked()
    t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
    return t


SETUPS = {"merged 6": (merged_checked, 6), "released 7, label withheld": (released_unchecked, 7), "released 7, tag checked": (lambda: XT(8), 7)}


def text(s):
    return (s["flags"].get("done_void") or {}).get("text")


class EvidenceClearedStageStays(unittest.TestCase):
    """The 4 BUILD cells: evidence cleared + flag set + stage unchanged; the merge and the tag (a fact) stay."""

    def test_every_setup_and_both_edits(self):
        for name, (make, stage) in SETUPS.items():
            for change, (by, ev) in EDITS.items():
                with self.subTest(setup=name, change=change):
                    t = make()
                    self.assertEqual((t.stage, bool(t.s["done"])), (stage, True))
                    tag = t.s["tag"]
                    self.assertIsNone(t.refused(by, dict(ev)))
                    s = t.s
                    self.assertEqual(t.stage, stage, s["blocked_by"])
                    self.assertIsNone(s["done"])
                    self.assertTrue(s["merged"] and s["pr"]["state"] == "merged")
                    if tag:
                        self.assertEqual((s["tag"]["name"], s["tag"]["exact"], s["tag"]["verified"]), (tag["name"], tag["exact"], None))
                    self.assertRegex(text(s) or "", FLAG)
                    self.assertEqual((s["flags"]["done_void"]["event"], s["flags"]["done_void"]["ts"]), (change, t.ts))
                    self.assertTrue((s["blocked_by"] or "").startswith(text(s)), s["blocked_by"])

    def test_the_time_is_dubai_time_of_the_event(self):
        t = XT(8)
        t.ts = 1_764_131_880 - 60                           # 26-11-2025 04:38 UTC = 08:38 Dubai
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual(text(t.s), "done-check void: BODY_EDITED at 26-11-2025 08:38 Dubai")

    def test_a_wrong_tag_is_still_said(self):
        t = XT(8)
        t.do("Head", {"kind": "WRONG_TAG"})
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual(t.stage, 7)
        self.assertIn("the tag is wrong", t.s["blocked_by"])
        self.assertTrue(t.s["tag"]["wrong"])

    def test_edits_the_ruling_does_not_name_clear_nothing(self):
        for by, ev in (("FDE", {"kind": "POINT_MARKED_PROPOSAL"}), ("FDE", {"kind": "HEADER_EDITED"})):
            with self.subTest(kind=ev["kind"]):
                t = XT(8)
                done, tag = t.s["done"], t.s["tag"]
                t.do(by, dict(ev))
                self.assertEqual((t.stage, t.s["done"], t.s["tag"], text(t.s)), (7, done, tag, None))

    def test_a_merged_row_with_only_a_checked_tag_gets_the_flag(self):
        # 08:38: "the void CLEARS the done-check / tag evidence ... The row gets a flag": a cleared tag check alone flags the row (Lang 2_10_26_11c merged_tag)
        for change, (by, ev) in EDITS.items():
            with self.subTest(change=change):
                t = XT(7)
                t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
                t.do("Head", dict(TAG_CHECK))
                self.assertEqual((t.stage, t.s["done"], t.s["tag"]["verified"]), (6, None, True))
                self.assertIsNone(t.refused(by, dict(ev)))
                self.assertEqual((t.stage, t.s["tag"]["verified"]), (6, None))
                self.assertRegex(text(t.s) or "", FLAG)
                self.assertEqual(t.s["blocked_by"], f"{text(t.s)}; waiting for a new done-check on the merged head")
                self.assertIn(text(t.s), scheduler.state_line("T", t.s))
                self.assertIsNotNone(t.refused("Head", dict(TAG_CHECK)))

    def test_a_merged_row_with_no_done_check_gets_no_flag(self):
        t = XT(7)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual((t.stage, text(t.s), t.s["blocked_by"]), (6, None, "waiting for the done-check on the merged head"))


class CloseAndTagRefused(unittest.TestCase):
    """The issue close and every tag step are refused while the flag stands (at the door; a fold takes them)."""

    def flagged(self, change="BODY_EDITED"):
        t = XT(8)
        by, ev = EDITS[change]
        t.do(by, dict(ev))
        return t

    def test_close_tag_check_and_tag_observed_are_refused(self):
        for change in EDITS:
            for by, ev in (("Head", dict(CLOSE)), ("Head", dict(TAG_CHECK)), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.10"})):
                with self.subTest(change=change, kind=ev["kind"]):
                    t = self.flagged(change)
                    why = t.refused(by, ev) or ""
                    self.assertIn(text(t.s), why)
                    self.assertIn("refused until a new DONE_CHECK", why)

    def test_a_close_seen_on_github_does_not_close_the_row(self):
        t = self.flagged()
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": t.ts})
        self.assertIsNone(t.s["closed"])
        self.assertIn(text(t.s), (t.s["gh_alarm"] or {}).get("text", ""))

    def test_the_github_close_alarm_names_the_flag(self):
        # Jarvis 26-11 09:21 (c): "a GitHub close does not close the row; the alarm names the flag"
        for change in EDITS:
            with self.subTest(change=change):
                t = self.flagged(change)
                t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": t.ts})
                self.assertIsNone(t.s["closed"])
                self.assertEqual(t.s["gh_alarm"]["text"], f"closed on GitHub, but {text(t.s)}: not closed in the Ledger until a new done-check")
                self.assertRegex(text(t.s), FLAG)
                self.assertIn(f"done-check void: {change} at ", t.s["gh_alarm"]["text"])

    def test_a_done_check_signed_by_another_role_does_not_lift_it(self):
        t = self.flagged()
        self.assertIsNotNone(t.refused("Head", dict(DONE)))
        self.assertRegex(text(t.s) or "", FLAG)

    def test_a_new_done_check_lifts_it_then_the_tag_check_and_the_close_go(self):
        t = self.flagged()
        self.assertIsNone(t.refused("Product Manager", dict(DONE)))
        self.assertEqual((t.stage, text(t.s), t.s["blocked_by"]), (7, None, "label withheld: the tag check has not passed"))
        self.assertIsNone(t.refused("Head", dict(TAG_CHECK)))
        self.assertEqual((t.stage, t.s["blocked_by"]), (7, None))
        self.assertIsNone(t.refused("Head", dict(CLOSE)))

    def test_a_close_seen_after_the_new_checks_ships(self):
        t = self.flagged("SCOPE_CHANGE")
        t.do("Product Manager", dict(DONE))
        t.do("Head", dict(TAG_CHECK))
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": t.ts})
        self.assertEqual(t.s["closed"]["kind"], "shipped")

    def test_a_fold_takes_what_the_door_refuses(self):
        t = self.flagged()
        st = XE.decide(t._st, "Head", dict(TAG_CHECK), t.ts + 60, fold=True)
        self.assertEqual(view(st)["tag"]["verified"], True)
        st = XE.decide(st, "CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": t.ts + 120}, t.ts + 120)
        self.assertIsNone(view(st)["closed"])                           # a tag check taken from an old log ships nothing while the done-check is void

    def test_a_revert_ends_the_flag(self):
        t = self.flagged()
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.s["merged"], text(t.s)), (None, None))
        self.assertEqual(t.stage, 0)                                    # the body edit had already voided the stamp (LINT.json BODY_EDITED, to 0): the row goes where the revert leaves it


class ShownInEveryReport(unittest.TestCase):
    def setUp(self):
        self.l = L(8)
        self.assertIsNone(self.l.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}))
        self.flag = text(self.l.s)
        self.assertRegex(self.flag or "", FLAG)

    def test_the_row_and_the_read_api(self):
        con = self.l.con
        row = con.execute("SELECT stage, flags, blocked_by FROM tickets WHERE ticket='T'").fetchone()
        self.assertEqual((row["stage"], json.loads(row["flags"])["done_void"]), (7, self.flag))
        self.assertTrue(row["blocked_by"].startswith(self.flag))
        self.assertEqual(readapi.ticket(con, "T")["done_void"], self.flag)
        self.assertEqual(readapi.tickets(con)["tickets"][0]["done_void"], self.flag)

    def test_the_state_line_and_the_report_lines(self):
        s = self.l.s
        self.assertIn(self.flag, scheduler.state_line("T", s))
        self.l.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "hours": 9})
        lines = scheduler.report_lines(self.l.con)
        self.assertTrue(lines and all(self.flag in x[2] for x in lines), lines)

    def test_the_door_refuses_and_the_log_folds_the_same(self):
        self.assertIn("refused until a new DONE_CHECK", self.l.do("Head", dict(CLOSE)) or "")
        self.assertIn("refused until a new DONE_CHECK", self.l.do("Head", dict(TAG_CHECK)) or "")
        self.assertTrue(self.l.rebuilt_equal())
        self.assertIsNone(self.l.do("Product Manager", dict(DONE)))
        self.assertIsNone(self.l.do("Head", dict(TAG_CHECK)))
        self.assertEqual((self.l.s["stage"], self.l.s["blocked_by"], text(self.l.s)), (7, None, None))
        self.assertIsNone(readapi.ticket(self.l.con, "T")["done_void"])
        self.assertTrue(self.l.rebuilt_equal())


class TheFilesSayIt(unittest.TestCase):
    def test_done_and_tag_list_both_edits_and_the_stage_stays(self):
        for g in ("DONE", "TAG"):
            rs = json.loads((RULES / f"{g}.json").read_text())
            for change in EDITS:
                with self.subTest(gate=g, change=change):
                    v = rulesets.void_for(rs, change)
                    self.assertIsNotNone(v)
                    self.assertEqual((v["to_stage"], v["blocked_by"]), ("stays", f"done-check void: {change} at <time>"))

    def test_the_files_validate(self):
        self.assertEqual({g: rulesets.validate(rs) for g, rs in rulesets.load_all().items() if rs.get("kind") == "gate" and rulesets.validate(rs)}, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
