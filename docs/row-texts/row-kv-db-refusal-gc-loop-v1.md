**Bug (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1950): the full discover form of the engine tests has one failure, test_kv_db_refusal Cli.test_cutover_refuses_kv_with_db, because an unclosed event loop from ANOTHER test is garbage-collected while this test has stderr redirected, and its ResourceWarning lands in the one-line stderr assertion (found by the builder and the readers of PR #734; the same failure is on main).**

## Scope in and out

In: engine/tests (the ONE test file that leaves the loop open, to be NAMED by a measured run), engine/tests/test_g11_kv_db_refusal_gc.py (NEW file), and possibly ONE existing test line (AP2 or AP3, needs Wanda's WO id on the exact text).
Facts (reported by the PR #734 builder on main ed1d56c, 3373 tests; NOT re-run here): the full discover form `python3 -m unittest discover -s tests -t tests` from engine/ gives 1 failure on main and on the #734 branch: engine/tests/test_kv_db_refusal.py Cli.test_cutover_refuses_kv_with_db (the assertions at :63-64 compare stderr to exactly one line LINE); the test passes alone; engine/run_tests.py (the CI runner) passes (rc 0), so CI does not show it. The cause named by the builder: a garbage-collected unclosed asyncio loop from some other test writes its ResourceWarning to sys.stderr while the test has contextlib.redirect_stderr(err) active (:61).
Rule: a test's stderr assertion must not depend on when another test's garbage is collected. Cure order: (1) find the leaking test and close its loop; (2) only if that is not enough, make the assertion robust by one gc.collect() before the redirect.
Out: product code; the unclosed FILES of the intake tests (row 1950 says they fail no test); the CI runner (run_tests.py).

## Numbered points

| AP1 | the full discover form (python3 -m unittest discover -s tests -t tests, from engine/) runs test_kv_db_refusal Cli.test_cutover_refuses_kv_with_db green: 0 failures in 5 consecutive full runs | see the test | no layout | no layout | tests | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_full_discover_form_has_no_kv_db_refusal_failure |
| AP2 | the test that leaves an unclosed event loop is named (a run with -X dev / tracemalloc prints the file and line that opened it) and that loop is closed by its own test (addCleanup), with no change to product code | see the test | no layout | no layout | tests | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_named_test_closes_its_event_loop |
| AP3 | a stray ResourceWarning from a garbage-collected object never lands inside the one-line stderr assertion of test_kv_db_refusal: the assertion stays exactly one line (the expected text is unchanged) | see the test | no layout | no layout | tests | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_kv_db_refusal_stderr_is_exactly_the_one_line_after_a_forced_gc |
| AP4 | no new skip, no deleted test, assert count not lower (honesty_check passes) | see the test | no layout | no layout | tests | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_honesty_check_passes_on_the_branch |
| AP5 | the discover glob of the intake tests (python3 -m unittest discover -s tests -t tests -p 'test_g11_feed_intake*.py') still passes after the change (no regression of row 1950) | see the test | no layout | no layout | tests | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_intake_glob_still_passes |

## Words

None. No product text changes.

## Source of truth

engine/tests/test_kv_db_refusal.py (:53-65, class Cli, the stderr assertion), PR #734 and its builder's comment (the failure on main ed1d56c), the full discover run, engine/run_tests.py (the CI runner).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). Test files only; no product code, no write path.

## Open questions

1. WHICH test leaves the loop open: not known (not measured here). Owner: Jarvis; default: the builder finds it with -X dev / tracemalloc and names it in the PR body before any edit. Default (proposed, Alan to confirm): measure first.
2. Whether to edit an existing test (close the leaking loop there, or add gc.collect() before the redirect in test_kv_db_refusal). Owner: Wanda; default: no edit until she gives a WO id on the exact text; the builder STOPS on the edit without it, and keeps the new test file. Default (proposed, Alan to confirm): hold the edit for the WO id.
3. Should CI run the full discover form (it does not today; run_tests.py is the CI runner and is green). Owner: Jarvis; default: out of scope here; note only. Default (proposed, Alan to confirm): out of scope.

## Definition of done

DoD-1 | AP1 | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_full_discover_form_has_no_kv_db_refusal_failure
DoD-2 | AP2 | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_named_test_closes_its_event_loop
DoD-3 | AP3 | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_kv_db_refusal_stderr_is_exactly_the_one_line_after_a_forced_gc
DoD-4 | AP4 | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_honesty_check_passes_on_the_branch
DoD-5 | AP5 | engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_intake_glob_still_passes

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one found leak, one new test file, at most one existing test line under a WO id
Risk: none
Reason for the risk word: test files only; no product code and no write path change.
Test cases:
1. the full discover form (python3 -m unittest discover -s tests -t tests, from engine/) runs test_kv_db_refusal  | test: engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_full_discover_form_has_no_kv_db_refusal_failure
2. the test that leaves an unclosed event loop is named (a run with -X dev / tracemalloc prints the file and line | test: engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_named_test_closes_its_event_loop
3. a stray ResourceWarning from a garbage-collected object never lands inside the one-line stderr assertion of te | test: engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_kv_db_refusal_stderr_is_exactly_the_one_line_after_a_forced_gc
4. no new skip, no deleted test, assert count not lower (honesty_check passes) | test: engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_honesty_check_passes_on_the_branch
5. the intake glob still passes after the change | test: engine/tests/test_g11_kv_db_refusal_gc.py::GcLoop::test_the_intake_glob_still_passes
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
