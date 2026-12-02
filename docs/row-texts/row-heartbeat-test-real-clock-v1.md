**Bug (Bifrost 2.0, Pipeline, release 2.0, G11, follow-up of Row 1943): test_g11_heartbeat_hardening.Hardening.test_tool_exits_2_not_checked_for_a_bad_file fails in a long full run because its fixture beats are stamped from `NOW = int(time.time())` taken at module import, while the tool under test reads the real clock: after about 2 minutes the beats are older than the 120 s limit and the tool says a job is missing (found in 2 loaded full runs on 02-12 and in Parker's 3554 run).**

## Scope in and out

In: engine/tests/test_g11_heartbeat_clock.py (NEW file) and ONE existing test edited in engine/tests/test_g11_heartbeat_hardening.py (AP3: two lines, needs Wanda's WO id on the exact text). No product file.
Facts (read on origin/main b971a0e, 02-12; the failing run was seen 3 times, the cure NOT run): `NOW = int(time.time())` is at module level (:22); `GOOD`, `line()` and the beats of the test use `NOW - 5` (:23-26); the test calls the tool as a real subprocess (`self.tool()`), which reads the real clock; the full discover form reaches this test 2 to 9 minutes after the import (the failing text: `expected 'heartbeat_check missing=0 never_seen=0' got 'feed_events ... no heartbeat for 135 s (limit 120 s)'`, 140 s in another run); run alone the file passes (10 of 10). The two good-file lines that fail are the ones after the hostile cases: `self.put("".join(line(j, NOW - 5) for j in heartbeat.JOBS))` and `self.put("".join(line(j, NOW - 5 if j != "feed_events" else NOW - 5000) for j in heartbeat.JOBS))`.
Rule: a test that runs a tool against the REAL clock stamps its fixtures from the real clock at the moment it writes them. Out: the product code; the tool's limit of 120 s; the other tests of the file that use NOW with an INJECTED clock (those are fine).

## Numbered points

| AP1 | the tool test no longer depends on how long ago the test module was imported: a good file written with beats 5 s old AT TEST TIME gives exit 0 'heartbeat_check missing=0 never_seen=0' even when the module-level NOW is 10 minutes old (the new test patches the module NOW to time.time() - 600 and runs the existing check logic through the tool) | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_a_good_file_passes_when_the_module_clock_is_ten_minutes_old |
| AP2 | the boundary through the real tool: every beat 119 s old at test time = exit 0, every beat 121 s old = exit 1 for the job (limit 120 s), so the 135 s of the failing run is a real miss and not a flake of the tool | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_120_second_limit_is_exact_through_the_tool |
| AP3 | the existing test test_tool_exits_2_not_checked_for_a_bad_file computes its two good-file timestamps from time.time() at the moment it writes them (2 lines), and nothing else in it changes: the 7 hostile cases still give exit 2 and the one NOT CHECKED line | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_hostile_cases_of_the_old_test_still_give_exit_2 |
| AP4 | no other test of the file reads the module NOW against the real clock through a subprocess (a scan of the file for self.tool( calls: exactly one test, the one fixed) | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_only_one_test_runs_the_tool_against_the_module_clock |
| AP5 | honesty: no test deleted, no new skip, assert count not lower; the file's other tests are green unedited | see the test | no layout | no layout | tests | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_honesty_the_other_tests_are_unedited |

## Words

None. No user-facing text changes.

## Source of truth

engine/tests/test_g11_heartbeat_hardening.py:22-26 (NOW, GOOD, line) and the test at ~:158-174, tools/heartbeat_check.py (reads the real clock), engine/bifrost/heartbeat.py (the 120 s limit via JOBS), the failing runs of 02-12 (my 5 parallel discover runs, Parker's 3554-test run, the reader of PR #742).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). A test file only; no product code.

## Open questions

1. Cure: stamp the two lines from time.time() at write time (proposed) or give the tool an injected clock flag. Owner: Jarvis; default: stamp at write time (no product change). Default (proposed, Alan to confirm): stamp at write time.
2. The edit of two existing lines (AP3). Owner: Wanda; default: no edit until she gives a WO id on the exact text; the builder cites it and STOPS on AP3 without it (the other APs are a new file). Default (proposed, Alan to confirm): hold AP3 for the WO id.
3. Other tests with the same pattern (a module-level real-clock constant read by a subprocess): AP4 scans only this file; a repo-wide scan is a separate row if any is found. Owner: Hawkeye; default: this file only. Default (proposed, Alan to confirm): this file only.

## Definition of done

DoD-1 | AP1 | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_a_good_file_passes_when_the_module_clock_is_ten_minutes_old
DoD-2 | AP2 | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_120_second_limit_is_exact_through_the_tool
DoD-3 | AP3 | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_hostile_cases_of_the_old_test_still_give_exit_2
DoD-4 | AP4 | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_only_one_test_runs_the_tool_against_the_module_clock
DoD-5 | AP5 | engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_honesty_the_other_tests_are_unedited

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one new test file and two edited lines of one existing test
Risk: none
Reason for the risk word: test files only; no product code, no write path.
Test cases:
1. the tool test no longer depends on how long ago the test module was imported | test: engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_a_good_file_passes_when_the_module_clock_is_ten_minutes_old
2. the boundary through the real tool | test: engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_120_second_limit_is_exact_through_the_tool
3. the existing test test_tool_exits_2_not_checked_for_a_bad_file computes its two good-file timestamps from time | test: engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_the_hostile_cases_of_the_old_test_still_give_exit_2
4. no other test of the file reads the module NOW against the real clock through a subprocess (a scan of the file | test: engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_only_one_test_runs_the_tool_against_the_module_clock
5. honesty | test: engine/tests/test_g11_heartbeat_clock.py::FreshClock::test_honesty_the_other_tests_are_unedited
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
