"""Row 2145: entry_check reads the head of the row's own branch through an INJECTED reader (head_reader(ticket, facts) -> 40-hex sha or None).
Seam: entry_check(f, head_reader=None); the fact `branch` (the declared branch of a stage 1 row) switches the branch-head check on. No `branch` = unchanged. Branch declared and no reader / None / raise / bad sha = NOT CHECKED for that row only."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import entry_check as e, head_source as hs  # noqa: E402
from tests.test_w5_1b_entry_check import facts, why, HEAD  # noqa: E402

BH = "b" * 40


def row(t="1712", **more):
    return facts(ticket=t, queue_top=t, branch="row-%s" % t, **more)


class Rd:
    def __init__(self, ans=BH):
        self.ans, self.calls = ans, []

    def __call__(self, ticket, f=None):
        self.calls.append(str(ticket))
        if isinstance(self.ans, Exception):
            raise self.ans
        return self.ans(ticket) if callable(self.ans) else self.ans


class Ap(unittest.TestCase):
    def test_entry_check_uses_the_branch_head(self):      # AP1
        r = Rd()
        got = e.entry_check(row(), head_reader=r)
        self.assertEqual((got["result"], got["failing"], got["head"], r.calls), ("pass", [], BH, ["1712"]))
        self.assertEqual(e.build_event(got)["head"], BH)

    def test_entry_check_without_a_reader_is_not_checked(self):      # AP2
        got = e.entry_check(row())
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(len(why(got, "branch_head")), 1)
        self.assertTrue(why(got, "branch_head")[0].startswith(e.NC))
        self.assertNotEqual(got["head"], BH)

    def test_entry_check_unreadable_head_is_not_checked_with_reason(self):      # AP3
        got = e.entry_check(row(), head_reader=Rd(None))
        self.assertEqual(got["result"], "fail")
        self.assertEqual(len(why(got, "branch_head")), 1)
        self.assertTrue(why(got, "branch_head")[0].startswith(e.NC))
        self.assertEqual([x["check"] for x in got["failing"]], ["branch_head"])

    def test_entry_check_missing_branch_is_not_checked(self):      # AP4
        def runner(repo, branch):
            return {"status": "failed", "detail": {}}
        got = e.entry_check(row("2145"), head_reader=hs.as_head_reader(runner, "insyncalan/bifrost-2.0"))
        self.assertEqual(got["result"], "fail")
        self.assertEqual(len(why(got, "branch_head")), 1)
        self.assertIn("row-2145", why(got, "branch_head")[0])

    def test_entry_check_head_reader_writes_nothing(self):      # AP5
        with open(e.__file__) as fh:      # no KV writer, no ledger write, no file write in the check
            src = fh.read()
        for w in ("kv_ledger", ".move(", "submit(", "write_text", ".write("):
            self.assertNotIn(w, src, w)
        ops = []

        def runner(repo, branch):
            ops.append(branch)
            return {"status": "done", "detail": {"sha": BH}}
        before = row()
        snap = repr(before)
        got = e.entry_check(before, head_reader=hs.as_head_reader(runner, "r"))
        self.assertEqual((got["result"], got["head"], ops, repr(before)), ("pass", BH, ["row-1712"], snap))


class Hostile(unittest.TestCase):
    def bad(self, ans):
        got = e.entry_check(row(), head_reader=Rd(ans))
        self.assertEqual(got["result"], "fail")
        self.assertEqual(len(why(got, "branch_head")), 1)
        self.assertNotEqual(got["head"], ans)

    def test_raising_reader(self):
        self.bad(RuntimeError("boom"))

    def test_non_hex_short_upper_empty_and_wrong_type(self):
        for a in ("z" * 40, "b" * 39, "b" * 41, "B" * 40, "", "  ", 123, ["b" * 40], {"sha": BH}, True):
            self.bad(a)

    def test_sha_of_another_row_is_refused(self):
        r = Rd(lambda t: BH if t == "999" else None)
        self.assertEqual(e.entry_check(row("1712"), head_reader=r)["result"], "fail")
        self.assertEqual(e.entry_check(row("999"), head_reader=r)["result"], "pass")

    def test_trailing_newline_sha_is_refused(self):
        self.bad(BH + "\n")

    def test_30_rows_one_failing_only_that_one(self):
        r = Rd(lambda t: None if t == "1715" else BH)
        got = {str(t): e.entry_check(row(str(t)), head_reader=r) for t in range(1700, 1730)}
        self.assertEqual([t for t, g in got.items() if g["result"] == "fail"], ["1715"])
        self.assertEqual(len(r.calls), 30)

    def test_reader_only_for_rows_with_a_branch(self):
        r = Rd()
        got = e.entry_check(facts(), head_reader=r)
        self.assertEqual((got["result"], got["head"], r.calls), ("pass", HEAD, []))
        for b in (None, ""):
            e.entry_check(facts(branch=b), head_reader=r)
        self.assertEqual(r.calls, [])

    def test_no_branch_result_is_identical_with_or_without_a_reader(self):
        r = Rd()
        self.assertEqual(e.entry_check(facts()), e.entry_check(facts(), head_reader=r))
        self.assertNotIn("branch_head", e.entry_check(facts()))

    def test_queue_rows_ahead_are_never_read(self):
        r = Rd()
        rows = [row("1418"), row("1712")]
        got = e.entry_check(row("1712", queue_rows=rows), head_reader=r)
        self.assertEqual(r.calls, ["1712"])
        self.assertEqual(got["skipped"], [])

    def test_failing_row_for_other_gates_still_reads_once(self):
        r = Rd()
        got = e.entry_check(row(stamp="stale"), head_reader=r)
        self.assertEqual(([x["check"] for x in got["failing"]], r.calls), (["review_stamp"], ["1712"]))


if __name__ == "__main__":
    unittest.main()


class BranchFact(unittest.TestCase):
    """The branch fact must be a non-blank str; only None / an absent key = row without branch."""

    def refused(self, b):
        r = Rd()
        got = e.entry_check(facts(ticket="1712", queue_top="1712", branch=b), head_reader=r)
        self.assertEqual((got["result"], got["reason"], r.calls), ("fail", "blocked", []), repr(b))
        self.assertEqual(len(why(got, "branch_head")), 1, repr(b))
        self.assertTrue(why(got, "branch_head")[0].startswith(e.NC), repr(b))
        self.assertNotEqual(got["head"], BH, repr(b))
        self.assertEqual(r.calls, [], repr(b))

    def test_a_non_string_branch_is_not_checked_and_never_read(self):
        for b in (5, ["x"], {"a": 1}, True, False, 0, b"row-1", 1.5):
            self.refused(b)

    def test_a_blank_branch_is_not_checked_and_never_read(self):
        for b in ("", " ", "\t", "\n", "\t\n"):
            self.refused(b)

    def test_none_or_absent_branch_stays_a_row_without_branch(self):
        r = Rd()
        f = facts()
        f.pop("branch", None)
        for g in (f, facts(branch=None)):
            got = e.entry_check(g, head_reader=r)
            self.assertEqual((got["result"], got["head"], why(got, "branch_head")), ("pass", HEAD, []))
            self.assertNotIn("branch_head", got)
        self.assertEqual(r.calls, [])

    def test_a_non_blank_string_branch_is_still_read(self):
        r = Rd()
        self.assertEqual(e.entry_check(row(), head_reader=r)["head"], BH)
        self.assertEqual(r.calls, ["1712"])

    def test_a_bad_branch_on_a_queue_row_ahead_is_never_read_or_checked(self):
        r = Rd()
        ahead = facts(ticket="1700", queue_top=None, branch=5)
        self.assertEqual(why(e.entry_check(ahead, _queue_gate=False, head_reader=r), "branch_head"), [])
        self.assertEqual(r.calls, [])
        got = e.entry_check(facts(ticket="1712", queue_rows=[ahead, facts(ticket="1712", queue_top=None)]), head_reader=r)
        self.assertEqual((r.calls, why(got, "branch_head")), ([], []))
