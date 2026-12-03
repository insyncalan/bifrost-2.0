"""Row 2100 (G11, follow-on of Row 1879 AP8): the cut rule needs 2 days of dual run with 0 differences (was 7 and 3). stage_events.cut_ready_report defaults: days=2, window=2."""
import datetime
import inspect
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bifrost import stage_events as se  # noqa: E402

START = int(datetime.datetime(2026, 12, 1, 21, 0, tzinfo=se.DUBAI).timestamp())      # the dual run starts on 01-12, 21:00 Dubai


def run(first, last, **over):
    """-> {dd-mm-YYYY: 0} from `first` to `last` (day numbers of December 2026), then `over` on top."""
    d = {"%02d-12-2026" % n: 0 for n in range(first, last + 1)}
    d.update(over)
    return d


class Defaults(unittest.TestCase):
    def test_the_defaults_are_named_2_days_and_2_window(self):
        p = inspect.signature(se.cut_ready_report).parameters
        self.assertEqual((p["days"].default, p["window"].default), (2, 2))


class TwoDays(unittest.TestCase):
    def test_two_days_at_zero_is_ready_and_one_day_is_not(self):
        self.assertEqual(se.cut_ready_report(run(1, 3), "03-12-2026", START), (True, "2 days of dual write, the last 2 at 0 differences"))
        ok, why = se.cut_ready_report(run(1, 2), "02-12-2026", START)
        self.assertFalse(ok)
        self.assertIn("2 days are needed, 1 passed", why)

    def test_a_difference_inside_the_two_days_or_today_blocks(self):
        for day in ("02-12-2026", "03-12-2026"):
            ok, why = se.cut_ready_report(run(1, 3, **{day: 1}), "03-12-2026", START)
            self.assertEqual((ok, why), (False, "1 difference(s) on %s" % day))

    def test_a_difference_on_day_3_back_is_ignored(self):
        ok, why = se.cut_ready_report(run(1, 5, **{"02-12-2026": 4}), "05-12-2026", START)
        self.assertTrue(ok, why)

    def test_a_missing_result_is_not_checked_and_never_raises(self):
        d = run(1, 3)
        del d["01-12-2026"]                                                    # the start day itself has no result
        self.assertEqual(se.cut_ready_report(d, "03-12-2026", START), (False, "no result for 01-12-2026: not checked"))

    def test_the_compare_report_uses_the_two_days(self):
        r = se.compare_report([], [], "03-12-2026", {"start": START, "daily": run(1, 2)}, now=START + 2 * 86400)
        self.assertTrue(r["cut_ready"], r["cut_why"])
        self.assertEqual(r["cut_why"], "2 days of dual write, the last 2 at 0 differences")


if __name__ == "__main__":
    unittest.main()
