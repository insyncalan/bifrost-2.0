"""Row 2071 (AP1-AP7): the tools regexes end with \\Z, so a value + a trailing newline is refused. Pure regex / function calls, no I/O."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import ci_scan  # noqa: E402
import exit_tick  # noqa: E402
import exit_tick_run  # noqa: E402
import keeper_off  # noqa: E402
import merge_failed_tick  # noqa: E402
import shadow_report  # noqa: E402
import stage_renumber  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
SUMMARY = "exit_tick tickets=3 checked=2 jobs=1 written=1 not_checked=-"
FIELD = "stage 2 -> 3"
EMAIL = "337745002+insyncalan@users.noreply.github.com"
DRY = "dry run: 1 moved, 2 already at 0, 0 not checked, 0 refused"
APPLIED = "applied: 1 moved, 2 already at 0, 0 not checked, 0 refused"
TS = "2026-12-03 10:00:05"


class _Env:
    def __init__(self, out):
        self.out = out

    def cutover_kv(self, args):
        return 0, self.out


class Sites(unittest.TestCase):
    # AP1 merge_failed_tick._HEX40
    def test_merge_failed_hex40_refuses_trailing_newline(self):
        self.assertIsNone(merge_failed_tick._HEX40.match(SHA + "\n"))
        row = {"pr": 7, "gh_state": {"pr": 7, "head_sha": SHA + "\n"}}
        self.assertIsNone(merge_failed_tick._recorded_head(row))

    def test_merge_failed_tick_hex40_still_accepts_the_valid_value(self):
        self.assertIsNotNone(merge_failed_tick._HEX40.match(SHA))
        self.assertIsNone(merge_failed_tick._HEX40.match(SHA[:-1]))

    # AP2 exit_tick.SHA40 (PR_URL and READY_ID, lines 46-47, NOT TOUCHED)
    def test_exit_tick_sha40_refuses_trailing_newline(self):
        self.assertIsNone(exit_tick.SHA40.match(SHA + "\n"))

    def test_exit_tick_sha40_still_accepts_the_valid_value(self):
        self.assertIsNotNone(exit_tick.SHA40.match(SHA))
        self.assertIsNone(exit_tick.SHA40.match("A" * 40))

    # AP3 stage_renumber._FIELD
    def test_stage_renumber_field_refuses_trailing_newline(self):
        self.assertIsNone(stage_renumber._FIELD.match(FIELD + "\n"))

    def test_stage_renumber_field_still_accepts_the_valid_value(self):
        self.assertEqual(stage_renumber._FIELD.match(FIELD).groups(), ("stage", "2", "3"))

    # AP4 keeper_off :119 (_d_kv) and :219 (_f_kv): the last line is taken, then matched
    def _kv(self, fn, out):
        c = {"rows": "r", "ts": 1, "expect": 3}
        return fn(_Env(out), c)

    def test_keeper_off_summary_lines_refuse_trailing_newline(self):
        import re
        real = re.match
        for fn, line, start in ((keeper_off._d_kv, DRY, "dry run"), (keeper_off._f_kv, APPLIED, "applied")):
            seen = []

            def spy(p, s, *a):
                seen.append(p)
                return real(p, s, *a)
            with mock.patch.object(keeper_off.re, "match", spy):
                self._kv(fn, line + "\n")
            pat = [p for p in seen if p.startswith(start)][0]
            self.assertIsNone(real(pat, line + "\n"), start)
            self.assertIsNotNone(real(pat, line), start)

    def test_keeper_off_dry_run_still_accepts_the_valid_value(self):
        r = self._kv(keeper_off._d_kv, DRY)
        self.assertEqual((r["status"], r["seen"]), ("ok", "exit 0, count 3 = expect 3"))
        self.assertEqual(self._kv(keeper_off._d_kv, DRY + "\n"), r)

    def test_keeper_off_applied_still_accepts_the_valid_value(self):
        r = self._kv(keeper_off._f_kv, APPLIED)
        self.assertEqual((r["status"], r["seen"]), ("ok", "exit 0, " + APPLIED))

    # AP5 exit_tick_run.SUMMARY
    def test_exit_tick_run_summary_refuses_trailing_newline(self):
        self.assertIsNone(exit_tick_run.SUMMARY.match(SUMMARY + "\n"))

    def test_exit_tick_run_summary_still_accepts_the_valid_value(self):
        self.assertEqual(exit_tick_run.SUMMARY.match(SUMMARY).groups(), ("3", "2", "1", "1", "-"))

    # AP6 ci_scan.NOREPLY (a GUARDED CI scanner)
    def test_ci_scan_noreply_refuses_trailing_newline(self):
        for e in (EMAIL, "noreply@github.com", "noreply@anthropic.com"):
            self.assertIsNone(ci_scan.NOREPLY.match(e + "\n"), e)

    def test_ci_scan_noreply_still_accepts_the_valid_value(self):
        for e in (EMAIL, "alice-b@users.noreply.github.com", "noreply@github.com", "noreply@anthropic.com"):
            self.assertIsNotNone(ci_scan.NOREPLY.match(e), e)
        self.assertIsNone(ci_scan.NOREPLY.match("a@example.com"))

    def test_ci_scan_noreply_allows_only_the_mergify_queue_committer(self):
        self.assertIsNotNone(ci_scan.NOREPLY.match("commit-signer@mergify.com"))
        self.assertIsNone(ci_scan.NOREPLY.match("commit-signer@mergify.com\n"))
        for e in ("other@mergify.com", "someone@example.com", "commit-signer@mergify.com.evil.io", "xcommit-signer@mergify.com"):
            self.assertIsNone(ci_scan.NOREPLY.match(e), e)

    def test_noreply_accepts_bot_login(self):
        self.assertIsNotNone(ci_scan.NOREPLY.match("37929162+mergify[bot]@users.noreply.github.com"))
        self.assertIsNotNone(ci_scan.NOREPLY.match("12345+someone@users.noreply.github.com"))
        for e in ("x[bot]@evil.com", "mergify[bot]@users.noreply.github.com.evil.com", "mergify[bot]@users.noreply.github.com\n"):
            self.assertIsNone(ci_scan.NOREPLY.match(e), e)

    # AP7 shadow_report.TS_RE
    def test_shadow_report_ts_refuses_trailing_newline(self):
        self.assertIsNone(shadow_report.TS_RE.match(TS + "\n"))

    def test_shadow_report_ts_still_accepts_the_valid_value(self):
        self.assertEqual(shadow_report.TS_RE.match(TS).group(1), TS)
        self.assertEqual(shadow_report.TS_RE.match(TS + " x=1").group(1), TS)


if __name__ == "__main__":
    unittest.main()
