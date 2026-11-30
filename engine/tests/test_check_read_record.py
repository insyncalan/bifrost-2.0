"""live_kv/check_read_record.py: the pure rules (report, latest) that mirror the stage 7 gate patch (tower-patch/stage7_read_record.patch). Importable without NATS: only main() opens the KV, and it is not run here."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "live_kv"))
import check_read_record as c  # noqa: E402

HEAD = "a" * 40
H8 = "a" * 8


def rr(**kw):
    return dict(dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100), **kw)


def row(rec=None, **kw):
    d = dict(stage=6, owner="Builder", gh_state=dict(head_sha=HEAD))
    if rec is not None:
        d["read_record"] = rec
    return dict(d, **kw)


def counts(r, now=1000, others=(), keeper_changes=False):
    return c.report(r, now=now, others=others, keeper_changes=keeper_changes)[2]


ZW = "\u200b"
CYR_E = "R\u0435ader"


class Names(unittest.TestCase):
    """the same name function as the writer and the gate patch: NFKC, format characters stripped, ASCII login only."""
    def test_zero_width_in_by_or_commenter_still_matches(self):
        self.assertTrue(counts(row(rr(by="Rea" + ZW + "der", commenter="reader"))))
        self.assertTrue(counts(row(rr(commenter="Reader\ufeff"))))

    def test_confusable_by_or_commenter_does_not_count(self):
        self.assertFalse(counts(row(rr(by=CYR_E, commenter=CYR_E))))
        self.assertFalse(counts(row(rr(commenter=CYR_E))))
        self.assertFalse(counts(row(rr(by="a" * 40, commenter="a" * 40))))

    def test_a_zero_width_owner_lookalike_is_the_owner(self):
        self.assertFalse(counts(row(rr(by="Build" + ZW + "er", commenter="Builder"))))


class Report(unittest.TestCase):
    def test_a_good_record_counts(self):
        head, rec, ok, why = c.report(row(rr()), now=1000)
        self.assertEqual((head, ok), (H8, True))
        self.assertIn("APPROVE", why)

    def test_no_record_or_not_a_dict(self):
        self.assertFalse(counts(row()))
        self.assertFalse(counts(row("x")))
        self.assertFalse(counts(None))

    def test_commenter_missing_or_other_than_by_does_not_count(self):
        r_ = rr()
        r_.pop("commenter")
        self.assertFalse(counts(row(r_)))
        self.assertFalse(counts(row(rr(commenter="Other"))))
        self.assertFalse(counts(row(rr(commenter=""))))
        self.assertFalse(counts(row(rr(commenter=5))))

    def test_commenter_equals_by_ignoring_case_and_space(self):
        self.assertTrue(counts(row(rr(commenter=" reader "))))

    def test_at_must_be_a_finite_number_above_zero_and_not_after_now(self):
        for a in (None, True, False, float("nan"), float("inf"), 0, -5, "2026-12-01T01:00:00Z", 1000.5, 2000):
            self.assertFalse(counts(row(rr(at=a))), a)
        self.assertTrue(counts(row(rr(at=1000))))      # equal to now counts

    def test_malformed_fields_do_not_count(self):
        for bad in (rr(by=""), rr(by=None), rr(verdict="MAYBE"), rr(sha8="abc"), rr(sha8=None)):
            self.assertFalse(counts(row(bad)), bad)

    def test_owner_is_never_the_reader_any_case(self):
        self.assertFalse(counts(row(rr(by="builder", commenter="builder"))))

    def test_other_head_or_no_head_does_not_count(self):
        self.assertFalse(counts(row(rr(sha8="c" * 8))))
        self.assertFalse(counts(row(rr(), gh_state={})))
        self.assertFalse(counts(row(rr(), gh_state=None)))

    def test_old_row_only_a_record_in_a_new_row_is_not_looked_at(self):
        self.assertFalse(counts(dict(row(), stage=7, new_data=dict(read_record=rr()))))      # the tool reads the row as it stands: only its own read_record

    def test_now_defaults_to_the_clock(self):
        self.assertTrue(c.report(row(rr(at=100)))[2])
        self.assertFalse(c.report(row(rr(at=4e12)))[2])


class Latest(unittest.TestCase):
    def test_newer_beats_older_either_way(self):
        self.assertEqual(c.latest([(100, "APPROVE"), (200, "CHANGES")]), "CHANGES")
        self.assertEqual(c.latest([(300, "APPROVE"), (200, "CHANGES")]), "APPROVE")

    def test_equal_at_changes_wins(self):
        self.assertEqual(c.latest([(200, "APPROVE"), (200, "CHANGES")]), "CHANGES")
        self.assertEqual(c.latest([(200, "CHANGES"), (200, "APPROVE")]), "CHANGES")

    def test_equal_at_two_approves_pass_and_none_is_none(self):
        self.assertEqual(c.latest([(200, "APPROVE"), (200, "APPROVE")]), "APPROVE")
        self.assertIsNone(c.latest([]))

    def test_report_applies_the_tie_with_other_reads(self):
        self.assertFalse(counts(row(rr(at=200)), others=[(200, "CHANGES")]))
        self.assertTrue(counts(row(rr(at=300)), others=[(299, "CHANGES")]))
        self.assertTrue(counts(row(rr(verdict="CHANGES", at=200)), others=[(200, "APPROVE")]))      # CHANGES wins the tie: the record is the deciding read
        self.assertFalse(counts(row(rr(verdict="CHANGES", at=100)), others=[(200, "APPROVE")]))      # a later APPROVE decides, not the record

    # Jarvis 02:42 ruling (a): a Keeper-state CHANGES on the final head (same sha8) blocks a record APPROVE whatever its `at` (the gate patch's rank-0 rule); keeper_changes = True means "a Keeper CHANGES on the row's head exists"
    def test_RULING_a_keeper_changes_blocks_a_record_approve_whatever_the_at(self):
        for at in (1, 500, 999):
            self.assertFalse(counts(row(rr(at=at)), keeper_changes=True), at)
        self.assertIn("Keeper CHANGES", c.report(row(rr()), now=1000, keeper_changes=True)[3])

    def test_RULING_no_keeper_changes_is_unchanged(self):
        self.assertTrue(counts(row(rr()), keeper_changes=False)); self.assertTrue(counts(row(rr())))

    def test_RULING_a_keeper_changes_does_not_make_a_record_changes_stop_counting_as_itself(self):
        self.assertTrue(counts(row(rr(verdict="CHANGES")), keeper_changes=True))

    def test_RULING_a_keeper_changes_blocks_only_on_the_rows_head(self):
        self.assertEqual(c.keeper_changes_on_head({"reads": {"by_cid": {"5": [[7, "aaaaaaaa", "CHANGES"], [7, "bbbbbbbb", "APPROVE"]]}}}, 7, "aaaaaaaa"), True)
        self.assertFalse(c.keeper_changes_on_head({"reads": {"by_cid": {"5": [[7, "bbbbbbbb", "CHANGES"], [8, "aaaaaaaa", "CHANGES"], [7, "aaaaaaaa", "APPROVE"]]}}}, 7, "aaaaaaaa"))
        self.assertFalse(c.keeper_changes_on_head(None, 7, "aaaaaaaa"))


if __name__ == "__main__":
    unittest.main()
