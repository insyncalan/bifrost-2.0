"""Row 1892 (follow-up): a row owner or a PR author written as a list ('Alpha & Beta', 'Alpha, Beta', 'Alpha and Beta', 'Alpha/Beta', U+3001) excludes EVERY listed name in the writer (read_record_patch), the stored-record path of the read gate and both tower patch texts (APPROVE only; the operator tool is unchanged) (rr_counts), with the same splitter as the read gate (read_record.owner_names; live_gates._names is that function)."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "live_kv"))
from bifrost import live_gates as lg, read_record as r  # noqa: E402
import check_read_record as crr  # noqa: E402
import test_read_record as trr  # noqa: E402

H8 = "a" * 8
HEAD = "a" * 40
LISTS = ("Alpha & Beta", "Alpha, Beta", "Alpha and Beta", "Alpha/Beta", "Alpha、Beta", "Alpha,and Beta", "Alpha; Beta", "Alpha ＆ Beta", "Alpha\r\n, Beta", "Al​pha, Beta", "Alpha (lead), Beta (x)", "Alpha (x, Beta", "ALPHA and BETA")
SPELLINGS = LISTS + ("Alpha", "Sandra", "Sandra and Andy", "Alpha (role)", "dume, Alpha", "Alpha, not checked", "(dume)", "A and B and C", "", "  ", "Anderson", "Andy and", "and Andy", "A,,B", "Cap (x, Stark", "Alpha (a, b), Beta", "Alpha (a, Beta (c), Gamma")


class Writer(unittest.TestCase):
    def test_a_read_by_a_listed_owner_is_refused(self):
        for text in LISTS:
            for by in ("Alpha", "Beta"):
                new, notes = r.read_record_patch(trr.row(owner=text), trr.rd(by=by, commenter=by))
                self.assertIsNone(new, (text, by))
                self.assertEqual(notes, [r.REF + "reader %s is the row's owner" % by], (text, by))

    def test_a_read_by_a_listed_pr_author_is_refused(self):
        for text in LISTS:
            for by in ("Alpha", "Beta"):
                new, notes = r.read_record_patch(trr.row(), trr.rd(by=by, commenter=by, pr_author=text))
                self.assertIsNone(new, (text, by))
                self.assertEqual(notes, [r.REF + "reader %s is the PR's author" % by], (text, by))

    def test_a_changes_by_a_listed_name_is_unchanged_from_main(self):
        for text in LISTS:      # main: the whole-text compare only, so a CHANGES by one listed name of a list is stored (not newly refused)
            new, notes = r.read_record_patch(trr.row(owner=text), trr.rd(by="Alpha", commenter="Alpha", verdict="CHANGES", pr_author=text))
            self.assertEqual((notes, new["verdict"]), ([], "CHANGES"), text)
        self.assertIsNone(r.read_record_patch(trr.row(owner="Alpha"), trr.rd(by="Alpha", commenter="Alpha", verdict="CHANGES"))[0])      # a sole owner: refused as on main
        self.assertIsNone(r.read_record_patch(trr.row(), trr.rd(by="Alpha", commenter="Alpha", verdict="CHANGES", pr_author="Alpha"))[0])

    def test_a_reader_not_in_the_list_still_stores(self):
        for text in LISTS:
            new, notes = r.read_record_patch(trr.row(owner=text), trr.rd(by="Gamma", commenter="Gamma", pr_author=text))
            self.assertEqual((notes, new["by"]), ([], "Gamma"), text)

    def test_single_owner_and_no_inside_word_split(self):
        self.assertIsNone(r.read_record_patch(trr.row(owner="Alpha"), trr.rd(by="alpha", commenter="alpha"))[0])
        self.assertIsNone(r.read_record_patch(trr.row(owner="Alpha (role)"), trr.rd(by="Alpha", commenter="Alpha"))[0])
        self.assertIsNotNone(r.read_record_patch(trr.row(owner="Alpha"), trr.rd(by="Beta", commenter="Beta"))[0])
        self.assertIsNotNone(r.read_record_patch(trr.row(owner="Sandra and Andy"), trr.rd(by="And", commenter="And"))[0])
        self.assertIsNotNone(r.read_record_patch(trr.row(owner="Sandra"), trr.rd(by="Andy", commenter="Andy"))[0])
        self.assertIsNone(r.read_record_patch(trr.row(owner="Sandra and Andy"), trr.rd(by="Andy", commenter="Andy"))[0])

    def test_a_relay_login_or_the_nc_text_in_the_list_is_no_name(self):
        for text in ("dume, Alpha", "Alpha, not checked", "insyncalan & Alpha"):
            self.assertEqual(r.owner_names(text), {"alpha"}, text)


def _tool_row(owner, by):
    rec = dict(sha8=H8, verdict="APPROVE", by=by, commenter=by, at=100)
    return dict(stage=6, owner=owner, gh_state=dict(head_sha=HEAD), read_record=rec)


class Tool(unittest.TestCase):
    """the operator tool is NOT changed by this row (per the PM comment): it still compares the reader with the whole owner text."""

    def test_operator_tool_is_unchanged_whole_text_compare(self):
        self.assertTrue(crr.report(_tool_row("Alpha & Beta", "Alpha"), now=1000)[2])      # as on main: a listed name is not split here (NOT THIS PR)
        self.assertEqual(crr.report(_tool_row("Alpha", "Alpha"), now=1000)[2:], (False, "reader is the row's owner"))
        self.assertFalse(hasattr(crr, "owner_names"))


class GateRecord(unittest.TestCase):
    """the stored-record path of the read gate: an APPROVE record by a listed owner or author does not count; a CHANGES record still blocks whoever signs it."""

    def gate(self, owner, by, verdict, author="Builder", rule=None):
        row = dict(row=1, stage=4, pr=12, owner=owner, gh_state=dict(head_sha=HEAD), read_record=dict(sha8=H8, head=HEAD, verdict=verdict, by=by, commenter=by, at=100))
        return lg._read(row, dict(pr_author=author, reads=[]), HEAD, 4, 1000, rule)

    def test_an_approve_record_by_a_listed_owner_or_author_does_not_count(self):
        for text in LISTS:
            for by in ("Alpha", "Beta"):
                self.assertNotEqual(self.gate(text, by, "APPROVE")[0], "pass", (text, by))
                self.assertNotEqual(self.gate("Owner", by, "APPROVE", author=text)[0], "pass", (text, by))
            self.assertEqual(self.gate(text, "Gamma", "APPROVE", author=text)[0], "pass", text)

    def test_default_mode_folds_the_case_of_owner_and_author(self):
        self.assertNotEqual(self.gate("Owner", "Author-X", "APPROVE", author="author-x")[0], "pass")
        self.assertNotEqual(self.gate("Owner", "Author-X", "APPROVE", author="author-x", rule="same_name")[0], "pass")
        self.assertNotEqual(self.gate("Owner", "BETA", "APPROVE", author="Alpha & Beta")[0], "pass")
        self.assertNotEqual(self.gate("owner-o", "Owner-O", "APPROVE", author="x", rule="exact")[0], "pass")      # the OWNER is folded under exact too

    def test_exact_mode_compares_the_author_names_case_sensitively(self):
        # exact: `by` must equal a listed author name as written, else it is not excluded (as the queue tick test pins for one author)
        self.assertEqual(self.gate("Owner", "Author-X", "APPROVE", author="author-x", rule="exact")[0], "pass")
        self.assertNotEqual(self.gate("Owner", "author-x", "APPROVE", author="author-x", rule="exact")[0], "pass")
        self.assertEqual(self.gate("Owner", "Beta", "APPROVE", author="Alpha & beta", rule="exact")[0], "pass")      # 'Beta' is not the listed 'beta'
        for text in LISTS[:-1]:      # all but 'ALPHA and BETA' (a different case: not excluded under exact)
            for by in ("Alpha", "Beta"):
                self.assertNotEqual(self.gate("Owner", by, "APPROVE", author=text, rule="exact")[0], "pass", (text, by))      # lists split in exact mode too
        self.assertNotEqual(self.gate("Owner", "Beta", "APPROVE", author="Alpha AND Beta", rule="exact")[0], "pass")
        self.assertEqual(self.gate("Owner", "Gamma", "APPROVE", author="Alpha & Beta", rule="exact")[0], "pass")
        self.assertEqual(self.gate("Owner", "Alpha", "APPROVE", author="ALPHA and BETA", rule="exact")[0], "pass")

    def test_exact_and_default_give_the_same_for_a_changes_record(self):
        for rule in (None, "exact"):
            self.assertEqual(self.gate("Alpha & Beta", "Alpha", "CHANGES", rule=rule)[0], "fail")

    def test_a_changes_record_by_a_listed_owner_still_blocks(self):
        for text in LISTS:
            self.assertEqual(self.gate(text, "Alpha", "CHANGES")[0], "fail", text)
            self.assertEqual(self.gate("Owner", "Beta", "CHANGES", author=text)[0], "fail", text)


class Same(unittest.TestCase):
    def test_the_gate_and_the_writer_use_one_splitter(self):
        self.assertIs(lg._names, r.owner_names)
        for text in SPELLINGS:
            self.assertEqual(lg._names(text), r.owner_names(text), repr(text))
        self.assertEqual(lg._names(["Alpha & Beta", "Gamma"]), r.owner_names(["Alpha & Beta", "Gamma"]))

    def test_the_names_of_the_lists(self):
        for text in LISTS:
            self.assertTrue({"alpha", "beta"} <= r.owner_names(text), text)
        self.assertTrue({"cap", "stark"} <= r.owner_names("Cap (x, Stark"))


class Patch(unittest.TestCase):
    BASE, PATCH = ("..", "..", "tower-ref", "ledger_guard.py"), "stage7_read_record.patch"

    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        ref = os.path.join(HERE, "..", "..", "tower-ref")
        f = os.path.join(c.tmp, "ledger_guard_rr.py")
        shutil.copy(os.path.join(HERE, *c.BASE), f)
        subprocess.run(["patch", "-s", f, os.path.join(HERE, "..", "..", "tower-patch", c.PATCH)], check=True)
        sys.path.insert(0, ref)
        try:
            spec = importlib.util.spec_from_file_location("ledger_guard_rr_list", f)
            c.m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c.m)
        finally:
            sys.path.remove(ref)

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def rr(self, by):
        return dict(sha8=H8, verdict="APPROVE", by=by, commenter=by, at=100)

    def test_a_record_by_a_listed_owner_does_not_count(self):
        for text in LISTS:
            for by in ("Alpha", "Beta"):
                self.assertFalse(self.m.rr_counts(self.rr(by), text.lower(), 1000), (text, by))
            self.assertTrue(self.m.rr_counts(self.rr("Gamma"), text.lower(), 1000), text)

    def test_a_changes_record_is_unchanged_from_main(self):
        ch = dict(self.rr("Alpha"), verdict="CHANGES")
        for text in LISTS:
            self.assertTrue(self.m.rr_counts(ch, text.lower(), 1000), text)      # main: a whole-text compare, so a CHANGES by a listed name still counts (blocks)
        self.assertFalse(self.m.rr_counts(ch, "alpha", 1000))      # main: a sole owner's CHANGES is ignored by rr_counts: left as is

    def test_a_single_owner_and_no_inside_word_split(self):
        self.assertFalse(self.m.rr_counts(self.rr("Alpha"), "alpha", 1000))
        self.assertTrue(self.m.rr_counts(self.rr("Beta"), "alpha", 1000))
        self.assertTrue(self.m.rr_counts(self.rr("And"), "sandra and andy", 1000))
        self.assertFalse(self.m.rr_counts(self.rr("Andy"), "sandra and andy", 1000))

    def test_the_patch_splitter_equals_read_record_owner_names(self):
        for text in SPELLINGS:
            self.assertEqual(self.m.rr_owner_names(text), r.owner_names(text) or set(), repr(text))
        self.assertEqual(self.m.rr_owner_names(["Alpha & Beta", "Gamma"]), r.owner_names(["Alpha & Beta", "Gamma"]))


class PatchCombined(Patch):
    BASE, PATCH = ("..", "..", "tower-patch", "fixtures", "ledger_guard.live-01-12.py"), "ledger_guard_read_record_and_numbering.patch"


if __name__ == "__main__":
    unittest.main()
