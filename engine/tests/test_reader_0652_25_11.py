"""25-11 06:52, the reader of the model's fixes: A1 A2 only the whole head's own green takes back what was told of it by its first letters; A3 A4 A5 'titles and row disagree' also without parts, on a y lowered under an open part and on a row stored
before it was kept, and never more parts merged than there are; A6 A7 every form of a name; A8 every PR of the row is looked at, not only the last; C1 a long text costs no time; C4 a red required check under the read ends the read; B1 B3 B4 old
logs fold: what is new is asked at the door, MERGED included."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

H3 = "c" * 40
SAYS = "part count changed: titles and row disagree"


def merge(t, head=H1):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


def parts(t, x, y):
    return t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T-n" if y > 1 else None})


def ci(t, kind, name, head, **kw):
    return t.refused("CI", {"kind": kind, "name": name, "head": head, **kw})


def up(t, head, reader="r9"):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        ci(t, "CHECK_GREEN", n, head)
    r = t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return r


def pure(t, head):
    t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9, "pure_merge_of_main": True})


class Early(unittest.TestCase):
    def test_a1_a_green_in_another_form_takes_no_whole_red_back(self):
        for other in (H2.upper(), "bB" * 20, H2 + "0", H2[:39], H2[:8], H2[:12]):
            t = XT(6)
            ci(t, "CHECK_RED", REQ[0], H2, cause="x")
            ci(t, "CHECK_GREEN", REQ[0], other)
            pure(t, H2)
            self.assertIsNotNone(merge(t, H2), other)

    def test_a1_there_and_back(self):
        t = XT(6)
        ci(t, "CHECK_RED", REQ[0], H1, cause="x")
        ci(t, "CHECK_GREEN", REQ[0], H1.upper())
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        up(t, H2)
        pure(t, H1)
        self.assertIsNotNone(merge(t, H1))

    def test_a1_a_skip_in_capitals_takes_no_cause(self):
        t = XT(3)
        ci(t, "CHECK_RED", REQ[0], H2, cause="x")
        ci(t, "CHECK_SKIPPED", REQ[0], H2.upper())
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual(t.s["early_checks"][REQ[0]][H2]["result"] in ("red", "skipped"), True)

    def test_a2_a_green_by_the_first_letters_takes_no_short_red_back(self):
        for red, green in ((H2[:8], H2[:8]), (H2[:8], H2[:12]), (H2[:12], H2[:8]), (H2[:8], H2.upper())):
            t = XT(6)
            ci(t, "CHECK_RED", REQ[0], red, cause="x")
            ci(t, "CHECK_GREEN", REQ[0], green)
            pure(t, H2)
            self.assertIsNotNone(merge(t, H2), (red, green))

    def test_a2_the_whole_head_s_green_does(self):
        t = XT(6)
        ci(t, "CHECK_RED", REQ[0], H2[:8], cause="x")
        ci(t, "CHECK_GREEN", REQ[0], H2)
        pure(t, H2)
        self.assertIsNone(merge(t, H2))


class Agree(unittest.TestCase):
    def part2(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        up(t, H2)
        return t

    def test_a3_never_two_parts_merged_of_one(self):
        t = self.part2()
        t.do("CI", {"kind": "PART_COUNT_CHANGED"})
        parts(t, 1, 1)
        self.assertIsNotNone(merge(t, H2))
        self.assertIn("disagree", t.s["blocked_by"])
        parts(t, 1, 1)
        self.assertIsNotNone(merge(t, H2))
        for _ in (1, 2):
            self.assertIsNone(parts(t, 2, 2))
        self.assertIsNone(merge(t, H2))
        self.assertEqual((len(t.s["parts"]["merged"]), t.s["parts"]["y"]), (2, 2))

    def test_a3_a_stored_row_with_more_parts_merged_than_it_has(self):
        t = self.part2()
        t._st["context"]["parts"]["y"] = 1
        t._st["context"]["parts"]["merged"] *= 1
        self.assertIsNotNone(merge(t, H2))
        u = XT(6, parts=(1, 1))
        u._st["context"]["parts"]["merged"] = [{"pr": 9, "head": H3, "merge_sha": "x"}]
        self.assertIn("merged already", merge(u) or "")

    def test_a4_a_row_without_parts(self):
        for at in (6, 5, 4):
            t = XT(at)
            t.do("CI", {"kind": "PART_COUNT_CHANGED"})
            up(t, H1)
            self.assertIn(SAYS, merge(t) or "", at)
            self.assertEqual((t.stage, t.s["blocked_by"]), (5, SAYS), at)
            self.assertIsNone(parts(t, 1, 1))
            self.assertIsNone(merge(t), at)

    def test_a5_a_row_stored_before_it_was_kept(self):
        for where in ("flags", "parts"):
            t = XT(6, parts=(1, 2))
            parts(t, 1, 3)
            t._st["context"]["flags"].pop("disagree", None)
            if where == "parts":                                                                     # as 9027618 kept it
                t._st["context"]["parts"]["disagree"] = "set"
                t._st["context"]["last_void"] = None
            self.assertIn(SAYS, merge(t) or "", where)
            self.assertIsNone(parts(t, 1, 3))
            self.assertIsNone(merge(t), where)


FORMS = ("reader-1.", "done by reader-1.", "reader-1-", "@reader-1", "x + reader-1", "x\nreader-1", "reader-1 <a@b.c>")
TWO = ("x + Anna B", "x with Anna B", "x Anna B", "Anna  B", "Anna B.", "x\nAnna B", "x, anna b, y")


class Names(unittest.TestCase):
    def blocked(self, form, reader, head):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9, "fixed_by": form})
        r = up(t, head, reader)
        return r is not None and merge(t, head) is not None

    def test_a6_the_fixer_in_every_form_does_not_read_it(self):
        for head in (H1, H2):
            for form, readers in [(f, ("reader-1", "reader-1 <a@b.c>", "reader-1 (Anna)", "reader-1.", "@Reader-1")) for f in FORMS] + [(f, ("Anna B", "anna b", "@anna b", "Anna  B.")) for f in TWO]:
                for r in readers:
                    self.assertTrue(self.blocked(form, r, head), (form, r, head))
        self.assertTrue(self.blocked("reader-1", "reader-1 of team 7", H2))
        for form, r in (("reader-1", "reader-11"), ("anna-b", "anna"), ("anna.b", "anna"), ("x, y", "z"), ("...", "r9")):
            self.assertFalse(self.blocked(form, r, H2), (form, r))

    def test_a6_a_read_already_given_carries_no_merge(self):
        for form in FORMS:
            for ev in ({"head": H1}, {"head": H2, "pure_merge_of_main": True}):
                t = XT(6)                                                                              # read by reader-1
                t.do("CI", {"kind": "NEW_COMMIT", "size": 9, "fixed_by": form, **ev})
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertIsNotNone(merge(t, ev["head"]), (form, ev))
                self.assertIsNotNone(t.s["blocked_by"])
                up(t, ev["head"])
                self.assertIsNone(merge(t, ev["head"]), (form, ev))

    def test_a7_a_builder_in_another_form(self):
        for form in ("@reader-1", "reader-1, x", "Reader-1 <a@b.c>"):
            t = XT(6)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": form, "points_hash": "v1"})
            self.assertIsNotNone(merge(t), form)
            up(t, H1)
            self.assertIsNone(merge(t), form)

    def test_a7_a_read_stored_by_older_code(self):
        for who in ("@fde-9", "@pm-1"):
            t = XT(6)
            t._st["context"]["pr"].pop("builders")
            t._st["context"]["read"]["actor"] = who
            self.assertIn("different reader", merge(t) or "", who)
        t = XT(6)
        t._st["context"]["pr"]["size"] = None
        t._st["context"]["read"]["actor"] = "@fde-9"
        t.do("CI", {"kind": "HEADER_EDITED"})
        self.assertTrue("size is not checked" in t.s["blocked_by"] and "different reader" in t.s["blocked_by"], t.s["blocked_by"])

    def test_a7_the_author_in_another_form_stamps_nothing(self):
        for form in ("@pm-1", "PM-1.", "pm-1 <a@b.c>"):
            self.assertIsNotNone(XT().refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": form, "lint_ok": True}), form)

    def test_c1_a_long_text_costs_no_time(self):
        for gap in (" ", ".", ",", "-", " and "):
            t = XT(4)
            t0 = time.time()
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "a" + gap * 60000 + "b"})
            up(t, H2)
            self.assertLess(time.time() - t0, 3, gap)


class Prs(unittest.TestCase):
    def test_a8_every_pr_of_the_row(self):
        for again in (2100, 2400):                                                                    # the number again, or the head again
            for who, ok in (("r2", False), ("fde-9", False), ("r8", True)):
                t = XT(4)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
                t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})
                t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
                t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                t.do("CI", {"kind": "PR_OPENED", "pr": again, "head": H2, "size": 9})
                self.assertEqual(up(t, H2, who) is None, ok, (again, who))

    def test_a8_the_number_again_with_a_new_head(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H3, "size": 9})
        self.assertIsNotNone(up(t, H3, "r2"))

    def test_a8_a_head_the_pr_had_before_its_last(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 9})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2[:8], "size": 9})
        self.assertIsNotNone(up(t, H2[:8], "r2"))

    def test_another_change_is_another_change(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
        self.assertIsNotNone(up(t, H3, "r2"))                                                         # (who fixed another PR of the row is barred too since 07:17, PROVISIONAL: test_builder_rule)
        self.assertIsNone(up(t, H3, "r9"))


    # the reader of 07:20 on a78f2d4
    def test_b1_a_push_to_a_head_of_another_pr(self):
        for who, ok in (("r2", False), ("fde-9", False), ("r8", True)):
            t = XT(4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})
            t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
            self.assertEqual(up(t, H2, who) is None, ok, who)
        t = XT(6)                                                                                    # nor does a read of theirs carry a merge
        t._st["context"]["pr"]["past"] = [{"number": 9, "heads": [H1], "who": ["@reader-1"]}]
        self.assertIn("different reader", merge(t) or "")

    def test_a_head_the_number_had_the_time_before_last(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        for pr, head in ((2100, H3), (2300, H2)):
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})
        self.assertIsNotNone(up(t, H2, "r2"))

    def test_b4_a_name_without_a_letter_is_the_same_name(self):
        for name in ("...", "\U0001f600", "@", "-"):
            t = XT(4)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": name, "points_hash": "v1"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})
            self.assertIsNotNone(up(t, H1, name), name)
            self.assertIsNone(up(t, H1, "r9"), name)

    def test_f_what_is_kept_of_the_prs_grows_with_the_prs(self):
        import json
        t = XT(4)
        for n in range(60):
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": f"fixer-{n}"})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 9})
        self.assertEqual((len(t.s["pr"]["past"]), len(json.dumps(t.s["pr"])) < 3000), (1, True))
        for who in ("fixer-0", "fixer-59", "fde-9"):
            self.assertIsNotNone(up(t, H1, who), who)
        self.assertIsNone(up(t, H1, "r9"))


class Words(unittest.TestCase):
    def test_e1_between_the_parts_the_row_says_that_they_disagree(self):
        for how in ("void", "closed"):
            t = XT(7, parts=(1, 2))
            if how == "closed":
                t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
            t.do("CI", {"kind": "PART_COUNT_CHANGED"})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"} if how == "closed" else {"kind": "TEST_RENAMED_OR_REMOVED", "test": "a"})
            t.do("CI", {"kind": "HEADER_EDITED"})
            self.assertTrue(t.s["blocked_by"].startswith("PARTIAL 1 of 2") and t.s["blocked_by"].endswith(SAYS), t.s["blocked_by"])


class Reds(unittest.TestCase):
    def test_c4_a_red_while_the_size_holds_the_row_at_3(self):
        for by in ("event", "check"):
            t = XT(5)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900})
            self.assertEqual(t.stage, 3)
            t.do("CI", {"kind": "REQUIRED_CHECK_RED"} if by == "event" else {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"})
            for n in (*REQ, "Scan"):
                ci(t, "CHECK_GREEN", n, H1)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9})
            t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNotNone(merge(t), by)


class OldLogs(unittest.TestCase):
    def fold(self, t, by, ev):
        t.ts += 60
        t._st = t.E.decide(t._st, by, ev, t.ts, fold=True)
        return t._st["context"]

    def test_b1_the_open_part_with_three_reds_then_merged(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        for _ in range(3):
            ci(t, "CHECK_RED", REQ[0], H2, cause="x")
        up(t, H2)
        self.assertIsNotNone(merge(t, H2))
        c = self.fold(t, "Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})                  # today's rules: merged, and the escalation is still open
        # moved with N6 PROVISIONAL, ALAN (Wanda 26-11 07:37): was ("merged", 2, True) for (pr state, parts merged, blocked_by starts with "escalated"); the row shows 6, the escalation stays open in loops["3"]
        self.assertEqual((c["pr"]["state"], len(c["parts"]["merged"]), c["stage"], c["blocked_by"], bool(c["loops"]["3"]["escalated"])), ("merged", 2, 6, "waiting for the done-check on the merged head", True))

    def test_b1_another_escalation_still_stops_a_fold(self):                                           # (MERGED under an escalation: ALAN, the replay split)  [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R2 (line 10 / the replay split): 'keep (b) for now; what cannot be applied stops that ticket only' (alan-box-lang-25-11.md:11 item 10 'ANSWERED R2'); Lang stale-labels-6a3ee89]
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        up(t, H2)
        for _ in range(2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H2, "actor": "r9", "points": ["AP1"]})
        up(t, H2)
        self.assertIsNotNone(t.s["loops"]["4"]["escalated"])
        with self.assertRaises(Exception):
            self.fold(t, "Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})

    def test_b3_a_carried_read_of_the_fixer(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "@reader-1", "pure_merge_of_main": True})
        self.assertEqual(self.fold(t, "Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})["stage"], 6)

    def test_b4_the_fixer_reads_the_pr_opened_again(self):
        for number in (2100, 2300):
            t = XT(4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("CI", {"kind": "PR_OPENED", "pr": number, "head": H2, "size": 9})
            self.assertIsNotNone(up(t, H2, "r2"))
            self.assertEqual(self.fold(t, "FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r2", "points": list(POINTS)})["read"]["actor"], "r2")


if __name__ == "__main__":
    unittest.main()
