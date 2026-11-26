"""25-11, gaps of the mutant list on 4a2ae7b (groups stamp, late, parts, ret), tests only. Asked here: an amendment on a PARTIAL row whose stamp a scope change took is refused in the words of the stamp; a revert or a wrong tag told on a closed row is never lost
(ruling C): a machine asked alone lands it at the REOPEN, also one of a part while no merge of the row stands, and one stored before the list was kept; a look, or an event that says `lands` itself, ends no alarm (ruling c); PART_COUNT_CHANGED is signed by the five roles
and voids by its line of MERGE_ARGOS.json (the Head is told)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, OBS  # noqa: E402
from xhelpers import H2, POINTS, REQ, XE, XT  # noqa: E402

COUNT = {"kind": "PART_COUNT_CHANGED"}


def second(t, pr=2101, head=H2):
    """The next part of the row: opened, checked, read and merged."""
    t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    t.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40})


class Stamp(unittest.TestCase):
    def test_a_partial_row_with_no_stamp_at_all_is_told_it_needs_one(self):
        t = XT(7, parts=(1, 2))
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        self.assertEqual((t.stage, t.s["lint"]), (5, None))
        for by, ev in (("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v9", "actor": "fde-3"}), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})):
            self.assertRegex(t.refused(by, ev) or "", "needs the current REVIEW APPROVE and Ready check first$", ev["kind"])
        self.assertEqual(XE.decide(t._st, "FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v9", "actor": "fde-3"}, t.ts + 1, fold=True)["context"]["body_hash"], "v9")      # an old log folds


class Late(unittest.TestCase):
    def test_a_late_revert_of_a_part_lands_while_no_merge_of_the_row_stands(self):
        rows = []
        for shut in (True, False):
            t = XT(7, parts=(1, 3))
            second(t)
            t.do("CI", {"kind": "PR_REVERTED"})
            self.assertEqual((t.s["merged"], [p["pr"] for p in t.s["parts"]["merged"]]), (None, [2100]))
            if shut:
                t.do("Head", dict(CLOSE))
            t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
            self.assertEqual(bool(t.s["late_alarm"]), shut)
            if shut:
                t.do("Head", {"kind": "REOPEN"})
            rows.append({k: t.s[k] for k in ("stage", "merged", "pr", "read", "ci_scan", "checks", "merge_state", "late_alarm", "taken_back")} | {"parts": t.s["parts"]["merged"]})
        self.assertEqual(rows[0], rows[1])
        self.assertEqual((rows[0]["parts"], rows[0]["late_alarm"], rows[0]["taken_back"]), ([], None, ["2101", "2100"]))

    def old(self, by, kind):
        """A closed Released row whose alarm older code stored: the text alone."""
        t = XT(8)
        t.do("Head", dict(CLOSE))
        t.do(by, {"kind": kind})
        self.assertEqual(t._st["context"]["late_alarm"].pop("events")[0]["kind"], kind)
        return t

    def test_one_stored_before_the_list_was_kept_lands_as_the_kind_it_was(self):
        for by, kind in (("CI", "PR_REVERTED"), ("Head", "WRONG_TAG")):
            t = self.old(by, kind)
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.s["merged"] is None, bool(t.s["tag"] and t.s["tag"].get("wrong")), t.s["late_alarm"]), (kind == "PR_REVERTED", kind == "WRONG_TAG", None))

    def test_one_stored_before_the_list_was_kept_is_listed_with_nobody_s_name(self):
        for by, kind in (("CI", "PR_REVERTED"), ("Head", "WRONG_TAG")):
            t = self.old(by, kind)
            since = t.s["late_alarm"]["since"]
            t.do("Head", {"kind": "WRONG_TAG"})
            self.assertEqual([{k: v for k, v in e.items() if k != "n"} for e in t.s["late_alarm"]["events"]], [{"kind": kind, "by": None, "ts": since}, {"kind": "WRONG_TAG", "by": "Head", "ts": t.ts}])

    def test_an_event_that_says_it_lands_ends_no_alarm(self):
        for kind in ("PR_REVERTED", "WRONG_TAG"):
            t = XT(8)                                                                                  # opened by a look: the alarm stays for the Head (ruling c)
            t.do("CI", OBS(t, "closed"))
            t.do("CI", {"kind": kind})
            t.do("CI", OBS(t, "open"))
            alarm = t.s["late_alarm"]
            t.do("Head", {"kind": "OWNER_SET", "owner": "banner", "lands": "ledger"})
            t.do("CI", dict(OBS(t, "open"), lands="ledger"))
            self.assertEqual((t.s["closed"], t.s["late_alarm"]), (None, alarm))
            self.assertIsNotNone(alarm)
            u = XT(8)                                                                                  # the Head's close stays: still closed
            u.do("Head", dict(CLOSE))
            u.do("CI", {"kind": kind})
            alarm = u.s["late_alarm"]
            for state in ("open", "closed", "open"):
                u.do("CI", dict(OBS(u, state), lands="ledger"))
                self.assertEqual((u.s["closed"]["kind"], u.s["late_alarm"]), ("withdrawn", alarm), state)


class Parts(unittest.TestCase):
    def test_part_count_changed_is_signed_by_the_five_roles(self):
        for by in ("CI", "FDE", "Head", "Human", "Product Manager"):
            t = XT(6, parts=(1, 2))
            self.assertIsNone(t.refused(by, dict(COUNT)), by)
            self.assertEqual(t.s["blocked_by"], "part count changed: titles and row disagree", by)
        for by in ("Scheduler", "wanda"):
            self.assertIn("may be signed by", XT(6, parts=(1, 2)).refused(by, dict(COUNT)) or "", by)

    def test_part_count_changed_voids_by_its_line_of_the_file(self):
        for parts in (None, (1, 2)):
            t = XT(6, parts=parts)
            t.do("CI", dict(COUNT))
            v = t.s["last_void"] or {}
            self.assertEqual((v.get("gate"), v.get("event"), v.get("to_stage"), v.get("notify"), v.get("blocked_by"), v.get("ts")), ("MERGE_ARGOS", "PART_COUNT_CHANGED", 5, ["Head"], "part count changed: titles and row disagree", t.ts))
            self.assertEqual((t.stage, t.s["flags"]["voids"]), (5, 1))
            self.assertIsNotNone(t.s["read"])


if __name__ == "__main__":
    unittest.main()
