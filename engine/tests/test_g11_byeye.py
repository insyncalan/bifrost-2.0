"""G11 R6 part B (row 1891): the BYEYE line. `BYEYE <PR> <sha8> OK (<Name>, widths 1400 900)` is parsed (read_record.parse_byeye_line), kept by the facts (gh_facts._byeyes), turned into oks (byeye.oks_of) and made into the `by_eye` line by qa_reads (stored in qa[head8], no new KV field)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bifrost import byeye, gh_facts, qa_reads, read_record  # noqa: E402
import test_gh_facts as tg  # noqa: E402

HEAD = "a" * 40
H8 = "a" * 8
T0, T1 = "2020-01-01T00:00:00Z", "2020-01-01T00:10:00Z"
LINE = "BYEYE 12 %s OK (Looker, widths 1400 900)" % H8


def cm(cid=1, body=LINE, login="shared", at=T0):
    return {"id": cid, "user": {"login": login}, "body": body, "created_at": at}


def facts(items=None, **kw):
    f = {"ticket": "7", "pr": 12, "head8": H8, "pr_author": "Builder", "byeyes": [cm()] if items is None else items, "not_checked": []}
    f.update(kw)
    return f


class Parse(unittest.TestCase):
    def test_the_line_gives_pr_sha_and_name(self):
        self.assertEqual(byeye.parse_byeye_line(LINE), {"pr": "12", "sha8": H8, "by": "Looker"})

    def test_only_the_first_line_counts_and_trailing_blanks_are_fine(self):
        self.assertEqual(byeye.parse_byeye_line(LINE + "  \nmore text")["by"], "Looker")
        self.assertIsNone(byeye.parse_byeye_line("note\n" + LINE))

    def test_anything_but_the_exact_form_is_no_line(self):
        for bad in ("BYEYE 12 %s OK (Looker, widths 1400)" % H8, "BYEYE 12 %s OK (Looker, widths 1400 900 375)" % H8,
                    "BYEYE 12 %s OK (Looker)" % H8, "BYEYE 12 %s FAIL (Looker, widths 1400 900)" % H8,
                    "BYEYE 12 %s OK (, widths 1400 900)" % H8, "BYEYE 12 ABCD1234 OK (Looker, widths 1400 900)",
                    "BYEYE 12 abcd123 OK (Looker, widths 1400 900)", " > " + LINE, "byeye 12 %s OK (Looker, widths 1400 900)" % H8,
                    "READ 12 %s APPROVE (Looker)" % H8, None, 7, ""):
            self.assertIsNone(byeye.parse_byeye_line(bad), bad)


class Keep(unittest.TestCase):
    def test_the_facts_keep_only_byeye_comments_of_this_pr(self):
        items = [cm(1), cm(2, "BYEYE 99 %s OK (Looker, widths 1400 900)" % H8), cm(3, "READ 12 %s APPROVE (Looker)" % H8), cm(4, "hello")]
        got = gh_facts._byeyes({"last": items}, 12)
        self.assertEqual([c["id"] for c in got], [1])

    def test_comments_not_read_give_none(self):
        self.assertIsNone(gh_facts._byeyes(None, 12))
        self.assertEqual(gh_facts._byeyes({"last": []}, 12), [])


    def test_a_blank_or_invisible_name_is_no_line_and_no_ok(self):
        for name in (" ", "\xa0", "\u200b", "\u200b \xa0\ufeff", "\t"):
            body = "BYEYE 12 %s OK (%s, widths 1400 900)" % (H8, name)
            self.assertIsNone(byeye.parse_byeye_line(body), repr(name))
            oks, _ = byeye.oks_of("7", facts([cm(1, body)]), owner="Owner-x")
            self.assertEqual(oks, [], repr(name))

    def test_the_name_is_folded_and_never_empty(self):
        self.assertEqual(byeye.parse_byeye_line("BYEYE 12 %s OK (\u200bLooker\xa0, widths 1400 900)" % H8)["by"], "Looker")


class FromFacts(unittest.TestCase):
    """The facts key `byeyes` made by gh_facts.facts_of itself (a revert of the key fails here)."""

    def comments(self):
        h8 = tg.H[:8]
        items = [{"id": 1, "user": {"login": "shared"}, "body": "BYEYE 7 %s OK (Looker, widths 1400 900)" % h8, "created_at": T0},
                 {"id": 2, "user": {"login": "shared"}, "body": "BYEYE 8 %s OK (Looker, widths 1400 900)" % h8, "created_at": T0},
                 {"id": 3, "user": {"login": "shared"}, "body": "READ 7 %s APPROVE (reader1, ok)" % h8, "created_at": T0},
                 {"id": 4, "user": {"login": "shared"}, "body": "BYEYE 7 %s OK (Builder-b, widths 1400)" % h8, "created_at": T0}]
        return {"status": "done", "detail": {"issue": 7, "count": 4, "pages": 1, "complete": True, "store": "comments.clark.7", "last": items}}

    def test_facts_of_keeps_the_byeye_comments_of_this_pr_and_oks_follow(self):
        f = gh_facts.facts_of(tg.PR, tg.CHECKS, self.comments(), tg.AT)
        self.assertEqual([c["id"] for c in f["byeyes"]], [1])
        oks, notes = byeye.oks_of(f["ticket"], f, owner="Owner-x")
        self.assertEqual(([o["reader"] for o in oks], notes), (["Looker"], []))

    def test_no_byeye_comment_is_an_empty_list_and_unread_comments_are_not_checked(self):
        self.assertEqual(gh_facts.facts_of(tg.PR, tg.CHECKS, tg.COMMENTS, tg.AT)["byeyes"], [])
        f = gh_facts.facts_of(tg.PR, tg.LIMITED, tg.LIMITED, tg.AT)
        self.assertEqual(f["byeyes"], gh_facts.NC)
        oks, notes = byeye.oks_of(f["ticket"], f, owner="Owner-x")
        self.assertEqual(oks, [])
        self.assertTrue(notes and "NOT CHECKED" in notes[0])


class Oks(unittest.TestCase):
    def test_a_good_line_is_one_ok_with_whole_second_time(self):
        oks, notes = byeye.oks_of("7", facts(), owner="Owner-x")
        self.assertEqual((oks, notes), ([{"sha8": H8, "reader": "Looker", "id": 1, "ts": 1577836800}], []))

    def test_the_author_the_owner_and_a_bot_are_refused_for_that_comment_only(self):
        items = [cm(1, "BYEYE 12 %s OK (Builder, widths 1400 900)" % H8), cm(2, "BYEYE 12 %s OK (Owner-x, widths 1400 900)" % H8),
                 cm(3, "BYEYE 12 %s OK (Repost, widths 1400 900)" % H8), cm(4)]
        oks, notes = byeye.oks_of("7", facts(items), owner="Owner-x")
        self.assertEqual([o["id"] for o in oks], [4])
        self.assertEqual(sum("REFUSED" in n for n in notes), 3)

    def test_another_head_is_skipped_and_counted(self):
        oks, notes = byeye.oks_of("7", facts([cm(1, "BYEYE 12 bbbbbbbb OK (Looker, widths 1400 900)")]), owner="Owner-x")
        self.assertEqual(oks, [])
        self.assertEqual(notes, ["7: skipped: 1 BYEYE comment(s) on another head"])

    def test_an_unreadable_author_or_owner_is_not_checked_never_counted(self):
        oks, notes = byeye.oks_of("7", facts(pr_author="not checked"), owner="Owner-x")
        self.assertEqual(oks, [])
        self.assertTrue(any("NOT CHECKED" in n for n in notes))
        oks, notes = byeye.oks_of("7", facts(), owner=None)
        self.assertEqual(oks, [])

    def test_comments_not_read_in_full_give_no_ok(self):
        for f in (facts(items="not checked"), facts(not_checked=["reads"]), facts(pr=True), facts(ticket="8"), None):
            oks, notes = byeye.oks_of("7", f, owner="Owner-x")
            self.assertEqual(oks, [])
            self.assertTrue(notes and "NOT CHECKED" in notes[0], notes)

    def test_a_comment_with_no_id_or_time_is_skipped(self):
        for c in (cm(True), dict(cm(), id=None), dict(cm(), created_at="garbage"), dict(cm(), created_at="1970-01-01T00:00:00Z")):
            oks, notes = byeye.oks_of("7", facts([c]), owner="Owner-x")
            self.assertEqual(oks, [])
            self.assertTrue(any("skipped" in n for n in notes))

    def test_the_oks_go_in_time_order(self):
        items = [cm(2, at=T1), cm(1, "BYEYE 12 %s OK (Other, widths 1400 900)" % H8, at=T0)]
        oks, _ = byeye.oks_of("7", facts(items), owner="Owner-x")
        self.assertEqual([o["id"] for o in oks], [1, 2])


class Line(unittest.TestCase):
    def test_the_oks_make_a_by_eye_pass_line_and_the_authors_own_is_not_checked(self):
        oks, _ = byeye.oks_of("7", facts(), owner="Owner-x")
        got = qa_reads.by_eye_line("7", HEAD, oks, "Builder")["line"]
        self.assertEqual((got["check"], got["result"], got["run_id"], got["finished_at"]), ("by_eye", "pass", 1, 1577836800))
        own = qa_reads.by_eye_line("7", HEAD, oks, "Looker")["line"]
        self.assertEqual(own["result"], "not checked")

    def test_no_ok_gives_no_line_so_the_check_stays_owed(self):
        self.assertIsNone(qa_reads.by_eye_line("7", HEAD, [], "Builder")["line"])


class LookAlike(unittest.TestCase):
    def line(self, name): return "BYEYE 12 %s OK (%s, widths 1400 900)" % (H8, name)

    def run_ok(self, name, owner="Owner-x", **kw):
        return byeye.oks_of("7", facts([cm(1, self.line(name))], **kw), owner=owner)

    def test_a_cyrillic_twin_of_the_author_or_the_owner_is_refused(self):
        for name in ("B\u0443ilder", "Bu\u0456lder", "\u0412uilder"):          # Cyrillic у, і, В in 'Builder'
            oks, notes = self.run_ok(name)
            self.assertEqual(oks, [], name)
            self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))
        oks, notes = self.run_ok("Own\u0435r-x")                                  # Cyrillic е in the owner's name
        self.assertEqual(oks, [])
        self.assertTrue(any("REFUSED" in n for n in notes), notes)
        oks, notes = self.run_ok("\u0440\u0430\u0440\u0430")                    # a whole-Cyrillic name is not a login (the READ name rule): refused
        self.assertEqual(oks, [])
        self.assertTrue(any("REFUSED" in n for n in notes), notes)

    def test_a_name_in_two_scripts_is_refused_even_when_nobody_matches(self):
        oks, notes = self.run_ok("Loo\u043aer")                                   # Latin with one Cyrillic к
        self.assertEqual(oks, [])
        self.assertTrue(any("REFUSED" in n for n in notes), notes)

    def test_ap4_a_phrase_a_marker_or_a_bot_suffix_is_no_login_and_no_ok(self):
        for name in ("nobody looked", "not checked", "NOT CHECKED", "no one looked", "dume[bot]", "Dume[bot]", "Alpha Bravo", "unchecked", "notchecked"):
            oks, notes = self.run_ok(name)
            self.assertEqual(oks, [], name)
            self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))

    def test_ap4_the_looker_name_goes_through_clean_name_like_a_read_reader(self):
        for name in ("Alp\u00e9ha", "Alpha_x", "Alpha.x"):                        # accent, underscore, dot: not a GitHub login
            self.assertIsNone(read_record.clean_name(name), name)
            self.assertEqual(self.run_ok(name)[0], [], name)
        for name in ("Alpha", "Alpha-2", "alpha"):
            self.assertEqual(len(self.run_ok(name)[0]), 1, name)

    def test_nobody_is_no_looker(self):
        for name in ("nobody", "Nobody", "no one", "None", "n/a", "NOBODY", "n\u043ebody", "unknown", "someone"):
            oks, notes = self.run_ok(name)
            self.assertEqual(oks, [], name)
            self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))

    def test_no_owner_given_is_not_checked_never_a_pass(self):
        f = facts([cm(1, self.line("Looker"))])
        oks, notes = byeye.oks_of("7", f)                                          # owner left out
        self.assertEqual(oks, [])
        self.assertTrue(any("NOT CHECKED" in n and "owner" in n for n in notes), notes)
        for bad in (None, "", 5):
            oks, notes = byeye.oks_of("7", f, owner=bad)
            self.assertEqual(oks, [], repr(bad))
            self.assertTrue(any("NOT CHECKED" in n for n in notes), (bad, notes))
        self.assertEqual(len(byeye.oks_of("7", f, owner="Owner-x")[0]), 1)       # a readable owner who is not the looker: a pass

    def test_an_accented_or_small_cap_twin_is_refused_as_looker(self):
        for name, kw, owner in (("B\u00f3b", {}, "Bob"), ("B\u00f6b", {}, "Bob"), ("Bo\u0301b", {}, "Bob"), ("\u0299ob", {}, "Bob"),
                                ("Alic\u00e9", dict(pr_author="Alice"), "Owner-x"), ("alice[bot]", dict(pr_author="Alice"), "Owner-x")):
            oks, notes = byeye.oks_of("7", facts([cm(1, self.line(name))], **kw), owner=owner)
            self.assertEqual(oks, [], name)
            self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))

    def test_a_list_author_or_owner_refuses_a_twin_of_every_name_in_it(self):
        for kw, owner in ((dict(pr_author="Alpha and Bravo"), "Owner-x"), (dict(), "Alpha, Bravo")):
            for name in ("Bravo", "Br\u0430vo", "Br\u00e1vo"):          # plain, Cyrillic а, accented
                oks, notes = byeye.oks_of("7", facts([cm(1, self.line(name))], **kw), owner=owner)
                self.assertEqual(oks, [], (kw, owner, name))
                self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))

    def test_a_relay_login_is_never_the_looker(self):
        for name in ("dume", "Dume", "insyncalan"):
            oks, notes = self.run_ok(name)
            self.assertEqual(oks, [], name)
            self.assertTrue(any("REFUSED" in n for n in notes), (name, notes))

    def test_a_digit_swap_passes_as_the_named_limit(self):
        oks, _ = byeye.oks_of("7", facts([cm(1, self.line("b0b"))]), owner="Bob")
        self.assertEqual(len(oks), 1)

    def test_a_plain_looker_is_still_kept(self):
        oks, _ = self.run_ok("Looker-x")
        self.assertEqual([o["reader"] for o in oks], ["Looker-x"])

if __name__ == "__main__":
    unittest.main()
