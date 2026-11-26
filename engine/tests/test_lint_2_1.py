"""Item 2.1 LINT: the hash, the stamp, the edit classes and the gate, driven by rulesets/LINT.json.
EXPECTED values are written by hand from the design page, separate from the JSON. The PARITY test compares the hash with the old stage-0 lint's
answer on live ledger bodies saved under tests/fixtures/ (the expected hashes were read from the old lint's output and typed in here)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import lint, rulesets  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"

LINE = """**Header: row 9, written 24-11**

## Numbered points
AP1 | the box is 40 px wide | 40 | all | all | spec
AP2 | the label reads Save | Save | all | all | spec

## Words
Box: the square around the label.

## Definition of done
AP3 | the page loads | yes | all | all | spec

## Scope
in: the box

## Source of truth
the spec page
"""
TABLE = LINE.replace(
    "AP1 | the box is 40 px wide | 40 | all | all | spec\nAP2 | the label reads Save | Save | all | all | spec\n",
    "| # | What must be true | Exact value | widths | themes | source |\n|---|---|---|---|---|---|\n"
    "| AP1 | the box is 40 px wide | 40 | all | all | spec |\n| AP2 | the label reads Save | Save | all | all | spec |\n")
H = lint.points_hash(LINE)


def approve(body, who="Alice"):
    return "REVIEW APPROVE %s %s" % (who, lint.points_hash(body))


class Hash(unittest.TestCase):
    def test_shape_and_sections(self):
        self.assertRegex(H, r"^v[0-9a-f]{8}$")
        self.assertEqual(set(lint.sections(LINE)), {"points", "words", "dod", "scope", "source"})

    def test_whitespace_only_edit_does_not_change_it(self):
        b = LINE.replace("AP1 | the box", "AP1  |   the   box").replace("\n", "  \n").replace("\n", "\r\n")   # spaces inside a point, trailing spaces, CRLF
        self.assertEqual(lint.points_hash(b), H)
        self.assertEqual(lint.points_hash("\n\n" + LINE + "\n\n\n"), H)

    def test_known_limit_spaces_inside_the_dod_are_hashed_like_the_old_lint(self):
        # the old lint only strips line ends in the DoD and words (it does not collapse inner spaces): copied exactly
        self.assertNotEqual(lint.points_hash(LINE.replace("the page loads", "the  page loads")), H)

    def test_table_and_line_form_hash_alike(self):
        self.assertNotEqual(TABLE, LINE)
        self.assertEqual(lint.points_hash(TABLE), H)

    def test_a_cell_edit_changes_it(self):
        self.assertNotEqual(lint.points_hash(LINE.replace("| 40 |", "| 41 |")), H)
        self.assertNotEqual(lint.points_hash(TABLE.replace("| 40 |", "| 41 |")), H)

    def test_words_and_dod_are_hashed(self):
        self.assertNotEqual(lint.points_hash(LINE.replace("square", "circle")), H)
        self.assertNotEqual(lint.points_hash(LINE.replace("the page loads", "the page opens")), H)

    def test_unhashed_text_is_not(self):
        for a, b in (("row 9", "row 10"), ("in: the box", "in: the box and more"), ("the spec page", "another page")):
            self.assertEqual(lint.points_hash(LINE.replace(a, b)), H, a)


class Stamps(unittest.TestCase):
    def test_none(self):
        s = lint.stamp_status(LINE, [])
        self.assertEqual((s["status"], s["approval_hash"], s["current_hash"]), ("NONE", "", H))

    def test_current_in_a_comment_and_in_the_body(self):
        s = lint.stamp_status(LINE, ["hello", approve(LINE)])
        self.assertEqual((s["status"], s["approval_hash"]), ("CURRENT", H))
        self.assertEqual(lint.stamp_status(LINE + "\n" + approve(LINE), [])["status"], "CURRENT")

    def test_stale_after_a_body_edit(self):
        new = LINE.replace("| 40 |", "| 41 |")
        s = lint.stamp_status(new, [approve(LINE)])
        self.assertEqual((s["status"], s["approval_hash"], s["current_hash"]), ("STALE", H, lint.points_hash(new)))

    def test_last_stamp_counts_and_order_problem_is_flagged(self):
        new = LINE.replace("| 40 |", "| 41 |")
        s = lint.stamp_status(new, [approve(new), approve(LINE)])
        self.assertEqual((s["status"], s["order_problem"]), ("STALE", True))
        self.assertEqual(lint.stamp_status(new, [approve(LINE), approve(new)])["status"], "CURRENT")

    def test_a_short_prefix_stamp_matches_like_the_old_lint(self):
        self.assertEqual(lint.stamp_status(LINE, ["REVIEW APPROVE Alice " + H[:7]])["status"], "CURRENT")   # 6 hex after the v

    def test_prose_that_quotes_the_phrase_is_not_a_stamp(self):
        # the old lint regex needs 'REVIEW APPROVE <word> v<6 to 40 hex>'; a READY comment that names the format is not one
        for t in ("READY. Please add a line REVIEW APPROVE <name> v<hash> when you agree.",
                  "READY: the REVIEW APPROVE stamp is still missing",
                  "Ready check done; REVIEW APPROVE Alice vNOTHEX needs a real hash",
                  "REVIEW APPROVE Alice v12345 is too short"):
            self.assertEqual(lint.parse_stamps("", [t]), [], t)
            self.assertEqual(lint.stamp_status(LINE, [t])["status"], "NONE", t)

    def test_known_limit_same_as_the_old_lint(self):
        # the old lint takes any 'REVIEW APPROVE x v<hex>' anywhere, even inside prose; so do we (recorded, not widened here)
        self.assertEqual(lint.stamp_status(LINE, ["I wrote REVIEW APPROVE Alice " + H + " earlier"])["status"], "CURRENT")


class Classify(unittest.TestCase):
    def test_body_edited_voids(self):
        new = LINE.replace("| 40 |", "| 41 |")
        e = lint.classify_edit(LINE, new)
        self.assertEqual(e["event"], "BODY_EDITED")
        self.assertTrue(e["voids"])
        self.assertEqual(e["to_stage"], 0)
        self.assertEqual(e["notify"], ["FDE", "Product Manager"])
        self.assertEqual(e["blocked_by"], "body changed after stamp %s (now %s)" % (H, lint.points_hash(new)))

    def test_header_edited_does_not_void(self):
        e = lint.classify_edit(LINE, LINE.replace("row 9", "row 10"))
        self.assertEqual(e, {"event": "HEADER_EDITED", "voids": False})

    def test_whitespace_in_a_hashed_section_is_header_class(self):
        self.assertEqual(lint.classify_edit(LINE, TABLE)["event"], "HEADER_EDITED")

    def test_no_change(self):
        self.assertIsNone(lint.classify_edit(LINE, LINE)["event"])


class Gate(unittest.TestCase):
    RS = rulesets.load_all()["LINT"]
    GOOD = [{"role": "FDE", "name": "Bob"}, {"role": "Product Manager", "name": "Cy"}]

    def gate(self, body=LINE, comments=None, signers=None, **kw):
        c = [approve(LINE)] if comments is None else comments
        return lint.evaluate_gate(body, c, self.GOOD if signers is None else signers, author=kw.pop("author", "Alice"), **kw)

    def test_ok(self):
        g = self.gate()
        self.assertEqual((g["ok"], g["blocked_by"], g["voided"]), (True, "", []))

    def test_header_edit_keeps_it_ok(self):
        self.assertTrue(self.gate(body=LINE.replace("row 9", "row 10"))["ok"])

    def test_no_stamp(self):
        g = self.gate(comments=[])
        self.assertFalse(g["ok"])
        self.assertIn("no REVIEW APPROVE stamp", g["blocked_by"])

    def test_every_voided_by_line_of_the_ruleset(self):
        expect = {"BODY_EDITED": "body changed after stamp %s (now %s)", "SCOPE_CHANGE": "scope changed after approval",
                  "POINT_MARKED_PROPOSAL": "a point is marked proposal"}
        # NEWER_STAMP_OTHER_HASH and READY_CHECK_WITHDRAWN were added to LINT.json by Wanda's ruling 24-11 12:42; this lint gate reads the three above, the machine reads all five
        self.assertEqual({v["event"] for v in self.RS["voided_by"]}, set(expect) | {"NEWER_STAMP_OTHER_HASH", "READY_CHECK_WITHDRAWN"})
        new = LINE.replace("| 40 |", "| 41 |")
        g = self.gate(body=new)                                                    # BODY_EDITED, found through the stale stamp
        self.assertFalse(g["ok"])
        self.assertEqual(g["voided"][0]["event"], "BODY_EDITED")
        self.assertEqual((g["voided"][0]["to_stage"], g["voided"][0]["notify"]), (0, ["FDE", "Product Manager"]))
        self.assertIn(expect["BODY_EDITED"] % (H, lint.points_hash(new)), g["blocked_by"])
        for ev, notify in (("SCOPE_CHANGE", ["FDE", "Product Manager"]), ("POINT_MARKED_PROPOSAL", ["FDE"])):
            g = self.gate(events=[ev])
            self.assertFalse(g["ok"], ev)
            self.assertEqual((g["voided"][0]["event"], g["voided"][0]["to_stage"], g["voided"][0]["notify"]), (ev, 0, notify), ev)
            self.assertIn(expect[ev], g["blocked_by"], ev)

    def test_not_voided_by_header_edited(self):
        self.assertEqual([n["event"] for n in self.RS["not_voided_by"]], ["HEADER_EDITED"])
        g = self.gate(events=["HEADER_EDITED"])
        self.assertTrue(g["ok"])
        self.assertEqual(g["voided"], [])

    def test_signers(self):
        self.assertIn("missing Product Manager", self.gate(signers=self.GOOD[:1])["blocked_by"])
        self.assertIn("missing FDE", self.gate(signers=self.GOOD[1:])["blocked_by"])
        self.assertIn("is the body author", self.gate(author="Bob")["blocked_by"])
        self.assertIn("author not given", self.gate(author=None)["blocked_by"])
        g = self.gate(signers=self.GOOD + [{"role": "Head", "name": "Di"}])          # a role the ruleset does not list may not sign here
        self.assertFalse(g["ok"])
        g = self.gate(signers=[{"role": "Alice", "name": "Alice"}] + self.GOOD)       # a name is not a role
        self.assertIn("is not a role", g["blocked_by"])

    def test_roles_come_from_the_ruleset_not_the_code(self):
        rs = dict(self.RS, signed_by_roles=["FDE"])
        g = lint.evaluate_gate(LINE, [approve(LINE)], self.GOOD[:1], author="Alice", ruleset=rs)
        self.assertTrue(g["ok"])
        rs2 = dict(self.RS, voided_by=[v for v in self.RS["voided_by"] if v["event"] != "SCOPE_CHANGE"])
        self.assertTrue(lint.evaluate_gate(LINE, [approve(LINE)], self.GOOD, author="Alice", events=["SCOPE_CHANGE"], ruleset=rs2)["ok"])


# row: the hash the OLD stage-0 lint printed for the live body (read 24-11, typed here)
PARITY = {1573: "v1a187dd2", 1571: "v7b038360", 1566: "v71e0177f", 1418: "v884c1755", 1569: "v5a2b4a49", 1366: "v94f085ff"}


class Parity(unittest.TestCase):
    def test_hash_equals_the_old_lint_on_live_bodies(self):
        missing = [r for r in PARITY if not (FIX / f"lint_body_{r}.md").exists()]
        if missing:
            self.skipTest("PARITY NOT CHECKED: fixture(s) missing in tests/fixtures/: " + ", ".join(f"lint_body_{r}.md" for r in missing))
        for row, want in PARITY.items():
            body = (FIX / f"lint_body_{row}.md").read_text(encoding="utf-8")
            self.assertEqual(lint.points_hash(body), want, f"row {row}")

    def test_old_stamp_status_words_on_row_1366(self):
        f = FIX / "lint_body_1366.md"
        if not f.exists():
            self.skipTest("PARITY NOT CHECKED: tests/fixtures/lint_body_1366.md missing")
        s = lint.stamp_status(f.read_text(encoding="utf-8"), [])
        self.assertEqual((s["status"], s["approval_hash"]), ("STALE", "v3be66919"))   # the old lint says STALE with approval 3be66919


if __name__ == "__main__":
    unittest.main()
