"""Row 2046 part B3 (tests only): the apply gate is re-checked under the lock, the 3 clean dry runs are tied to the plan, a failed run breaks the streak, rows that are not objects are NOT CHECKED, file paths are normalised for the clash rule, depends_on is a whole number. Helpers are in test_g11_plan_tick.py."""
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, REFUSED_APPLY, SUMMARY, hint, row, tool  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


class RaceUnderLock(Base):
    def apply_with_hook(self, after_first):
        """apply with 3 clean legacy lines; after_first() runs once, right after the first gate check passed"""
        real = tool().clean_dry_runs
        calls = []

        def hooked(*a, **k):
            r = real(*a, **k)
            calls.append(r)
            if len(calls) == 1:
                after_first()
            return r
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": "x"})] * 3)
        with mock.patch.object(tool(), "clean_dry_runs", hooked):
            res = self.run_tool({"10": row(1)}, {"10": hint()}, apply=True)
        self.assertTrue(calls and calls[0], "the first check must have passed")
        return res

    def test_stop_file_created_after_the_first_check_stops_the_run(self):
        code, out, g, b = self.apply_with_hook(lambda: open(self.stop_path(), "w").close())
        self.assertEqual(g.calls, [])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log_entries()[-1]["mode"], "stopped")

    def test_streak_broken_after_the_first_check_refuses_the_run(self):
        def late_line():
            with open(self.log_path(), "a") as f:
                f.write(json.dumps({"ts": "t", "mode": "apply", "rc": 0, "summary": "x"}) + "\n")
        code, out, g, b = self.apply_with_hook(late_line)
        self.assertEqual(g.calls, [])
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))


class CleanRunsTiedToPlan(Base):
    ROWS = {"10": row(1), "20": row(0)}

    def dry3(self, plan):
        for _ in range(3):
            code, out, g, b = self.run_tool(self.ROWS, plan)
            self.assertEqual(code, 0, out)

    def test_dry_log_line_records_the_plan_sha256(self):
        plan = {"10": hint(), "20": hint()}
        self.run_tool(self.ROWS, plan)
        with open(self.plan, "rb") as f:
            want = hashlib.sha256(f.read()).hexdigest()
        self.assertTrue(self.log_entries()[-1]["summary"].endswith(" plan=" + want))

    def test_three_dry_runs_of_the_same_plan_allow_apply(self):
        plan = {"10": hint(), "20": hint()}
        self.dry3(plan)
        code, out, g, b = self.run_tool(self.ROWS, plan, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(c["key"] for c in g.calls), ["10", "20"])

    def test_apply_refused_when_the_plan_changed_after_the_dry_runs(self):
        self.dry3({"10": hint(), "20": hint()})
        code, out, g, b = self.run_tool(self.ROWS, {"10": hint(), "20": hint(["10"])}, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))
        self.assertEqual(g.calls, [])

    def test_apply_refused_when_only_two_of_the_three_runs_had_this_plan(self):
        self.dry3({"10": hint(), "20": hint()})
        self.run_tool(self.ROWS, {"10": hint(), "20": hint(["10"])})      # a 4th dry run, other plan
        self.run_tool(self.ROWS, {"10": hint(), "20": hint()})
        code, out, g, b = self.run_tool(self.ROWS, {"10": hint(), "20": hint()}, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))      # last 3 runs: plan A, plan B, plan A: not 3 of one plan
        self.assertEqual(g.calls, [])

    def test_a_dry_run_with_a_refused_plan_breaks_the_streak(self):
        plan = {"10": hint(), "20": hint()}
        self.dry3(plan)
        with open(self.plan, "w") as f:
            f.write("not json")
        code, out, g, b = self.run_tool(self.ROWS, None)
        self.assertEqual(code, 2)
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"]), ("dry", 2))
        code, out, g, b = self.run_tool(self.ROWS, plan, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))
        self.assertEqual(g.calls, [])

    def test_a_dry_run_whose_kv_cannot_be_opened_breaks_the_streak(self):
        plan = {"10": hint(), "20": hint()}
        self.dry3(plan)
        self.put_plan(plan)

        def boom(cmd):
            raise kv_ledger.NotChecked("NOT CHECKED: kv down")
        out = []
        with mock.patch.object(kv_ledger, "open_live", boom):
            code = tool().main(["--state-dir", self.sd, "--plan", self.plan], ledger=None, now=__import__("test_g11_plan_tick").NOW, out=out.append)
        self.assertEqual(code, 2)
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"]), ("dry", 2))
        code, out, g, b = self.run_tool(self.ROWS, plan, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))


class NonDictRows(Base):
    def test_a_row_that_is_not_an_object_is_one_not_checked_line_and_counts_in_rows(self):
        rows = {"10": row(1), "20": "text", "30": ["x"], "40": None, "50": 7}
        code, out, g, b = self.run_tool(rows, {t: hint() for t in rows})
        self.assertEqual(code, 2)
        for t in ("20", "30", "40", "50"):
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket %s: " % t)]), 1, (t, out))
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "5", "1", "0", "4"))


class NoPOrBadPPinned(Base):
    """Ticket 2046 AP5 is 'a row that cannot be read'; AP6 is 'ordered by p (P0 first)'; kv_pickup_plan.p_key says missing or malformed p -> after P3. So no p or P9 is ranked last, exit 0 (pinned, not changed)."""

    def test_no_p_and_p9_rank_last_without_a_not_checked_line(self):
        rows = {"10": row(1, "P9"), "20": row(1, "P3"), "30": row(1, "P0")}
        rows["40"] = row(1)
        del rows["40"]["p"]
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": "x"})] * 3)
        code, out, g, b = self.run_tool(rows, {t: hint() for t in rows}, apply=True)
        self.assertEqual(code, 0, out)
        r = {c["key"]: c["new"]["rank"] for c in g.calls}
        self.assertEqual(sorted(r, key=r.get), ["30", "20", "10", "40"])
        self.assertEqual([x for x in out if "NOT CHECKED" in x], [])


class FileClash(Base):
    def groups(self, fa, fb):
        rows = {"10": row(1), "20": row(1)}
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": "x"})] * 3)
        code, out, g, b = self.run_tool(rows, {"10": hint([], [fa]), "20": hint([], [fb])}, apply=True)
        self.assertEqual(code, 0, out)
        w = {c["key"]: c["new"] for c in g.calls}
        return w["10"]["parallel_group"], w["20"]["parallel_group"]

    def test_spellings_of_one_path_clash(self):
        for a, b in (("a/b.py", "./a/b.py"), ("a/b.py", "a//b.py"), ("a/b.py", "a/b.py/"), ("a/b.py", "././a///b.py//"), ("/a/b.py", "/a//b.py")):
            self.setUp()
            ga, gb = self.groups(a, b)
            self.assertNotEqual(ga, gb, (a, b))

    def test_different_paths_do_not_clash(self):
        self.assertEqual(self.groups("a/b.py", "a/c.py"), (1, 1))
        self.setUp()
        self.assertEqual(self.groups("a/b.py", "/a/b.py"), (1, 1))      # absolute is another path


class DependsOnWholeNumber(Base):
    def test_ticket_text_must_be_digits_only(self):
        for bad in ("12x", "12\n", " 12", "12 ", "x12", "1\n2", "１２", "-12", "+12", "1.2", ""):
            rows = {"10": row(1), "12": row(1)}
            code, out, g, b = self.run_tool(rows, {"10": hint([bad]), "12": hint()})
            self.assertEqual(code, 2, (bad, out))
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")]), 1, (bad, out))
            self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "1"), bad)

    def reason_lines(self, plan, rows):
        code, out, g, b = self.run_tool(rows, plan)
        return code, [x for x in out if "NOT CHECKED" in x], out

    def test_bad_ticket_text_gets_the_ticket_number_reason_not_another_one(self):
        # every other id in the data is fine, so only the ticket check can name this reason; a weaker regex lets the text through to the "not in the ledger" reason
        for bad in ("12\n", "12x", "12 junk", "１２", "٣"):
            rows = {"10": row(1), "12": row(1)}
            code, lines, out = self.reason_lines({"10": hint([bad]), "12": hint()}, rows)
            self.assertEqual(code, 2, (bad, out))
            self.assertEqual(len(lines), 1, (bad, out))
            self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 10: "), (bad, lines))
            self.assertTrue(lines[0].endswith("not a ticket number"), (bad, lines))

    def test_a_row_that_depends_on_itself_is_refused_with_that_reason(self):
        rows = {"10": row(1), "20": row(1)}
        code, lines, out = self.reason_lines({"10": hint(["10"]), "20": hint()}, rows)
        self.assertEqual(code, 2, out)
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 10: "), lines)
        self.assertTrue(lines[0].endswith("cannot depend on itself"), lines)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "1"))

    def test_a_whole_number_is_accepted(self):
        rows = {"10": row(1), "12": row(1)}
        code, out, g, b = self.run_tool(rows, {"10": hint(["12"]), "12": hint()})
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
