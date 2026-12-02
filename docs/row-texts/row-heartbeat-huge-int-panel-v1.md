**Bug (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1946): the shared parse_int turns an int literal over 20 digits into a `_Huge` marker object in EVERY field of a beat line, so panel.pipeline_rows gives a last_result that json.dumps cannot serialise (found by the post-merge read of PR #725); and test_g11_heartbeat_jobs.py:600 is a tautology.**

## Scope in and out

In: engine/bifrost/heartbeat.py (`_parse_int`/`_Huge` ~:84-90 and where `_usable` reads the marker), engine/bifrost/panel.py only if the cure is there, engine/tests/test_g11_heartbeat_panel_huge.py (NEW file), and ONE existing test line (AP5: test_g11_heartbeat_jobs.py:600, needs Wanda's WO id on exact text).
Facts (read on origin/main 764736f0 + the READ record on PR #725, run on head 3a10f2c6; the cure NOT run): a beat {"job":"feed_events","ts":<now-5>,"result":9999999999999999999999999}: on the old main panel.pipeline_rows gave last_result = that int; now it is a `_Huge` object and json.dumps(row) raises TypeError. check/tick/heartbeat_check are unchanged. panel.pipeline_page has no product caller in the repo (tests only).
Rule: a >20-digit int is a marker ONLY for the field that decides life (ts); in every other field the value stays out of the result or is plain data that serialises. Out: the speed of _scan (1.75x on a good 64 MB file, measured: Open question 2); the faster depth scan (row 1949).

## Numbered points

| AP1 | a good beat with a 25-digit int in result gives a panel row whose last_result is JSON-serialisable and equal to main's (the int, or a stated 'not checked'), json.dumps(row) does not raise | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_25_digit_result_keeps_the_panel_row_serialisable |
| AP2 | a 4301-digit int in result gives a serialisable row (never a _Huge object) and no traceback | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_4301_digit_result_never_leaks_the_marker |
| AP3 | a >20-digit ts is still refused: heartbeat_check says NOT CHECKED rc 2 and every panel row is not checked (AP1 of row 1946 unchanged) | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_huge_ts_still_fails_closed |
| AP4 | check, tick and heartbeat_check give the same output as before for a >20-digit int in another field (differential on 100 random good files: 0 differences) | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_other_field_huge_int_differential_is_clean |
| AP5 | the tautology test_g11_heartbeat_jobs.py:600 (`sorted(keys) == [...][:0] or sorted(keys)`) is replaced by the real assert (the same keys as :599 expects, once) | 1 line changed | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::TickBounds::test_the_scoped_send_dedupes_per_dubai_day_at_the_20_00_utc_boundary |

## Words

None. No user-facing text changes (a panel cell that cannot be shown reuses the existing 'not checked' text).

## Source of truth

engine/bifrost/heartbeat.py (_parse_int, _Huge, _usable; line numbers to be re-read on main), engine/bifrost/panel.py (pipeline_rows, last_result), the READ record of PR #725 (finding 1, the repro), engine/tests/test_g11_heartbeat_jobs.py:599-601.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). Reader and panel text files and tests only; no write path.

## Open questions

1. The cure: the marker only for ts (the reader drops or plain-ints a huge int elsewhere), or the panel shows only a str result. Owner: Jarvis; default: the reader keeps the marker for ts only and returns the plain int for other fields, because that matches the old main for a good file. Default (proposed, Alan to confirm): reader-side cure; the panel is untouched.
2. The 1.75x slower read of a good 64 MB file (1.98 s to 3.50 s) from the parse_int callback and the byte-budget wrapper. Owner: Jarvis; default: accept (far under the 120 s timeout), not in this row. Default (proposed, Alan to confirm): accept.
3. AP5 edits an existing test line. Owner: Wanda; default: no edit until she gives a WO id on the exact text; the builder cites it and STOPS on AP5 without it. Default (proposed, Alan to confirm): hold AP5 for the WO id.

## Definition of done

DoD-1 | AP1 | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_25_digit_result_keeps_the_panel_row_serialisable
DoD-2 | AP2 | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_4301_digit_result_never_leaks_the_marker
DoD-3 | AP3 | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_huge_ts_still_fails_closed
DoD-4 | AP4 | engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_other_field_huge_int_differential_is_clean
DoD-5 | AP5 | engine/tests/test_g11_heartbeat_jobs.py::TickBounds::test_the_scoped_send_dedupes_per_dubai_day_at_the_20_00_utc_boundary

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one reader fix, one new test file, one test line under a WO id
Risk: data
Test cases:
1. a good beat with a 25-digit int in result gives a panel row whose last_result is JSON-serialisable and equal t | test: engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_25_digit_result_keeps_the_panel_row_serialisable
2. a 4301-digit int in result gives a serialisable row (never a _Huge object) and no traceback | test: engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_4301_digit_result_never_leaks_the_marker
3. a >20-digit ts is still refused | test: engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_a_huge_ts_still_fails_closed
4. check, tick and heartbeat_check give the same output as before for a >20-digit int in another field (different | test: engine/tests/test_g11_heartbeat_panel_huge.py::PanelHuge::test_other_field_huge_int_differential_is_clean
5. the tautology line is replaced by the real assert | test: engine/tests/test_g11_heartbeat_jobs.py::TickBounds::test_the_scoped_send_dedupes_per_dubai_day_at_the_20_00_utc_boundary
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
