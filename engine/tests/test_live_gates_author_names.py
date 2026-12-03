"""a login (dume, insyncalan) or the NC text is never an owner/author name (owner side, relay logins, table); builds on the pr_author NC rule of test_live_gates_author_nc."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402
from tests.test_live_gates import facts, row, comment, NOW, NC  # noqa: E402


class AuthorNames(unittest.TestCase):
    """a login (dume, insyncalan) or the NC text is never an owner/author name: such an owner or author is MISSING and the COMMENT path of the read gate is not checked."""
    def rd(self, reader, login, owner="Owner-x", author="Builder"):
        o = lg.open_gates(row(owner=owner), facts(pr_author=author, reads=[comment("READ 12 aaaaaaaa APPROVE (%s, x)" % reader, login=login)]), NOW)
        return o["gates"]["read"], o["basis"]["read"]

    def test_author_not_checked_text_does_not_switch_the_exclusion_off(self):
        for a in ("not checked", "Not Checked ", " NOT CHECKED"):
            v, why = self.rd("Alpha", "dume", owner="Beta", author=a)
            self.assertEqual(v, NC, a)
            self.assertIn("not counted", why)

    def test_owner_not_checked_text_is_missing_not_a_name(self):
        for o in ("not checked", "Not Checked ", ["not checked"]):
            v, why = self.rd("reader-a", "dume", owner=o, author="builder-b")
            self.assertEqual(v, NC, o)
            self.assertIn("a missing owner or PR author", why)

    def test_login_or_nc_text_in_any_spelling_is_missing(self):
        zw = "\u200b"
        spellings = ["dume (bot)", "Dume (QA lead)", "\uff44\uff55\uff4d\uff45", "du" + zw + "me", "d\u200dume", "insyn\u00adcalan", "NOT" + zw + " CHECKED", "\uff4e\uff4f\uff54 \uff43\uff48\uff45\uff43\uff4b\uff45\uff44", "insyncalan (bot)", "not checked (x)", "dume \uff08bot\uff09", "\uff24\uff35\uff2d\uff25 \uff08bot\uff09", "not checked \uff08x\uff09"]
        for t in spellings:
            for owner, author in ((t, "builder-b"), ("owner-x", t)):
                v, why = self.rd("reader-a", "dume", owner=owner, author=author)
                self.assertEqual(v, NC, (t, owner, author))
                self.assertIn("a missing owner or PR author", why)

    def test_a_name_with_an_accent_is_still_a_name(self):
        self.assertEqual(self.rd("reader-a", "dume", owner="owner-x", author="Dum\u00e9")[0], "pass")
        self.assertEqual(self.rd("reader-a", "dume", owner="Dum\u00e9 (x)", author="builder-b")[0], "pass")

    def test_a_name_with_a_fullwidth_paren_role_keeps_the_part_before_it(self):
        self.assertEqual(lg._names("Alpha \uff08x\uff09"), {"alpha \uff08x\uff09".replace("\uff08", "(").replace("\uff09", ")"), "alpha"})
        self.assertEqual(lg._names("Dum\u200b\u00e9"), {"dum\u00e9"})
        self.assertEqual(self.rd("reader-a", "dume", owner="Alpha \uff08x\uff09", author="builder-b")[0], "pass")
        self.assertEqual(self.rd("Alpha", "dume", owner="owner-x", author="Alpha \uff08x\uff09")[0], NC)      # the part before the paren is the author: his own read does not count

    def test_author_login_insyncalan_is_missing_not_a_silent_skip(self):
        v, why = self.rd("Gamma", "insyncalan", owner="Beta", author="insyncalan")
        self.assertEqual(v, NC)
        self.assertTrue(why.startswith("not checked: 1 READ line(s) or record not counted"), why)
        self.assertIn("a missing owner or PR author", why)
        self.assertEqual(self.rd("Alpha", "dume", owner="Beta", author="insyncalan")[0], NC)      # the builder reading his own PR must not pass because the author is a login

    def test_owner_login_insyncalan_is_missing(self):
        v, why = self.rd("Gamma", "insyncalan", owner="insyncalan", author="Alpha")
        self.assertEqual(v, NC)
        self.assertIn("a missing owner or PR author", why)
        self.assertEqual(self.rd("Gamma", "dume", owner="dume", author="Alpha")[0], NC)
        self.assertEqual(self.rd("Gamma", "dume", owner="insyncalan", author="Builder")[0], NC)      # a login as owner is no owner: no comment passes

    def test_a_usable_name_still_excludes_and_a_relay_login_beside_a_name_is_ignored(self):
        self.assertEqual(self.rd("Alpha", "dume", owner="Beta", author="Alpha")[0], NC)
        self.assertEqual(self.rd("Gamma", "insyncalan", owner="Beta", author="Alpha")[0], "pass")
        self.assertEqual(self.rd("Gamma", "insyncalan", owner=["insyncalan", "Beta"], author="Alpha")[0], "pass")
        self.assertEqual(self.rd("Beta", "dume", owner=["insyncalan", "Beta"], author="Alpha")[0], NC)

    def test_a_read_record_still_decides_without_owner_or_author(self):
        rr = dict(sha8="aaaaaaaa", head="a" * 40, verdict="APPROVE", by="Reader", commenter="dume", at=100)
        for owner, author in ((None, None), ("insyncalan", "not checked"), ("", "dume")):
            o = lg.open_gates(row(owner=owner, read_record=rr), facts(pr_author=author, reads=[]), NOW)
            self.assertEqual(o["gates"]["read"], "pass", (owner, author))

    def test_table(self):
        """owner/author x reader x commenter login x record: a non-name owner or author never passes on the comment path; both names = the plain exclusion rule."""
        vals = [None, "", "Alpha", "alpha (x)", "insyncalan", "dume", "not checked", "Not Checked ", ["Alpha"], 5, True]
        name_of = lambda v: "alpha" if v in ("Alpha", "alpha (x)") or v == ["Alpha"] else None      # the usable names above (a non-text author is missing)
        rr = dict(sha8="aaaaaaaa", head="a" * 40, verdict="APPROVE", by="Rec", commenter="dume", at=100)
        n = 0
        for owner in vals:
            for author in vals:
                for reader in ("Alpha", "Gamma", "Delta"):
                    for login in ("dume", "insyncalan", "alpha", "other"):
                        for rec in (None, rr):
                            r = row(owner=owner, **(dict(read_record=rec) if rec else {}))
                            f = facts(pr_author=author, reads=[comment("READ 12 aaaaaaaa APPROVE (%s, x)" % reader, login=login)])
                            got = lg.open_gates(r, f, NOW)["gates"]["read"]
                            n += 1
                            on, au = name_of(owner), (name_of(author) if isinstance(author, str) else None)
                            if rec:
                                self.assertEqual(got, "pass", (owner, author, reader, login))      # the record decides, whatever the comment path says
                            elif not (on and au):
                                self.assertEqual(got, NC, (owner, author, reader, login))
                            else:
                                ok = (login.casefold() == reader.casefold() or login in ("dume", "insyncalan")) and reader.casefold() != "alpha" and login != "alpha"
                                self.assertEqual(got, "pass" if ok else NC, (owner, author, reader, login))
        self.assertEqual(n, 11 * 11 * 3 * 4 * 2)


if __name__ == "__main__":
    unittest.main()
