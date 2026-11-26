"""Lang gapkill, 26-11, on 6b2bbf9: one test for each core.mjs gap mutant that survived the whole suite (leads/Lang-gapsurv-a-d3b871ea-26-11.md,
leads/Lang-gapslow-a-d3b871ea-26-11.md), placed again on 6b2bbf9 by line text. New file only, no existing test touched. Goes to build/tests/.
Each test passes on 6b2bbf9 and fails with its mutant (runs: leads/Lang-gapkill-6b2bbf9-26-11.md).

  id 4  core.mjs:236  drop `(kind === "CHECK_RED" || kind === "CHECK_SKIPPED") && `   -> ShortHead.test_a_merge_refused_by_the_first_letters_is_not_counted
  id 23 core.mjs:1215 `.sort().pop()` -> `.sort().shift()`                              -> EarlyChecks.test_two_short_heads_the_one_with_more_letters_told_last_counts
  id 46 core.mjs:161  `a ?? "?"` -> `a ?? "!"`                                          -> StoredFlaky.test_a_mark_stored_with_no_test_is_the_mark_with_no_test
  id 51 core.mjs:792  drop `!rs.fold && `                                               -> PartsFold.test_an_old_log_with_parts_not_whole_folds
  id 13 not carried: d3b871ea core.mjs:1190 `e.head.length !== WHOLE` is rewritten on 6b2bbf9 (core.mjs:1196-1198, `!proof`); no test here.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.common import Rejected  # noqa: E402
from xhelpers import H1, H2, REQ, XT  # noqa: E402


def stored_without_test(t, value=KeyError):
    """The row as older code stored it: its flaky marks with no test (the key missing, or null)."""
    t._st = json.loads(json.dumps(t._st))
    for b in t._st["context"]["blocked_points"]:
        if value is KeyError:
            b.pop("test", None)
        else:
            b["test"] = value
    return t


class ShortHead(unittest.TestCase):
    def test_a_merge_refused_by_the_first_letters_is_not_counted(self):
        """Kills id 4. Rests on plan box 2.15 (docs/bifrost-2.0-build-plan-24-11.md:77: the loop on stage 5, "merge refused twice, Head diagnoses") and on
        core.mjs:236 as built: an event about another head is a fact, not a run of this stage; only a red or skipped CHECK (and READ_CHANGES by 8 letters,
        LIMIT accepted by Alan 25-11 14:31 item 2) told by the first letters of the open head counts. QUESTION FOR THE HEAD: no ruling says whether a
        MERGE_REFUSED told by the first letters of the open head counts in the stage 5 loop; this test holds what the code does today (it does not)."""
        t = XT(6)
        self.assertEqual(t.stage, 5)
        t.do("Head", {"kind": "MERGE_REFUSED", "head": H1[:8], "reason": "r"})
        self.assertEqual(t.s.get("loops") or {}, {})
        t.do("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"})      # the whole head: counted once
        self.assertEqual(t.s["loops"]["5"]["attempts"], {"_": 1})
        self.assertIsNone(t.s["loops"]["5"]["escalated"])


class EarlyChecks(unittest.TestCase):
    def test_two_short_heads_the_one_with_more_letters_told_last_counts(self):
        """Kills id 23. Rests on plan box 2.4 (docs/bifrost-2.0-build-plan-24-11.md:66: checks green on the exact head) and on the code's own note
        (core.mjs:1203, Lang 25-11 04:27): what CI said of a head before the row was on it counts as it does after the push.
        QUESTION FOR THE HEAD: no ruling says which one counts when two short heads of the coming head were told for one check. The case here is one
        where the readings agree: the later word is also the one with more letters (red by 7 letters, then skipped by 8); the mutant takes the first."""
        t = XT(3)
        self.assertEqual(t.stage, 3)
        name = REQ[0]
        t.do("CI", {"kind": "CHECK_RED", "name": name, "head": H2[:7], "cause": "c7"})
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": name, "head": H2[:8], "cause": "c8"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual(t.s["early_checks"][name], {H2: {"head": H2, "result": "skipped", "cause": "c8", "counted": True}})
        self.assertEqual(t.s["blocked_by"], "required check skipped: " + name)
        self.assertEqual(t.s.get("loops") or {}, {})      # a skipped check is not counted in the stage 3 loop (PT_MAP_CI.json counts CHECK_RED)


class StoredFlaky(unittest.TestCase):
    def test_a_mark_stored_with_no_test_is_the_mark_with_no_test(self):
        """Kills id 46. Rests on the code's note at core.mjs:159 (a flaky mark stored by older code may be no text: the same value is the same test) under
        ruling 12 as the Head widened it 25-11 07:10 (core.mjs:162, PROVISIONAL), and on plan box 7.1 (docs/bifrost-2.0-build-plan-24-11.md:139: the
        existing rows are imported). QUESTION FOR THE HEAD: no plan box or answer of Alan's names a mark stored with no test; the test holds the code's
        note: such a mark is the "?" mark, so a new flaky word with no test replaces it and a removed test with no name takes it away."""
        for value in (KeyError, None):
            t = XT(6)
            t.do("CI", {"kind": "NAMED_TEST_FLAKY"})
            stored_without_test(t, value)
            t.do("CI", {"kind": "NAMED_TEST_FLAKY"})
            self.assertEqual([b.get("test", "no key") for b in t.s["blocked_points"]], ["?"], value)
            stored_without_test(t, value)
            t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED"})
            self.assertEqual(t.s["blocked_points"], [], value)


class PartsFold(unittest.TestCase):
    def test_an_old_log_with_parts_not_whole_folds(self):
        """Kills id 51. Rests on plan boxes 1.5 and 7.2 (docs/bifrost-2.0-build-plan-24-11.md:48, :140: replay the events, zero mismatches; replay equals
        the imported state) and on core.mjs:792 as built: the whole-number check is live only, a replay folds. QUESTION FOR THE HEAD: no ruling names a
        PARTS_SET with x or y not whole in an old log; the test holds what the code does today (live: refused; fold: lands as told)."""
        t = XT(2)
        ev = {"kind": "PARTS_SET", "x": 1.5, "y": 2, "follow_up_id": "T-next"}
        self.assertEqual(t.refused("Head", dict(ev)), "x and y must be whole numbers, not [1.5,2]")
        t.ts += 60
        try:
            t._st = t.E.decide(t._st, "Head", dict(ev), t.ts, fold=True)
        except Rejected as r:
            self.fail("the fold refused: %s" % r.reason)
        self.assertEqual(t.s["parts"], {"x": 1.5, "y": 2, "follow_up_id": "T-next", "merged": []})


if __name__ == "__main__":
    unittest.main()
