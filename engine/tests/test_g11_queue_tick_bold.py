"""Row 1931 hostile-review pins for the bold CHANGES rule of tools/queue_tick.py: only the marks at the start of the first line and around the verb are taken out; never the reader name or the reason; *** is not bold. Fakes only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from tests import test_g11_queue_tick as base  # noqa: E402

HEAD, NEW, AT = base.HEAD, base.NEW, base.AT


def labels(body, older=False, record=True, extra=None):
    c = dict(base.cm("x", at=AT - 10 if older else AT + 10), body=body, id=5)
    r = base.row(owner="owner-o")
    if not record:
        del r["read_record"]
    fake = base.Fake(comments={7: [c] + (extra or [])})
    qt.run({"1": r}, fake, check_name="engine", live=True)
    return len(fake.labels())


class Bold(unittest.TestCase):
    def test_marks_only_at_the_start_or_around_the_verb_are_taken_out_never_the_name_or_reason(self):
        for body, name in (("**READ 7 aaaaaaaa CHANGES** (reader__b, x)", "reader__b"), ("**READ 7 aaaaaaaa CHANGES** (reader-**b, x)", "reader-**b"),
                           ("__READ 7 aaaaaaaa CHANGES__ (**r__, x)", "**r__"), ("READ 7 aaaaaaaa **CHANGES** (a__b, y)", "a__b")):
            self.assertEqual(qt._tolerant_changes(body), ("7", "aaaaaaaa", name), body)

    def test_an_older_bold_changes_is_cleared_only_by_its_own_reader_name(self):
        self.assertEqual(labels("**READ 7 %s CHANGES** (reader-b, x)" % HEAD[:8], older=True), 1)      # the record reader's own: cleared
        self.assertEqual(labels("**READ 7 %s CHANGES** (Reader-A, x)" % HEAD[:8], older=True), 0)      # another reader: blocks
        self.assertEqual(labels("**READ 7 %s CHANGES** (reader-**b, x)" % HEAD[:8], older=True), 0)      # a mark inside the name is not stripped into the record reader's name
        self.assertEqual(labels("**READ 7 %s CHANGES** (reader__b, x)" % HEAD[:8], older=True), 0)

    def test_a_multi_line_body_blocks_and_a_bold_second_line_does_not(self):
        self.assertEqual(labels("**READ 7 %s CHANGES**\nreason" % HEAD[:8]), 0)
        self.assertEqual(labels("READ 7 %s APPROVE (reader-b, x)\n**READ 7 %s CHANGES** (reader-b, x)" % (HEAD[:8], HEAD[:8])), 1)

    def test_a_body_that_is_not_text_gives_no_exception_and_no_block(self):
        for b in (None, 5, [], {"a": 1}, b"**READ 7 x CHANGES**"):
            self.assertIsNone(qt._tolerant_changes(b), repr(b))

    def test_three_marks_single_marks_and_html_are_not_bold(self):
        for body in ("***READ 7 {h} CHANGES*** (x)", "READ 7 {h} ***CHANGES*** (x)", "___READ 7 {h} CHANGES___ (x)", "*READ 7 {h} CHANGES* (x)", "_READ 7 {h} CHANGES_ (x)", "<b>READ 7 {h} CHANGES</b> (x)", "READ 7 {h} <b>CHANGES</b> (x)"):
            b = body.format(h=HEAD[:8])
            self.assertIsNone(qt._tolerant_changes(b), b)
            self.assertEqual(labels(b), 1, b)

    def test_a_bold_changes_with_no_head_blocks_and_names_no_head(self):
        for body in ("**READ 7 CHANGES** (x)", "READ 7 **CHANGES** (x)", "__READ 7 CHANGES__ (x)"):
            self.assertEqual(qt._tolerant_changes(body), ("7", None, "x"), body)
            self.assertEqual(labels(body), 0, body)
        self.assertEqual(labels("**READ 8 CHANGES** (x)"), 1)      # another PR

    def test_bold_never_approves(self):
        for body in ("**READ 7 %s APPROVE** (reader-b, x)" % HEAD[:8], "__READ 7 %s APPROVE__ (reader-b, x)" % HEAD[:8], "READ 7 %s **APPROVE** (reader-b, x)" % HEAD[:8]):
            self.assertIsNone(qt._tolerant_changes(body), body)
            self.assertEqual(labels(body, record=False), 0, body)

    def test_the_remaining_bold_marker_forms(self):
        h = HEAD[:8]
        e = ("7", h, "r")
        for body, want in (("READ 7 {h} __CHANGES__ (r, x)", e),
                           ("**READ 7 {h} CHANGES**: (r, x)", ("7", h, None)),
                           ("***READ 7 {h} CHANGES** (r, x)", None),
                           ("___READ 7 {h} CHANGES__ (r, x)", None),
                           ("**READ 7 {h} ***CHANGES (r, x)", None),
                           ("see **READ 7 {h} CHANGES** (r, x)", None),
                           ("**READ 7 **{h}** CHANGES** (r, x)", e),
                           ("**READ 7\t{h} CHANGES** (r, x)", e),
                           ("*_READ 7 {h} CHANGES__ (r, x)", None),
                           ("  **READ 7 {h} CHANGES** (r, x)", e),
                           ("**READ 7 {h} CHANGES** (r, x)\r\nmore", e),
                           ("*READ 7 {h} **CHANGES** (r, x)", None),
                           ("**READ 7 {h} CHANGES**x (r, x)", None),
                           ("＊＊READ 7 {h} CHANGES＊＊ (r, x)", None)):      # full-width stars: outside the ASCII scope
            b = body.format(h=h)
            self.assertEqual(qt._tolerant_changes(b), want, repr(b))

    def test_a_bold_changes_line_after_a_blank_line_still_blocks(self):
        for body in ("\n**READ 5 abcdef12 CHANGES**", "\n\n**READ 5 abcdef12 CHANGES**"):
            self.assertEqual(qt._tolerant_changes(body), ("5", "abcdef12", None), repr(body))

    def test_a_pr_number_in_other_digits_is_not_stripped(self):
        h = HEAD[:8]
        for body in ("**READ \u0667 %s CHANGES** (r, x)" % h, "__READ \uff17 %s CHANGES__ (r, x)" % h):
            self.assertIsNone(qt._tolerant_changes(body), body)


if __name__ == "__main__":
    unittest.main()
