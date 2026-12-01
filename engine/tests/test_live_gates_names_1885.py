"""row 1885: live gates, an owner or PR author written as ONE text with a comma, a semicolon or ' and ' is split into names; a READ line signed with a relay login is not a reader; the fold and the head cases."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402
from tests.test_live_gates import facts, row, comment, NOW, NC  # noqa: E402


def rd(reader, login, owner="Owner-x", author="Builder", verb="APPROVE"):
    o = lg.open_gates(row(owner=owner), facts(pr_author=author, reads=[comment("READ 12 aaaaaaaa %s (%s, x)" % (verb, reader), login=login)]), NOW)
    return o["gates"]["read"], o["basis"]["read"]


class ListInOneText(unittest.TestCase):
    LISTS = (("Alpha, Beta", ("Alpha", "Beta")), ("Alpha and Beta", ("Alpha", "Beta")), ("Alpha, Beta and Gamma", ("Alpha", "Beta", "Gamma")),
             ("Alpha; Beta", ("Alpha", "Beta")), ("ALPHA AND BETA", ("Alpha", "Beta")), ("Alpha， Beta", ("Alpha", "Beta")),
             ("Alpha (role), Beta (x)", ("Alpha", "Beta")), ("Alpha (a, b), Beta", ("Alpha", "Beta")), ("Alpha,Beta", ("Alpha", "Beta")))

    def test_names_of_a_text_list(self):
        self.assertEqual(lg._names("Alpha, Beta"), {"alpha", "beta"})
        self.assertEqual(lg._names("Alpha and Beta"), {"alpha", "beta"})
        self.assertEqual(lg._names("Alpha, Beta and Gamma"), {"alpha", "beta", "gamma"})
        self.assertEqual(lg._names("Alpha (role), Beta (x)"), {"alpha", "beta", "alpha (role)", "beta (x)"})
        self.assertEqual(lg._names("Alpha (a, b), Beta"), {"alpha", "beta", "alpha (a, b)"})
        self.assertEqual(lg._names(["Alpha, Beta", "Gamma"]), {"alpha", "beta", "gamma"})

    def test_a_word_with_and_inside_is_one_name(self):
        for n in ("Sandra", "Andy", "Brand", "Anderson", "Candy Land"):
            self.assertEqual(lg._names(n), {n.casefold()}, n)

    def test_owner_list_excludes_every_name_in_it(self):
        for text, members in self.LISTS:
            for m in members:
                self.assertEqual(rd(m, "dume", owner=text)[0], NC, (text, m))
                self.assertEqual(rd(m, m, owner=text)[0], NC, (text, m, "own login"))
            self.assertEqual(rd("Delta", "dume", owner=text)[0], "pass", text)

    def test_author_list_excludes_every_name_in_it(self):
        for text, members in self.LISTS:
            for m in members:
                self.assertEqual(rd(m, "dume", author=text)[0], NC, (text, m))
                self.assertEqual(rd(m, m, author=text)[0], NC, (text, m, "own login"))
            self.assertEqual(rd("Delta", "dume", author=text)[0], "pass", text)

    def test_relay_login_or_nc_text_or_empty_piece_inside_a_list_is_ignored(self):
        self.assertEqual(lg._names("dume, Beta"), {"beta"})
        self.assertEqual(lg._names("Beta and insyncalan"), {"beta"})
        self.assertEqual(lg._names("not checked, Beta"), {"beta"})
        self.assertEqual(lg._names("Beta,, ;"), {"beta"})
        self.assertEqual(lg._names("Beta and "), {"beta"})
        self.assertEqual(lg._names("Dume (bot), Beta (x)"), {"beta", "beta (x)"})
        self.assertEqual(lg._names(["dume", "Beta"]), {"beta"})
        self.assertEqual(rd("Delta", "dume", owner="dume, Beta")[0], "pass")
        self.assertEqual(rd("Beta", "dume", owner="dume, Beta")[0], NC)

    def test_a_list_of_only_missing_pieces_is_missing(self):
        for t in ("dume, insyncalan", "dume and not checked", ", ;", " and ", "Dume (bot), insyncalan (x)"):
            self.assertIsNone(lg._names(t), t)
            for owner, author in ((t, "Builder"), ("Owner-x", t)):
                v, why = rd("Delta", "dume", owner=owner, author=author)
                self.assertEqual(v, NC, (t, owner, author))
                self.assertIn("a missing owner or PR author", why)


class RelaySignedRead(unittest.TestCase):
    def test_a_read_signed_with_a_relay_login_is_not_a_reader(self):
        zw = "​"
        spellings = ["dume", "Dume", "DUME", "insyncalan", "InsyncAlan", "ｄｕｍｅ", "ＤＵＭＥ", "du" + zw + "me", "d‍ume", "insyn­calan", "﻿insyncalan"]
        for s in spellings:
            for login in ("dume", "insyncalan", s):
                v, why = rd(s, login)
                self.assertEqual(v, NC, (s, login))
                self.assertIn("not counted", why)
            self.assertEqual(rd(s, "dume", verb="CHANGES")[0], "fail", s)      # row 1892: a relay-signed CHANGES blocks (was not checked)

    def test_a_read_line_with_a_relay_login_and_no_comma_is_not_a_reader(self):
        for body in ("READ 12 aaaaaaaa APPROVE (Dume ok)", "READ 12 aaaaaaaa APPROVE (dume)", "READ 12 aaaaaaaa APPROVE (insyncalan)"):
            o = lg.open_gates(row(), facts(reads=[comment(body, login="dume")]), NOW)
            self.assertEqual(o["gates"]["read"], NC, body)

    def test_a_relay_account_posting_a_read_of_a_real_name_still_counts(self):
        self.assertEqual(rd("Reader-a", "dume")[0], "pass")
        self.assertEqual(rd("Reader-a", "insyncalan")[0], "pass")
        self.assertEqual(rd("Reader-a", "Reader-a")[0], "pass")
        self.assertEqual(rd("Reader-a", "dume", verb="CHANGES")[0], "fail")

    def test_a_real_read_beside_a_relay_signed_one_decides(self):
        f = facts(reads=[comment("READ 12 aaaaaaaa CHANGES (dume, x)", login="dume", at="2033-05-18T04:00:00Z", cid=2), comment("READ 12 aaaaaaaa APPROVE (Reader-a, x)", login="dume", at="2033-05-18T03:00:00Z", cid=1)])
        self.assertEqual(lg.open_gates(row(), f, NOW)["gates"]["read"], "fail")      # row 1892: a newer relay-signed CHANGES blocks an older real APPROVE (was pass)


class FoldAndHead(unittest.TestCase):
    def test_sharp_s_folds_equal_under_casefold(self):
        self.assertEqual(lg._fold("Straße"), lg._fold("STRASSE"))
        self.assertEqual(lg._names("Straße"), lg._names("STRASSE"))
        self.assertEqual(rd("Strasse", "dume", owner="Straße")[0], NC)
        self.assertEqual(rd("Straße".replace("ß", "ss").upper(), "dume", owner="Straße")[0], NC)

    def test_a_value_that_is_only_a_parenthesised_login_is_missing(self):
        for t in ("(dume)", " (dume) ", "(insyncalan)", "(not checked)", "（dume）", "(x)", "("):
            self.assertIsNone(lg._names(t), t)
        for t in ("(dume)", "(insyncalan)"):
            v, why = rd("Delta", "dume", owner=t)
            self.assertEqual(v, NC, t)
            self.assertIn("a missing owner or PR author", why)
            self.assertEqual(rd("Delta", "dume", author=t)[0], NC, t)

    def test_a_name_before_a_parenthesised_login_is_that_name(self):
        self.assertEqual(lg._names("x (dume)"), {"x", "x (dume)"})
        self.assertEqual(rd("X", "dume", owner="x (dume)")[0], NC)
        self.assertEqual(rd("Delta", "dume", owner="x (dume)")[0], "pass")


if __name__ == "__main__":
    unittest.main()
