"""25-11 12:43, the reader of list 1 (repairs of 1692807; Q1 to Q3 firm, M20780): GitHub's later 'not planned' of a shipped row opens it, and that is a reopening as any other: an amendment refused meanwhile waits to be asked again, the row needs a new tag check, what was refused lands once and no more at the next reopening.
A reopened imported row keeps its own tag and its stage. A reason that is no text is no reason."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_closed_again_25_11 import Con  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, POINTS, REQ, XE  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}
REOPEN = {"kind": "REOPEN"}


def look(t, state, reason=None):
    return t.do("CI", {"kind": "ISSUE_OBSERVED", "state": state, "reason": reason, "seen_ts": t.ts + 60})


def evidence(t):
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
    for n in (*REQ, "Scan"):
        t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1})
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


def shipped():
    t = L(8)
    assert look(t, "closed", "completed") is None and t.s["closed"]["kind"] == "shipped"
    return t


class Opens(unittest.TestCase):
    def test_an_amendment_refused_meanwhile_is_asked_again(self):
        for reason in ("not_planned", "duplicate"):
            t = shipped()
            self.assertIsNotNone(t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"}))
            self.assertIsNone(look(t, "closed", reason))
            self.assertIsNone(t.s["closed"])
            t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
            evidence(t)
            self.assertIn("an amendment came while the row was closed", t.do("Head", dict(MERGE)) or "", reason)
            self.assertIsNone(t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"}))
            evidence(t)
            self.assertIsNone(t.do("Head", dict(MERGE)))
            self.assertTrue(t.rebuilt_equal())

    def test_it_needs_a_new_tag_check(self):
        for edit in (None, "open", "refused"):
            t = shipped()
            if edit == "refused":
                self.assertIsNotNone(t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}))
            look(t, "closed", "not_planned")
            self.assertIsNone(t.s["tag"]["verified"])
            if edit == "open":
                self.assertIsNone(t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}))
            look(t, "closed", "completed")
            self.assertIsNone(t.s["closed"], edit)
            if edit in ("open", "refused"):
                # moved with 2.10 (Jarvis 26-11 08:38; 09:21 (a)): was self.assertIsNone(t.do("Head", {"kind": "TAG_CHECK", "passed": True})) for every edit
                # 08:38: the body edit on the reopened merged row (told open, or refused while closed and landed at the reopening) voids the done-check (flag); the tag check is refused and the GitHub close is an alarm
                # naming the flag (09:21 (c)), until a new DONE_CHECK by the Product Manager, which IS the APPROVE-DONECHECK (09:21 (b))
                flag = t.s["flags"]["done_void"]["text"]
                self.assertEqual(t.do("Head", {"kind": "TAG_CHECK", "passed": True}),
                                 f"a tag check is refused: {flag}: refused until a new DONE_CHECK (APPROVE-DONECHECK by the Product Manager) on the merged head is recorded")
                self.assertEqual(t.s["gh_alarm"]["text"], f"closed on GitHub, but {flag}: not closed in the Ledger until a new done-check")
                self.assertIsNone(t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "n" * 40}))
            self.assertIsNone(t.do("Head", {"kind": "TAG_CHECK", "passed": True}))
            self.assertEqual(t.s["closed"]["kind"], "shipped")
            self.assertTrue(t.rebuilt_equal())

    def test_what_was_refused_lands_then_and_not_at_the_next_reopening(self):
        for by, ev in (("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}), ("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}), ("CI", {"kind": "MERGE_STATE", "state": "dirty"})):
            t = shipped()
            self.assertIsNotNone(t.do(by, dict(ev)))
            look(t, "closed", "not_planned")
            t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
            evidence(t)
            self.assertEqual(t.s["stage"], 5, ev)
            t.do("Head", dict(CLOSE))
            t.do("Head", dict(REOPEN))
            self.assertEqual(t.s["stage"], 5, ev)
            self.assertTrue(t.rebuilt_equal())

    def test_an_amendment_answered_is_not_asked_again(self):
        t = shipped()
        t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"})
        look(t, "closed", "not_planned")
        self.assertIsNone(t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"}))
        t.do("Head", dict(CLOSE))
        t.do("Head", dict(REOPEN))
        self.assertNotIn("amendment_refused", t.s["flags"])

    def test_the_head_s_own_close_is_not_opened(self):
        t = L(8)
        t.do("Head", dict(CLOSE))
        look(t, "closed", "completed")
        look(t, "closed", "not_planned")
        self.assertEqual(t.s["closed"]["kind"], "withdrawn")
        self.assertTrue(t.rebuilt_equal())

    def test_nobody_types_the_mark(self):
        t = shipped()
        self.assertIsNone(t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts + 60, "opens": "ledger"}))
        self.assertNotIn('"opens"', "".join(r[0] for r in t.con.execute("SELECT event FROM events")))


class Imported(unittest.TestCase):
    def test_a_reopened_row_keeps_the_tag_we_checked(self):
        for how in ("REOPEN", "open"):
            for again in (dict(release="1.3.4", tagged=True), dict(release="1.3.4", tagged=False)):
                c = Con()
                c.do("Head", {"kind": "TAG_CHECK", "passed": True}).do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
                c.do("Head", dict(REOPEN)) if how == "REOPEN" else c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open"})
                row = dict({"row": 7, "stage": 8, "title": "t2", "owner": "cap", "src": "release.json", "pr": 5}, **again)
                importer.import_rows(c.con, [row], "g.json", c.ts + 60, XE, append=True)
                self.assertEqual(c.s["tag"]["name"], "v1.3.3", (how, again))
                c.ts += 120
                c.do("Head", {"kind": "TAG_CHECK", "passed": True})
                self.assertTrue(c.s["tag"]["verified"])

    def test_one_released_by_its_own_tag_stays_at_7(self):
        for how in ("REOPEN", "open"):
            c = Con(stage=7, tagged=False)
            c.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}).do("Head", {"kind": "TAG_CHECK", "passed": True}).do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
            self.assertEqual((c.s["stage"], c.s["closed"]["kind"]), (7, "shipped"))
            c.do("Head", dict(REOPEN)) if how == "REOPEN" else c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open"})
            self.assertEqual((c.s["stage"], c.s["tag"]["verified"]), (7, None), how)
            self.assertIsNotNone(c.s["blocked_by"])
            c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open"})
            self.assertEqual(c.s["gh_alarm"]["text"], "Released in the Ledger but open on GitHub")
            c.do("Head", {"kind": "TAG_CHECK", "passed": False})
            self.assertEqual((c.s["stage"], c.s["tag"]["verified"]), (6, False))                       # a check that missed releases nothing
            c.do("Head", {"kind": "TAG_CHECK", "passed": True}).do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
            self.assertEqual(c.s["closed"]["kind"], "shipped")


class Reason(unittest.TestCase):
    def test_one_that_is_no_text_is_no_reason(self):
        for reason in ({"toString": 1}, {"a": 1}, [], ["not_planned"], 5, True):
            t = L(8)
            look(t, "closed", reason)
            self.assertEqual((t.s["closed"] or {}).get("kind"), "shipped", reason)
            self.assertIsNone(t.do("Head", dict(REOPEN)), reason)
            self.assertTrue(t.rebuilt_equal())
            self.assertEqual(view(ledger.load_state(t.con, "T"))["closed"], None)


if __name__ == "__main__":
    unittest.main()
