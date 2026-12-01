"""read_record: parse_read_line, the pure patch, the guarded write helper (a recording callable for guard.write, no bucket) and the --kv CLI of tools/read_record_write.py."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, read_record as r  # noqa: E402
import read_record_write  # noqa: E402

HEAD = "a" * 40
H8 = "a" * 8


def row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x", gh_state=dict(head_sha=HEAD)), **kw)


def rd(**kw):
    return dict(dict(pr=12, sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100, pr_author="Builder"), **kw)


class Parse(unittest.TestCase):
    def test_reader_name_and_fields(self):
        self.assertEqual(r.parse_read_line("READ 12 aaaaaaaa APPROVE (Reader, 30-11 02:00) all good"), dict(pr="12", sha8=H8, verdict="APPROVE", by="Reader"))
        self.assertEqual(r.parse_read_line("READ 12 aaaaaaaa CHANGES (Reader; x)")["by"], "Reader")

    def test_repost_is_the_reader_repost(self):
        self.assertEqual(r.parse_read_line("READ 12 aaaaaaaa APPROVE (repost, Reader, 30-11)")["by"], "repost")

    def test_no_name_is_none(self):
        self.assertIsNone(r.parse_read_line("READ 12 aaaaaaaa APPROVE")["by"])
        self.assertIsNone(r.parse_read_line("READ 12 aaaaaaaa APPROVE looks fine (Reader)")["by"])
        self.assertIsNone(r.parse_read_line("READ 12 aaaaaaaa APPROVE ()")["by"])

    def test_anchored_at_line_start_no_prefix_quote_or_embedded(self):
        # was test_prefix_like_the_gate...: pinned "Reader: READ ..." as accepted; wrong by design now (review of #601: anchored, no match inside quoted or embedded text)
        for t in ("Reader: READ 12 aaaaaaaa APPROVE (Reader, x)", "> READ 12 aaaaaaaa APPROVE (Reader, x)", "Re: READ 12 aaaaaaaa APPROVE (Reader)",
                  "I think READ 12 aaaaaaaa APPROVE (Reader)", "ok\nREAD 12 aaaaaaaa APPROVE (Reader)", "> READ 12 aaaaaaaa APPROVE (A)\nREAD 12 aaaaaaaa APPROVE (B)"):
            self.assertIsNone(r.parse_read_line(t), t)

    def test_anchored_line_one_only_and_leading_blank_space_ok(self):
        self.assertEqual(r.parse_read_line("  \nREAD 12 aaaaaaaa APPROVE (Reader, x)\n> READ 99 bbbbbbbb CHANGES (Evil)")["pr"], "12")
        self.assertEqual(r.parse_read_line("READ 12 aaaaaaaa APPROVE (Reader)\nREAD 12 aaaaaaaa CHANGES (Evil)")["verdict"], "APPROVE")

    def test_not_a_read_line(self):
        for t in ("hello", "READ 12 aaaa APPROVE (X)", "READ 12 aaaaaaaa MAYBE (X)", "READ 12 AAAAAAAA APPROVE (X)", "READ 12 aaaaaaaa APPROVEX (X)", None, 5, ""):
            self.assertIsNone(r.parse_read_line(t), t)


ZW = "\u200b"
CYR_E = "R\u0435ader"      # Cyrillic small ie inside an otherwise Latin name
FULL = "\uff32eader"        # fullwidth R: NFKC turns it into ASCII R


class Norm(unittest.TestCase):
    """one name function for the writer, the gate patch and live_kv/check_read_record.py (read_record.norm_name / clean_name)."""
    def test_plain_ascii_login_is_casefolded(self):
        self.assertEqual(r.norm_name("Reader"), "reader")
        self.assertEqual(r.norm_name("  a-b-9 "), "a-b-9")
        self.assertEqual(r.clean_name(" Reader "), "Reader")

    def test_zero_width_and_format_characters_are_stripped(self):
        for t in ("Rea" + ZW + "der", ZW + "Reader", "Reader\u200c", "Re\u200dader", "\ufeffReader", "Re\u2060ader", "Re\u00adader"):
            self.assertEqual(r.norm_name(t), "reader", repr(t))

    def test_nfkc_folds_compatibility_forms(self):
        self.assertEqual(r.norm_name(FULL), "reader")

    def test_confusables_and_mixed_scripts_are_refused(self):
        for t in (CYR_E, "\u0440eader", "\u03bfwner", "Reader\u00df", "\u212aeeper2".replace("\u212a", "\u0138"), "r\u00e9ader"):
            self.assertIsNone(r.norm_name(t), repr(t))

    def test_not_a_login_is_refused(self):
        for t in ("", "  ", "-reader", "re ader", "re_ader", "a" * 40, "Re\nader", "Reader,x", None, 5, ["Reader"], ZW):
            self.assertIsNone(r.norm_name(t), repr(t))
        self.assertEqual(r.norm_name("a" * 39), "a" * 39)

    def test_a_kelvin_or_long_s_that_folds_to_ascii_is_taken_as_ascii_by_nfkc(self):
        self.assertEqual(r.norm_name("\u212aeeper"), "keeper")

    def test_fold_text_is_the_one_fold_clean_name_is_built_on(self):
        for t in ("Reader", "Rea" + ZW + "der", FULL, "\ufeffReader\u200c", "  Reader ", "\u212aeeper"):
            self.assertEqual(r.fold_text(t), r.clean_name(t), repr(t))
        for t in ("r\u00e9ader", "re ader", "Reader,x", "caf\u00e9 au lait"):
            self.assertIsNone(r.clean_name(t), repr(t))
            self.assertEqual(r.fold_text(t), t, repr(t))
        self.assertEqual(r.fold_text(" a" + ZW + " b "), "a b")


class Patch(unittest.TestCase):
    def test_accepts_and_stores_the_five_fields(self):      # CHANGED by design (was test_accepts_and_stores_the_four_fields {sha8, verdict, by, at}): the record also stores `commenter`, the poster of the READ comment, which the gate compares with `by`
        new, notes = r.read_record_patch(row(), rd())
        self.assertEqual((new, notes), (dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100), []))

    def test_commenter_missing_is_not_checked_and_never_defaults_to_by(self):
        for c in (None, "", "  ", 5, ["Reader"]):
            new, notes = r.read_record_patch(row(), rd(commenter=c))
            self.assertIsNone(new, c)
            self.assertTrue(notes[0].startswith("NOT CHECKED") and "commenter" in notes[0], (c, notes))
        x = rd()
        x.pop("commenter")
        new, notes = r.read_record_patch(row(), x)
        self.assertIsNone(new)
        self.assertTrue(notes[0].startswith("NOT CHECKED"))

    def test_commenter_is_stored_trimmed_and_as_posted_even_when_it_differs_from_by(self):
        self.assertEqual(r.read_record_patch(row(), rd(commenter="  Poster "))[0]["commenter"], "Poster")      # the writer does not judge: the gate counts the record only when commenter == by

    def test_an_old_four_field_record_is_rewritten_with_the_commenter(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Reader", at=100)
        new, notes = r.read_record_patch(row(read_record=old), rd())
        self.assertEqual(new, dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100))

    def test_changes_verdict_accepted(self):
        self.assertEqual(r.read_record_patch(row(), rd(verdict="CHANGES"))[0]["verdict"], "CHANGES")

    def test_exact_head_only(self):
        new, notes = r.read_record_patch(row(), rd(sha8="bbbbbbbb"))
        self.assertIsNone(new)
        self.assertEqual(notes, ["REFUSED: read is on head bbbbbbbb, the row's head is aaaaaaaa"])

    def test_one_char_off_head_refused(self):
        self.assertIsNone(r.read_record_patch(row(), rd(sha8="aaaaaaab"))[0])
        self.assertIsNone(r.read_record_patch(row(), rd(sha8="baaaaaaa"))[0])

    def test_no_head_not_checked(self):
        new, notes = r.read_record_patch(row(gh_state={}), rd())
        self.assertIsNone(new)
        self.assertTrue(notes[0].startswith("NOT CHECKED"))

    def test_pr_must_match_and_exist(self):
        self.assertTrue(r.read_record_patch(row(), rd(pr=13))[1][0].startswith("REFUSED"))
        self.assertTrue(r.read_record_patch(row(pr=None), rd())[1][0].startswith("NOT CHECKED"))
        self.assertTrue(r.read_record_patch(None, rd())[1][0].startswith("NOT CHECKED"))

    def test_reader_is_owner_refused_any_case(self):
        for by in ("Owner-x", "owner-x", "OWNER-X"):
            new, notes = r.read_record_patch(row(), rd(by=by))
            self.assertIsNone(new)
            self.assertIn("REFUSED", notes[0])
            self.assertIn("owner", notes[0])

    def test_reader_is_pr_author_refused(self):
        new, notes = r.read_record_patch(row(), rd(by="builder"))
        self.assertIsNone(new)
        self.assertIn("author", notes[0])
        self.assertTrue(notes[0].startswith("REFUSED"))

    def test_missing_pr_author_not_checked(self):
        for a in (None, "", "  "):
            new, notes = r.read_record_patch(row(), rd(pr_author=a))
            self.assertIsNone(new)
            self.assertTrue(notes[0].startswith("NOT CHECKED"), a)

    def test_missing_name_or_owner_not_checked(self):
        self.assertTrue(r.read_record_patch(row(), rd(by=None))[1][0].startswith("NOT CHECKED"))
        self.assertTrue(r.read_record_patch(row(owner=None), rd())[1][0].startswith("NOT CHECKED"))

    def test_other_verdict_refused(self):
        for v in ("MAYBE", "approve", None, ""):
            new, notes = r.read_record_patch(row(), rd(verdict=v))
            self.assertIsNone(new)
            self.assertTrue(notes[0].startswith("REFUSED"), v)

    def test_at_must_be_readable(self):
        for a in (None, "", "x", float("nan"), float("inf"), True):
            self.assertTrue(r.read_record_patch(row(), rd(at=a))[1][0].startswith("NOT CHECKED"), a)
        self.assertEqual(r.read_record_patch(row(), rd(at="2026-12-01T01:00:00Z"), now=2e9)[0]["at"], 1796086800)      # an ISO input is STORED as epoch seconds (a number): the gate orders reads by a numeric ts

    def test_older_at_does_not_overwrite_same_head(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Other", at=200)
        new, notes = r.read_record_patch(row(read_record=old), rd(verdict="CHANGES", at=100))
        self.assertIsNone(new)
        self.assertEqual(len(notes), 1)
        self.assertFalse(notes[0].startswith(("REFUSED", "NOT CHECKED")))

    def test_older_iso_vs_number_compared_as_time(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Other", at="2026-12-01T00:00:00Z")
        self.assertIsNone(r.read_record_patch(row(read_record=old), rd(at=1.0))[0])
        self.assertIsNotNone(r.read_record_patch(row(read_record=old), rd(at="2026-12-02T00:00:00Z"), now=2e9)[0])

    def test_retracted_exact_match_replaces_an_older_read_and_nothing_else_does(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Other", commenter="Other", at=200)
        x = rd(verdict="CHANGES", at=100)
        self.assertIsNone(r.read_record_patch(row(read_record=old), x)[0])      # without `retracted` the older read never replaces (as before)
        self.assertEqual(r.read_record_patch(row(read_record=old), x, retracted=[("other", H8, 200)])[0]["verdict"], "CHANGES")
        for bad in ([("Other", H8, 201)], [("Other", "cccccccc", 200)], [("Third", H8, 200)], [], None):
            self.assertIsNone(r.read_record_patch(row(read_record=old), x, retracted=bad)[0], bad)
        chg = dict(old, verdict="CHANGES")      # a stored CHANGES is never a retracted APPROVE
        self.assertIsNone(r.read_record_patch(row(read_record=chg), x, retracted=[("Other", H8, 200)])[0])

    def test_retracted_replace_still_runs_every_other_rule(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Other", commenter="Other", at=200)
        new, notes = r.read_record_patch(row(read_record=old), rd(by="Owner-x", at=100), retracted=[("Other", H8, 200)])      # the reader is the row owner
        self.assertEqual((new, notes[0][:7]), (None, "REFUSED"))

    def test_newer_at_overwrites_same_head(self):
        old = dict(sha8=H8, verdict="CHANGES", by="Other", at=50)
        self.assertEqual(r.read_record_patch(row(read_record=old), rd(at=100))[0]["verdict"], "APPROVE")

    def test_identical_record_is_no_change(self):
        new, notes = r.read_record_patch(row(read_record=dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100)), rd())
        self.assertIsNone(new)
        self.assertTrue(notes)

    def test_new_head_replaces_even_with_older_at(self):
        old = dict(sha8="cccccccc", verdict="APPROVE", by="Other", at=999)
        new, _ = r.read_record_patch(row(read_record=old), rd(at=1))
        self.assertEqual((new["sha8"], new["at"]), (H8, 1))

    def test_row_not_changed(self):
        x = row()
        before = json.dumps(x, sort_keys=True)
        r.read_record_patch(x, rd())
        self.assertEqual(json.dumps(x, sort_keys=True), before)


    # --- reviewer A READ #604 CHANGES: normalised names, equal-at rule, bound at ---
    def test_names_are_normalised_zero_width_is_the_same_reader(self):
        new, notes = r.read_record_patch(row(), rd(by="Rea" + ZW + "der", commenter="Reader" + ZW))
        self.assertEqual((new["by"], new["commenter"], notes), ("Reader", "Reader", []))

    def test_confusable_reader_or_commenter_is_not_checked_and_not_written(self):
        for kw in (dict(by=CYR_E), dict(commenter=CYR_E), dict(by="a" * 40)):
            new, notes = r.read_record_patch(row(), rd(**kw))
            self.assertIsNone(new, kw)
            self.assertTrue(notes[0].startswith("NOT CHECKED"), (kw, notes))

    def test_a_zero_width_owner_or_author_lookalike_is_still_the_owner_or_author(self):
        self.assertIn("owner", r.read_record_patch(row(), rd(by="O" + ZW + "wner-x"))[1][0])
        self.assertIn("author", r.read_record_patch(row(), rd(by="Build" + ZW + "er"))[1][0])
        self.assertIn("author", r.read_record_patch(row(), rd(pr_author="Build" + ZW + "er", by="builder"))[1][0])

    def test_equal_at_changes_over_approve_overwrites(self):
        old = dict(sha8=H8, verdict="APPROVE", by="Other", commenter="Other", at=100)
        new, notes = r.read_record_patch(row(read_record=old), rd(verdict="CHANGES", at=100))
        self.assertEqual((new["verdict"], notes), ("CHANGES", []))

    def test_equal_at_approve_never_overrides_changes_or_approve(self):
        for ov in ("CHANGES", "APPROVE"):
            old = dict(sha8=H8, verdict=ov, by="Other", commenter="Other", at=100)
            new, notes = r.read_record_patch(row(read_record=old), rd(verdict="APPROVE", at=100))
            self.assertIsNone(new, ov)
            self.assertFalse(notes[0].startswith(("REFUSED", "NOT CHECKED")))

    def test_equal_at_changes_over_changes_is_no_change(self):
        old = dict(sha8=H8, verdict="CHANGES", by="Other", commenter="Other", at=100)
        self.assertIsNone(r.read_record_patch(row(read_record=old), rd(verdict="CHANGES", at=100))[0])

    def test_later_at_beats_older_even_changes_by_approve(self):
        old = dict(sha8=H8, verdict="CHANGES", by="Other", commenter="Other", at=100)
        self.assertEqual(r.read_record_patch(row(read_record=old), rd(verdict="APPROVE", at=101))[0]["verdict"], "APPROVE")

    def test_at_bound_zero_negative_and_future_are_refused(self):
        for a in (0, -5, 1001, "1970-01-01T00:20:00Z"):
            new, notes = r.read_record_patch(row(), rd(at=a), now=1000)
            self.assertIsNone(new, a)
            self.assertTrue(notes[0].startswith("REFUSED") and "at" in notes[0], (a, notes))
        self.assertEqual(r.read_record_patch(row(), rd(at=1000), now=1000)[0]["at"], 1000)

    def test_at_bound_defaults_to_the_clock(self):
        self.assertTrue(r.read_record_patch(row(), rd(at=4e12))[1][0].startswith("REFUSED"))
        self.assertIsNotNone(r.read_record_patch(row(), rd(at=100))[0])


class Entry(unittest.TestCase):
    """the commenter is the login of the GitHub comment's author, taken from the comment object, never a free file field."""
    def comment(self, **kw):
        return dict(dict(id=77, user=dict(login="Reader"), body="READ 12 aaaaaaaa APPROVE (Reader, 30-11)", created_at="1970-01-01T00:01:40Z"), **kw)

    def test_fields_come_from_the_comment(self):
        f, note = r.entry_fields(dict(ticket="1", comment=self.comment()))
        self.assertEqual((f, note), (dict(line="READ 12 aaaaaaaa APPROVE (Reader, 30-11)", commenter="Reader", at="1970-01-01T00:01:40Z"), None))

    def test_a_bare_commenter_field_without_the_comment_is_not_checked(self):
        f, note = r.entry_fields(dict(ticket="1", line="READ 12 aaaaaaaa APPROVE (Reader)", commenter="Reader", at=100))
        self.assertIsNone(f)
        self.assertTrue(note.startswith("NOT CHECKED") and "login" in note, note)

    def test_comment_without_a_login_or_id_is_not_checked(self):
        for c in (self.comment(user=None), self.comment(user=dict(login="")), self.comment(user=dict(login=CYR_E)), self.comment(id=None), self.comment(id=True), self.comment(body=5), "x", None, []):
            f, note = r.entry_fields(dict(ticket="1", comment=c))
            self.assertIsNone(f, c)
            self.assertTrue(note.startswith("NOT CHECKED"), (c, note))

    def test_a_file_field_that_disagrees_with_the_comment_is_refused(self):
        for kw in (dict(commenter="Poster"), dict(line="READ 12 aaaaaaaa APPROVE (Poster)"), dict(at=999)):
            f, note = r.entry_fields(dict(dict(ticket="1", comment=self.comment()), **kw))
            self.assertIsNone(f, kw)
            self.assertTrue(note.startswith("REFUSED"), (kw, note))

    def test_a_file_field_that_agrees_is_accepted_zero_width_login_is_the_same(self):
        f, note = r.entry_fields(dict(ticket="1", comment=self.comment(user=dict(login="Reader" + ZW)), commenter="reader", at=100, line="READ 12 aaaaaaaa APPROVE (Reader, 30-11)"))
        self.assertEqual((f["commenter"], note), ("Reader", None))


class Rec:
    def __init__(self):
        self.calls = []

    async def __call__(self, b, key, new, **kw):
        self.calls.append((b, key, new, kw))
        return 42


class Kvl:
    """Only what write_read_record reads: get(), b, guard.write, log_path, _run (a plain object, not a bucket)."""
    def __init__(self, rw, rev=7):
        self.r, self.rev, self.b, self.log_path = rw, rev, "BUCKET", "LOG"
        self.guard = type("G", (), {})()
        self.guard.write = Rec()

    def get(self, t):
        return (self.r, self.rev) if self.r is not None else None

    def _run(self, c):
        import asyncio
        return asyncio.run(c)


class Helper(unittest.TestCase):
    def test_apply_calls_guard_write_once_stage_and_fields_untouched(self):
        base = row(sub_state="qa", title="t")
        k = Kvl(base)
        res = r.write_read_record(k, "1", rd(), by="read-record-write", cmd="read-record-write", reason="why", apply=True)
        self.assertEqual(len(k.guard.write.calls), 1)
        b, key, new, kw = k.guard.write.calls[0]
        self.assertEqual((b, key), ("BUCKET", "1"))
        self.assertEqual((kw["last"], kw["mode"], kw["by"], kw["cmd"], kw["reason"], kw["log_path"], kw["old"]), (7, "update", "read-record-write", "read-record-write", "why", "LOG", base))
        self.assertEqual(new["read_record"], dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100))
        self.assertEqual({a: v for a, v in new.items() if a != "read_record"}, base)
        self.assertEqual(new["stage"], 4)
        self.assertEqual((res["applied"], res["rev"]), (True, 42))

    def test_dry_never_calls_guard_write(self):
        k = Kvl(row())
        res = r.write_read_record(k, "1", rd(), by="b", cmd="c", reason="r")
        self.assertEqual(k.guard.write.calls, [])
        self.assertEqual((res["changed"], res["applied"]), (True, False))

    def test_refused_and_no_row_never_write(self):
        ks = [Kvl(row()), Kvl(row(owner="Reader")), Kvl(None)]
        res = [r.write_read_record(k, "1", rd(), by="b", cmd="c", reason="r", apply=True) for k in ks]
        self.assertEqual([len(k.guard.write.calls) for k in ks], [1, 0, 0])
        self.assertTrue(res[1]["refused"] and res[2]["refused"])
        self.assertFalse(res[1]["applied"])


class Cli(unittest.TestCase):
    def run_main(self, argv, kvl=None, opener=None):
        saved = kv_ledger.cli_open
        kv_ledger.cli_open = opener or (lambda by: kvl)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = read_record_write.main(argv)
        finally:
            kv_ledger.cli_open = saved
        return rc, out.getvalue(), err.getvalue()

    def reads_file(self, d):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(d, f)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    class K(Kvl):
        def close(self):
            self.closed = True

    def entry(self, **kw):
        kw = dict(kw)
        c = dict(id=5, user=dict(login=kw.pop("login", "Reader")), body=kw.pop("line", "READ 12 aaaaaaaa APPROVE (Reader, 30-11)"), created_at=kw.pop("created", "1970-01-01T00:01:40Z"))
        return dict(dict(ticket="1", pr=12, comment=c, pr_author="Builder"), **kw)

    def test_no_kv_is_a_usage_error(self):
        rc, _, _ = self.run_main(["--reads", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)

    def test_db_refused_nothing_opened(self):
        rc, _, err = self.run_main(["--kv", "--db", "x", "--reads", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", err)

    def test_not_checked_open_exits_2_and_name(self):
        seen = []
        rc, _, _ = self.run_main(["--kv", "--reads", self.reads_file([])], opener=lambda by: seen.append(by))
        self.assertEqual((rc, seen), (2, ["read-record-write"]))

    def test_dry_then_apply(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--reads", self.reads_file([self.entry()])], kvl=k)
        self.assertEqual(rc, 0)
        self.assertIn("1: would write read_record APPROVE on aaaaaaaa", out)
        self.assertEqual(k.guard.write.calls, [])
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry()])], kvl=k)
        self.assertEqual((rc, len(k.guard.write.calls)), (0, 1))
        self.assertIn("1: written (rev 42)", out)

    def test_missing_comment_or_login_is_not_checked_and_nothing_is_written(self):
        k = self.K(row())
        e = self.entry()
        e.pop("comment")
        e.update(commenter="Reader", line="READ 12 aaaaaaaa APPROVE (Reader)", at=100)      # a caller-supplied commenter alone is not trusted
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([e, self.entry(ticket="2", login="")])], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED", out)
        self.assertIn("login", out)
        self.assertIn("2: NOT CHECKED", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_a_commenter_field_that_differs_from_the_comment_login_is_refused_nothing_written(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry(commenter="Reader", login="Poster")])], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("1: REFUSED", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_the_comment_login_reaches_the_written_record(self):
        k = self.K(row())
        rc, _, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry(login="Poster")])], kvl=k)
        self.assertEqual(rc, 0)
        self.assertEqual(k.guard.write.calls[0][2]["read_record"]["commenter"], "Poster")

    def test_a_repost_line_never_enters_the_reads_file_nothing_is_written(self):
        # CHANGED (my own unmerged test; reviewers A and B): it pinned the trap '(repost, Reader' = reader 'repost' being WRITTEN; a repost line must never become a read
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry(line="READ 12 aaaaaaaa APPROVE (repost, Reader)")])], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("never enters the reads file", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_no_name_and_not_a_line_not_checked(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry(line="READ 12 aaaaaaaa APPROVE"), self.entry(ticket="2", line="hi")])], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED", out)
        self.assertIn("2: NOT CHECKED: not a READ line", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_missing_author_exit_2_refused_rule_exit_1(self):
        k = self.K(row())
        rc, out, _ = self.run_main(["--kv", "--reads", self.reads_file([self.entry(pr_author=None)])], kvl=k)
        self.assertEqual(rc, 2)
        rc, out, _ = self.run_main(["--kv", "--reads", self.reads_file([self.entry(line="READ 12 aaaaaaaa APPROVE (Owner-x, x)")])], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("1: REFUSED", out)

    def test_exception_per_ticket_batch_goes_on(self):
        k = self.K(row())

        async def boom(*a, **kw):
            raise RuntimeError("guard says no")
        k.guard.write = boom
        orig = k.get
        k.get = lambda t: orig(t) if t != "3" else (_ for _ in ()).throw(kv_ledger.NotChecked("NOT CHECKED: read of ticket 3 failed: X"))
        rc, out, _ = self.run_main(["--kv", "--apply", "--reads", self.reads_file([self.entry(), self.entry(ticket="3")])], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED: RuntimeError: guard says no", out)
        self.assertIn("3: NOT CHECKED: read of ticket 3 failed", out)

    def test_no_row_and_bad_file(self):
        k = self.K(None)
        rc, out, _ = self.run_main(["--kv", "--reads", self.reads_file([self.entry()])], kvl=k)
        self.assertEqual(rc, 2)
        rc, _, _ = self.run_main(["--kv", "--reads", "/nonexistent.json"], kvl=k)
        self.assertEqual(rc, 2)
        rc, _, _ = self.run_main(["--kv"], kvl=k)
        self.assertEqual(rc, 2)


class Repost(unittest.TestCase):
    """A repost line '(repost, Reader' reads as reader 'repost' (the name right after the paren): it must NEVER become a read."""

    def test_the_repost_line_parses_as_reader_repost(self):
        self.assertEqual(r.parse_read_line("READ 7 %s APPROVE (repost, Reader, 02:00)" % H8)["by"], "repost")

    def test_a_repost_or_correction_marker_is_refused_not_a_read(self):
        for marker in ("repost", "Repost", "correction", "re-read"):
            line = "READ 7 %s APPROVE (%s, Reader, 02:00; x)" % (H8, marker)
            p = r.parse_read_line(line)
            new, notes = r.read_record_patch(row(), dict(rd(), by=p["by"]))
            self.assertIsNone(new, marker)
            self.assertTrue(notes[0].startswith("REFUSED") and "never enters the reads file" in notes[0], (marker, notes))

    def test_a_real_reader_name_is_still_accepted(self):
        p = r.parse_read_line("READ 7 %s APPROVE (Reader, 02:00; ok)" % H8)
        new, notes = r.read_record_patch(row(), dict(rd(), by=p["by"]))
        self.assertEqual(new["by"], "Reader")


if __name__ == "__main__":
    unittest.main()
