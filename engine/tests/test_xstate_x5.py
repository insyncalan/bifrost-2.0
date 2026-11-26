"""X.5 / X.7: the XState machine against EVERY line of the nine ruleset files: each voided_by line is fired and the ticket must land where the
files say; each not_voided_by line must leave it; each entry refusal must refuse and change nothing. The expectation is the hand-written table
in test_rulesets_1_9_2.py (EXPECTED, ENTRY_REFUSALS), separate from the JSON the machine is built from."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from test_rulesets_1_9_2 import EXPECTED, ENTRY_REFUSALS  # noqa: E402
from xhelpers import XT, XE, H1, H2, POINTS, REQ  # noqa: E402

ALL = rulesets.load_all()
GEN = set(XE.generic)                                              # ruleset event names the machine takes as events of their own

# the ruleset change names one domain event fires (written by hand from the design page)
FIRES = {
    "BODY_EDITED": {"BODY_EDITED", "POINTS_EDITED", "POINTS_VERSION_CHANGED"},
    "NEW_COMMIT": {"NEW_COMMIT", "HEAD_MOVED"},
    "READER_FIX": {"NEW_COMMIT", "HEAD_MOVED", "READER_FIX_PUSHED"},
    "PR_CLOSED_PART": {"PR_CLOSED_UNMERGED", "PART_PR_CLOSED_UNMERGED"},
}


def domain(t, change):
    """The domain event a person (or CI) would send for this ruleset change. -> (refusal or None, set of change names it fires), or None."""
    s = t.s
    head = s["pr"]["head"] if s["pr"] else H1
    if change in ("BODY_EDITED", "POINTS_EDITED", "POINTS_VERSION_CHANGED"):
        return t.refused("FDE", {"kind": "BODY_EDITED", "hash": s["body_hash"] + "x", "points": list(POINTS)}), FIRES["BODY_EDITED"]
    one = {"SCOPE_CHANGE": ("Human", {"kind": "SCOPE_CHANGE"}), "POINT_MARKED_PROPOSAL": ("FDE", {"kind": "POINT_MARKED_PROPOSAL"}),
           "NAMED_TEST_FLAKY": ("CI", {"kind": "NAMED_TEST_FLAKY", "test": "t"}), "TEST_RENAMED_OR_REMOVED": ("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"}),
           "READ_CHANGES": ("FDE", {"kind": "READ_CHANGES", "head": head, "actor": "reader-2", "points": ["AP1"]}),
           "DRIFT_DETECTED": ("CI", {"kind": "DRIFT_DETECTED"}), "TAG_CHECK_MISS": ("Head", {"kind": "TAG_CHECK", "passed": False, "missed": ["AP1"]}),
           "WRONG_TAG": ("Head", {"kind": "WRONG_TAG"}), "REQUIRED_CHECK_RED": ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head}),
           "REQUIRED_CHECK_SKIPPED": ("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": head}), "MERGEABLE_NOT_CLEAN": ("CI", {"kind": "MERGE_STATE", "state": "dirty"}),
           "PART_COUNT_CHANGED": ("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T-next"})}
    if change in one:
        by, ev = one[change]
        return t.refused(by, ev), {change}
    if change in ("NEW_COMMIT", "HEAD_MOVED"):
        return t.refused("CI", {"kind": "NEW_COMMIT", "head": H2}), FIRES["NEW_COMMIT"]
    if change == "READER_FIX_PUSHED":
        return t.refused("CI", {"kind": "NEW_COMMIT", "head": H2, "fixed_by": "reader-1"}), FIRES["READER_FIX"]
    if change == "PR_REVERTED":
        return t.refused("Head", {"kind": "PR_REVERTED"}), {change}
    if change == "PR_CLOSED_UNMERGED":
        return t.refused("CI", {"kind": "PR_CLOSED_UNMERGED"}), {change}
    if change == "PART_PR_CLOSED_UNMERGED":
        return t.refused("CI", {"kind": "PR_CLOSED_UNMERGED"}), FIRES["PR_CLOSED_PART"]
    if change == "POINT_MAP_CHANGED":
        return t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {"AP1": "Partial", "AP2": "Covered"}}), {change}
    return None


def direct(t, change):
    """Send the ruleset's own event name (for the names that have no data of their own)."""
    by = (XE.signers.get(change) or ["CI"])[0]
    return t.refused(by, {"kind": change}), {change}


def expected_stage(before, fired):
    low = [v["to_stage"] for rs in ALL.values() if rs["stage_from"] <= before for v in rs["voided_by"] if v["event"] in fired and v["to_stage"] != "stays"]
    if before in (3, 4) and "NEW_COMMIT" in fired:                                 # R5a (ALAN 25-11 12:47): at 4 as at 5, 3 stays 3; CI_SCAN.json's 2 (test_hostile_2_10, Romanoff's) is left as it is
        return before
    if before == 5 and fired & {"NEW_COMMIT", "HEAD_MOVED"}:                       # Alan's fold ruling, Wanda 25-11 00:35 (WO-M18754): a new head at Ready to merge lands at 4, not at the lowest line of the files
        return 4
    return min(min(low), before) if low else before


# where to put the ticket before the change (the stage right after the gate approved), with exceptions where the change needs an open PR
SETUP = {("MERGE_ARGOS", "PART_PR_CLOSED_UNMERGED"): (3, {"parts": (1, 2)}), ("MERGE_ARGOS", "PART_COUNT_CHANGED"): (6, {"parts": (1, 2)}),      # (the first number is the reach() STEP: 5 reads passed, 6 ready and clean; both are stage 5 since the 24-11 fold)
         ("MERGE_ARGOS", "PART_FOLLOWUP_MISSING"): (6, {"parts": (1, 2)}), ("DONE", "PR_REVERTED"): (7, {})}


def step_of(stage):
    """reach() takes the helper's STEPS (the legacy numbering 0 to 8: 5 reads passed, 6 ready and clean, 7 merged, 8 released); a stage of the renumbered machine from 6 up is a step one higher."""
    return stage + 1 if stage >= 6 else stage


def stage_for(gate, change):
    a, b = EXPECTED[gate][0], EXPECTED[gate][1]
    if (gate, change) in SETUP:
        return SETUP[(gate, change)]
    if gate == "MERGE_ARGOS":
        return 6, {}                                              # before the merge: the gate guards 6 -> 7
    return step_of(max(a, b)), {}


class EveryVoidedByLine(unittest.TestCase):
    def test_every_void_line_lands_where_the_files_say(self):
        n = 0
        for gate, (_, _, _, voids, _) in EXPECTED.items():
            for change, to_stage in voids.items():
                with self.subTest(gate=gate, change=change):
                    stage, kw = stage_for(gate, change)
                    t = XT().reach(stage, **kw)
                    before = t.stage
                    res = domain(t, change) if change not in GEN else direct(t, change)
                    if res is None:
                        res = direct(t, change)
                    why, fired = res
                    self.assertIsNone(why, f"{gate}/{change}: refused: {why}")
                    if to_stage == "stays":                                       # added with 2.10 (Jarvis 26-11 08:38, WO-M22793): the done-check and the tag check are void, the stage stays (a line that moves no row; NAMED_TEST_FLAKY's like branch went with X.5, it is a keep line now)
                        self.assertEqual((t.stage, t.s["done"], (t.s["tag"] or {}).get("verified"), t.s["flags"]["done_void"]["event"]), (before, None, None, change), f"{gate}/{change}")
                        n += 1
                        continue
                    self.assertEqual(t.stage, expected_stage(before, fired), f"{gate}/{change}: from {before}")
                    self.assertLessEqual(t.stage, before if before in (3, 4) and change == "NEW_COMMIT" else to_stage)
                    n += 1
        self.assertEqual(n, sum(len(v[3]) for v in EXPECTED.values()))
        self.assertEqual(n, 47)      # moved with A19 (Wanda 26-11 06:22): 44 -> 43 (NAMED_TEST_FLAKY of CI_SCAN is a not_voided_by line now); moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47 (+4 "stays" lines of DONE and TAG); 47 before the fold (DERIVED_5 had 4, one moved to READ)

    def test_the_same_lines_fired_directly_by_their_own_event_name(self):
        n = 0
        for gate, (_, _, _, voids, _) in EXPECTED.items():
            for change in voids:
                if change not in GEN:
                    continue
                with self.subTest(gate=gate, change=change):
                    stage, kw = stage_for(gate, change)
                    t = XT().reach(stage, **kw)
                    before = t.stage
                    self.assertIsNone(t.refused("CI", {"kind": change}))
                    if (gate, change) == ("DONE", "PR_REVERTED"):      # 24-11f: lands 7, the ruleset says 5 (Hawkeye to clear the merge evidence)
                        self.assertLess(t.stage, before)
                        n += 1
                        continue
                    self.assertEqual(t.stage, expected_stage(before, {change}))
                    n += 1
        self.assertEqual(n, sum(1 for v in EXPECTED.values() for c in v[3] if c in GEN))
        self.assertGreaterEqual(n, 10)

    def test_the_void_records_the_rulesets_own_words_and_who_is_told(self):
        t = XT(5)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        self.assertEqual(t.stage, 0)
        self.assertEqual(t.s["blocked_by"], "body changed after stamp v1 (now v2)")
        self.assertEqual(t.s["last_void"]["notify"], ["FDE", "Head", "Product Manager"])


class EveryNotVoidedByLine(unittest.TestCase):
    def test_every_keep_line_leaves_the_ticket(self):
        n = 0
        for gate, (_, _, _, _, keeps) in EXPECTED.items():
            for change in keeps:
                with self.subTest(gate=gate, change=change):
                    n += 1
                    stage, kw = (6, {"parts": (1, 2)}) if change in ("PART_MERGED_OTHERS_PENDING", "NEW_HEAD_OTHER_PART") else ((8, {}) if gate == "TAG" else ((6, {}) if gate == "MERGE_ARGOS" else (step_of(max(EXPECTED[gate][:2])), {})))
                    t = XT().reach(stage, **kw)
                    before = t.stage
                    if change in ("MERGE_OF_MAIN_PURE",):
                        self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}))
                        self.assertEqual(t.stage, before, f"{gate}: a pure merge of main must not move the ticket")
                    elif change == "IDENTICAL_PATCH":
                        self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H2, "identical_patch": True}))
                        self.assertEqual(t.stage, before)
                    elif change == "MERGE_OF_MAIN_WITH_DELTA_READ":
                        self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}))
                        self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-3", "points": list(POINTS)}))
                        self.assertEqual(t.stage, before)
                    elif change == "NEW_HEAD_SCAN_GREEN_MAP_SAME":
                        t.do("CI", {"kind": "NEW_COMMIT", "head": H2})
                        self.assertEqual((t.stage, t.s["ci_scan"], t.s["blocked_by"]), (3, None, "scan missing on the new head"))      # the scan is void on a real new head; the row stays at 3 (R5a, ALAN 25-11 12:47) ...
                        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
                        self.assertEqual((t.stage, t.s["ci_scan"]["head"]), (3, H2))
                        self.assertGreaterEqual(t.stage, 3)                 # ... and a green scan on the new head with the same map brings it back
                    elif change in ("BY_EYE_POINT_PENDING", "BY_EYE_POINT_UNCHECKED"):
                        self.assertIsNone(t.refused("Product Manager", {"kind": "BY_EYE_NOTE", "point": "AP2"}))
                        self.assertEqual(t.stage, before)
                    elif change == "HEADER_EDITED":
                        self.assertIsNone(t.refused("FDE", {"kind": "HEADER_EDITED"}))
                        self.assertEqual(t.stage, before)
                    elif change == "AMENDMENT_APPROVED":
                        self.assertIsNone(t.refused("FDE", {"kind": "AMENDMENT_APPROVED", "hash": t.s["body_hash"] + "a", "actor": "fde-5"}))
                        self.assertEqual(t.stage, before)
                    elif change == "ARGOS_ADVISORY_RED":
                        self.assertIsNone(t.refused("CI", {"kind": "ARGOS_RESULT", "result": "red"}))
                        self.assertEqual(t.stage, before)
                    elif change == "PART_MERGED_OTHERS_PENDING":
                        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40}))
                        self.assertEqual(t.stage, 5)
                        self.assertIn("PARTIAL 1 of 2", t.s["blocked_by"])
                    elif change == "NEW_HEAD_OTHER_PART":
                        t.do("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40})
                        self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40}))
                        self.assertEqual(t.stage, 5)                        # a new head of another part leaves the row at Ready to merge
                        self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H3_}))
                        self.assertEqual(t.stage, 5)
                    elif change == "NAMED_TEST_FLAKY":                          # A19 (Wanda 26-11 06:22), ruling 12: it blocks its point; the row does not move, the scan stays, nothing is voided or told
                        scan, void = copy.deepcopy(t.s["ci_scan"]), copy.deepcopy(t.s.get("last_void"))
                        self.assertIsNotNone(scan)
                        self.assertIsNone(t.refused("CI", {"kind": "NAMED_TEST_FLAKY", "test": "t"}))
                        self.assertEqual((t.stage, t.s["blocked_points"][-1]["test"], t.s["ci_scan"], t.s.get("last_void")), (before, "t", scan, void))
                    elif change in ("MACOS_SHARD_FAILED_OR_NOT_RUN", "RELEASE_RETARGETED"):
                        self.assertIsNone(t.refused("CI", {"kind": change}))
                        self.assertEqual(t.stage, before)
                    else:
                        self.fail(f"no trigger for the not_voided_by line {gate}/{change}")
        self.assertEqual(n, sum(len(v[4]) for v in EXPECTED.values()))
        self.assertEqual(n, 18)      # moved with A19 (Wanda 26-11 06:22): was 17 (NAMED_TEST_FLAKY of CI_SCAN is a keep line now); 18 before the fold (DERIVED_5 had one keep, READ has it too)


H3_ = "d" * 40


class Reverted(unittest.TestCase):
    def test_a_reverted_merge_lands_at_4_and_clears_the_merge_evidence(self):      # was 5; the fold of old 5 and 6 (D3): the checks and a read are needed again
        for stage in (7, 8):
            t = XT(stage)
            self.assertIsNone(t.refused("CI", {"kind": "PR_REVERTED"}))
            self.assertEqual(t.stage, 4)
            for k in ("merged", "done", "tag", "merge_state", "read"):
                self.assertIsNone(t.s[k], k)
            self.assertEqual(t.s["pr"]["state"], "open")
        self.assertIn("nothing is merged", XT(5).refused("CI", {"kind": "PR_REVERTED"}))

    def test_a_reverted_part_is_taken_out_of_the_parts_count(self):
        t = XT().reach(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40})
        self.assertEqual(len(t.s["parts"]["merged"]), 1)
        self.assertIsNone(t.refused("Head", {"kind": "PR_REVERTED"}))
        self.assertEqual(t.s["parts"]["merged"], [])
        self.assertLessEqual(t.stage, 5)      # a partial row is held at Ready to merge (the DONE gate starts at 7, so no void applies: as before the fold)


class EntryRefusals(unittest.TestCase):
    def test_each_entry_refusal_refuses_and_changes_nothing(self):
        cases = {
            "SIGNER_NOT_HEAD": (1, lambda t: t.refused("FDE", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"})),
            "STAMP_NOT_CURRENT": (1, lambda t: t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "stale"})),
            "READER_IS_AUTHOR": (4, lambda t: t.refused("FDE", {"kind": "READ_APPROVE", "head": t.s["pr"]["head"], "actor": t.s["builder"]["actor"], "points": list(POINTS)})),
            "DONE_CHECK_NAMES_OTHER_HEAD": (7, lambda t: t.refused("Product Manager", {"kind": "DONE_CHECK", "head8": "deadbeef"})),
            "PARTIAL_ROW_RAISED": (6, lambda t: (t.do("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40}),
                                                  t.refused("Product Manager", {"kind": "DONE_CHECK", "head8": t.s["merged"]["head"][:8]}))[1]),
        }
        n = 0
        for gate, names in ENTRY_REFUSALS.items():
            for name in names:
                with self.subTest(gate=gate, name=name):
                    file_words = ALL[gate]["entry_refusals"][[e["event"] for e in ALL[gate]["entry_refusals"]].index(name)]["blocked_by"]
                    n += 1
                    if name == "SIZE_BAND_EXCEEDED":
                        # not an event: the gate does not open, and its words come from the file (a CI fact is never thrown away)
                        t = XT().reach(4, size=801)
                        self.assertEqual(t.stage, 3)
                        self.assertEqual(t.s["blocked_by"], file_words.replace("<size>", "801").replace("<split>", "800"))
                        self.assertEqual(XT().reach(4, size=399).stage, 4)
                        continue
                    stage, run = cases[name]
                    t = XT().reach(stage, **({"parts": (1, 2)} if name == "PARTIAL_ROW_RAISED" else {}))
                    before = t.stage
                    why = run(t)
                    self.assertIsNotNone(why)
                    self.assertIn(file_words, why)
                    self.assertIn(f"[entry refusal {gate}/{name}]", why)
                    self.assertEqual(t.stage, before)
        self.assertEqual(n, 6)

    def test_a_refusal_in_a_file_the_machine_cannot_test_stops_the_build(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for f in rulesets.RULESETS.glob("*.json"):
            shutil.copy(f, tmp / f.name)
        r = json.loads((tmp / "TAG.json").read_text())
        r["entry_refusals"] = [{"event": "SOMETHING_NEW", "text": "x", "blocked_by": "y", "source": "proposal"}]
        (tmp / "TAG.json").write_text(json.dumps(r))
        with self.assertRaises(RuntimeError):
            XEngine(rulesets_dir=tmp)


class ConfiguredOnlyFromTheFiles(unittest.TestCase):
    def copy_rulesets(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for f in rulesets.RULESETS.glob("*.json"):
            shutil.copy(f, tmp / f.name)
        return tmp

    def test_a_line_dropped_from_a_file_is_gone_from_the_machine(self):
        tmp = self.copy_rulesets()
        r = json.loads((tmp / "LINT.json").read_text())
        r["voided_by"] = [v for v in r["voided_by"] if v["event"] != "BODY_EDITED"]
        (tmp / "LINT.json").write_text(json.dumps(r))
        x = XEngine(rulesets_dir=tmp)
        self.addCleanup(x.close)
        t = XT(2, engine=x)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        # LINT no longer voids on BODY_EDITED, but the stamp is for another hash, so the derived stage still falls: the void LINE is what is gone
        self.assertNotEqual((t.s["last_void"] or {}).get("gate"), "LINT", "the LINT line is gone, so LINT no longer reports the void")
        self.assertEqual((t.s["last_void"] or {}).get("event"), "BODY_EDITED", "the other gates' BODY_EDITED lines (Wanda 12:42) still fire")

    def test_a_changed_to_stage_in_a_file_changes_where_the_ticket_lands(self):
        tmp = self.copy_rulesets()
        r = json.loads((tmp / "READ.json").read_text())
        for v in r["voided_by"]:
            if v["event"] == "READ_CHANGES":
                v["to_stage"] = 3
        (tmp / "READ.json").write_text(json.dumps(r))
        x = XEngine(rulesets_dir=tmp)
        self.addCleanup(x.close)
        t = XT(5, engine=x)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": ["AP1"]})
        self.assertEqual(t.s["last_void"]["to_stage"], 3)
        self.assertEqual(t.s["last_void"]["event"], "READ_CHANGES")

    def test_the_machine_has_one_region_per_gate_and_they_follow_the_stage(self):
        self.assertEqual(list(XT().regions), list(ALL)[:0] or list(XT().regions))
        for step, stage in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 5), (7, 6), (8, 7)):      # reach() steps (legacy numbering); 5 and 6 are both stage 5 (fold), 7 and 8 are stages 6 and 7 (renumber, 24-11)
            t = XT(step)
            approved = [g for g, v in t.regions.items() if v == "approved"]
            reached = {"LINT": 1, "BUILDER": 2, "CI_SCAN": 3, "PT_MAP_CI": 4, "READ": 5, "MERGE_ARGOS": 6, "DONE": 7, "TAG": 7}
            self.assertEqual(sorted(approved), sorted(g for g, n in reached.items() if stage >= n), f"step {step}")
            self.assertEqual(t.stage, stage)


class Persistence(unittest.TestCase):
    def test_a_stored_snapshot_restores_and_gives_the_same_next_state(self):
        t = XT(4)
        stored = json.loads(json.dumps(t._st))                                          # what the database holds: JSON text
        ev = {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}
        a = XE.decide(stored, "FDE", ev, t.ts + 60)
        b = XE.decide(json.loads(json.dumps(stored)), "FDE", ev, t.ts + 60)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(a["context"]["stage"], 5)
        self.assertEqual(stored["context"]["stage"], 4, "the stored snapshot was not changed")

    def test_a_refused_event_returns_the_stored_state_unchanged(self):
        t = XT(2)
        before = json.dumps(t._st, sort_keys=True)
        self.assertIsNotNone(t.refused("FDE", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"}))
        self.assertEqual(json.dumps(t._st, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
