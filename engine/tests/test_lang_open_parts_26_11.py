"""Lang surv-open, 26-11, on 6b2bbf9: one test for each 'open' group gap mutant of core.mjs (the Q11 open-part logic) that survived the stage-2 set on 1692807
(leads/Lang-W2-gap-nogap-core-a-1692807-26-11.md, -b) and the whole suite on 6b2bbf9 (leads/Lang-surv-open-6b2bbf9-26-11.md). Placed again on 6b2bbf9 by line text.
New file only, no existing test touched. Goes to build/tests/. Each test passes on 6b2bbf9 and fails with its mutant (runs: the lead above).

  id 192 core.mjs:194  `OPEN_PART.has(Number(k))` -> `true`                     -> Files.test_an_escalated_loop_of_the_open_part_below_reads_holds_the_row
  id 193 core.mjs:194  `stage > Number(k)` -> `stage >= Number(k)`              -> OwnStage.test_derive_of_a_row_held_at_its_own_stage_gives_the_evidence_reason
  id 195 core.mjs:209  OPEN_PART `[3, 4]` -> `[2, 3, 4]`                         -> Files.test_an_escalated_loop_of_the_open_part_below_reads_holds_the_row
  id 206 core.mjs:232  `"CHECK_RED" ?` -> `"CHECK_RED" || kind === "CHECK_SKIPPED" ?` -> Files.test_a_skipped_check_of_the_open_part_is_not_counted_in_its_loop
Not here (the lead says why): 209 (equivalent: a non-PARTIAL row with an escalated stage 3 loop is never at 5). The other 13 of the 18 (194 196 197 198
199 201 202 203 204 208 210 211 213) are killed by test_gaps_old_25_11 on 6b2bbf9. 192 195 206 differ only under an edited gate file (class Files, as
test_gaps_old_25_11.Files).
"""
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
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

MAP = {p: "Covered" for p in POINTS}
NOTE = ("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})                                 # an event that moves nothing
ESC3 = "escalated to Head after 3 attempts: "


def red(t, cause="x"):
    t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": t.s["pr"]["head"], "cause": cause})


def open_part(green=True, engine=None):
    """A PARTIAL row (1 of 2 merged); its open part is PR 2101 on H2: at 4 (no read yet) when its checks are green, at 3 when not."""
    t = XT(6, engine=engine, parts=(1, 2))
    t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
    t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 100})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
    if green:
        t.green(H2)
    return t


def loops(t):
    return {k: (v["attempts"], bool(v["escalated"])) for k, v in (t.s.get("loops") or {}).items()}


class OwnStage(unittest.TestCase):
    def test_derive_of_a_row_held_at_its_own_stage_gives_the_evidence_reason(self):
        """Kills id 193. Rests on core.mjs:193-194 as built (an escalated loop holds the stage above it; at its own stage the row's reason is set by
        showEscalation, core.mjs:226, not by derive). Observable only through the engine's derive() (xengine.py:136), whose second value differs.
        QUESTION FOR THE HEAD: nothing ruled says what derive() returns as the reason here; this test holds the code."""
        t = XT(3)
        for _ in range(3):
            red(t)
        stage, why = XE.derive(t._st)
        self.assertEqual(stage, 3)
        self.assertFalse(why.startswith("escalated"), why)
        self.assertTrue(t.s["blocked_by"].startswith(ESC3), t.s["blocked_by"])


class Files(unittest.TestCase):
    """A gate file's loop is data (as test_gaps_old_25_11.Files): where today's files cannot reach a line, the test edits a copy of one gate file."""

    def rules(self, **over):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        for f in Path(rulesets.__file__).resolve().parent.parent.joinpath("rulesets").glob("*.json"):
            body = json.loads(f.read_text())
            if f.stem in over:
                body["loop"].update(over[f.stem])
            (d / f.name).write_text(json.dumps(body))
        e = XEngine(d)
        self.addCleanup(e.close)
        return e

    def test_an_escalated_loop_of_the_open_part_below_reads_holds_the_row(self):
        """Kills ids 192 and 195 (equivalent with today's files: no file of today counts a fact of a PARTIAL row in a loop below 3). Rests on core.mjs:194
        and :209 as built: Q11 (PROVISIONAL) frees only the loops of 3 and 4 of the open part; any other escalated loop holds its stage (I2, plan box
        2.15). With CI_SCAN counting CHECK_RED (cap 1), a red run of an open part at 2 escalates the stage 2 loop and the row is held at 2.
        QUESTION FOR THE HEAD: no ruling says what an escalated loop below 3 of the open part does to a PARTIAL row (the row then shows 2, not 5);
        this test holds the code."""
        e = self.rules(CI_SCAN={"counts": ["CHASE", "CHECK_RED"], "cap": 1})
        t = XT(6, engine=e, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 100})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "PARTIAL 1 of 2: waiting for the other parts (the open part is at stage 2)"))
        red(t)
        t.do(*NOTE)
        self.assertEqual((t.stage, loops(t)), (2, {"2": ({"_": 1}, True)}))
        self.assertTrue(t.s["blocked_by"].startswith("escalated to Head after 1 attempts: "), t.s["blocked_by"])

    def test_a_skipped_check_of_the_open_part_is_not_counted_in_its_loop(self):
        """Kills id 206. Rests on Q11 as built (core.mjs:231-232, PROVISIONAL): only a CHECK_RED (and a CHANGES read) of the open part of a PARTIAL row
        counts in the open part's loop; any other fact counts at the row's own stage (5). With PT_MAP_CI counting CHECK_SKIPPED too, a skipped check
        counts at 3 for a row at 3, and not for the open part of a PARTIAL row. QUESTION FOR THE HEAD: no ruling names CHECK_SKIPPED of the open part
        (no file of today counts it); this test holds the code."""
        e = self.rules(PT_MAP_CI={"counts": ["CHECK_RED", "CHECK_SKIPPED"]})
        skip = {"kind": "CHECK_SKIPPED", "name": REQ[0], "cause": "s"}
        u = XT(3, engine=e)
        u.do("CI", dict(skip, head=H1))
        self.assertEqual((u.stage, loops(u)), (3, {"3": ({"s": 1}, False)}))
        t = open_part(green=False, engine=e)
        self.assertEqual(t.s["blocked_by"], "PARTIAL 1 of 2: waiting for the other parts (the open part is at stage 3)")
        t.do("CI", dict(skip, head=H2))
        self.assertEqual((t.stage, loops(t)), (5, {}))


if __name__ == "__main__":
    unittest.main()
