**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1948): close the asyncio event loop that the test fake of the live ticket intake leaves open, with ONE added line in test_g11_feed_intake.py, so that the discover glob form passes every run and `-W error::ResourceWarning` stops failing 3 old tests on the fake's loop and sockets.**

## Scope in and out

In: engine/tests/test_g11_feed_intake.py (ONE line ADDED in `Apply.setUp`, no existing line changed or removed), engine/tests/test_g11_feed_intake_loop.py (NEW file, new class `Loop`).
Facts (read on origin/main 6ee9d45 and on the PR #726 head ea40382, 02-12-2026; every run below I DID run, in a scratch git worktree outside the repo, removed after; the `git fetch` of this session was refused for want of credentials, so the refs are the ones already fetched, 6ee9d45 and ea403820868283ce6a97df516c919cca1ac3a36f):
1. The fake `Kvl` (engine/tests/test_g11_feed_intake.py:51) makes a loop in `__init__` (:56, `self.loop = asyncio.new_event_loop()`); its `close` (:67-68) only sets `self.closed = True`. The production `KVLedger.close` closes its loop (engine/bifrost/kv_ledger.py:249). The fake is built once per test, in `Apply.setUp` (:101, `self.kvl = Kvl(self.store)`), the only `Kvl(` call in the file.
2. On the #726 head, `python3 -m unittest discover -s tests -t tests -p 'test_g11_feed_intake*.py'` from engine/ runs 45 tests; I ran it 6 times: the test Apply::test_create_goes_through_guard_write_create_only FAILED 6 of 6 (on a first try of 3 runs it passed once and failed twice, so it depends on gc timing). The failing text is the garbage loop's `ResourceWarning: unclosed event loop` in the captured stderr (assert at :157). On main (39 tests, without the handle file) the dotted form passes.
3. `python3 -W error::ResourceWarning -m unittest tests.test_g11_feed_intake` (39 tests) on the #726 head: 3 FAIL, 3 of 3 runs (Malformed::test_events_list_replies_of_the_wrong_shape_are_not_checked, Scope::test_only_ticket_created_writes, Skip::test_bad_issue_get_replies_are_not_checked_never_a_traceback), not 4. The failing text holds `unclosed event loop <_UnixSelectorEventLoop ...>` and 2 `unclosed <socket.socket fd=N, family=1 ...>` (family 1 = AF_UNIX: the 2 ends of the loop's self-pipe `socketpair`, made by `new_event_loop()` and closed by `loop.close()`); so the sockets come from the SAME loop, not from a separate socket the fake opens.
4. CORRECTION of the brief: the cure is NOT `self.loop.close()` inside `Kvl.close`. I tried it (a line added at :69): the dotted form then FAILS 3 tests (Reads::test_only_get_ops_and_a_cut_page_is_not_checked, Review::test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it, Review::test_dry_run_kv_failures_are_not_checked_never_a_traceback; 3 of 3 runs) and the discover glob form fails 4 of 4 tests in 3 of 3 runs, because those tests call the tool twice on the same `self.kvl`, the first `close()` closes the loop, and the second run finds it closed (`Event loop is closed`; one of them ends rc 2 with an empty store). The fake is one object per test, so it is to be closed once, at the end of the test.
5. The cure that works: ONE line added after :101, `        self.addCleanup(self.kvl.loop.close)`. Measured on the #726 head with that line: the discover glob form 8 of 8 runs OK (45 tests); the dotted form `python3 -m unittest tests.test_g11_feed_intake` OK (39 tests); `-W error::ResourceWarning` OK (39 tests, 0 failures, 3 of 3 runs, 0 lines that match `unclosed event loop` or `unclosed <socket` in stderr).
What the one line fixes: the open loop and its 2 self-pipe sockets of the fake, and with them the 1 failure of the discover glob form and the 3 of the `-W error` form. What it does NOT fix: the test-side unclosed FILES that still print `ResourceWarning: unclosed file` in the old file (reads at :190, :250, :413 and a read at :380, writes at :310 and :315, listed by line from one discover run; they do not fail a test, under `-W error` they are raised in `__del__` and ignored), and `-X dev` runs, which are not measured here. `python3 run_tests.py` in the scratch copy ended with rc=1 and the line `2 ready events without a body_hash`; I did NOT run it on the unchanged head, so I cannot say whether that rc is mine: NOT CHECKED, the builder runs it on both.
Out: any other line of the old file (the open files above, the `Kvl.close` body, `Kvl.__init__`); tools/feed_events.py; engine/bifrost/kv_ledger.py; run_tests.py and CI; the Row 1948 tests.

## Numbered points

| AP1 | the old test file runs clean under `-W error::ResourceWarning`: a subprocess `python3 -W error::ResourceWarning -m unittest tests.test_g11_feed_intake` from engine/ (timeout 120 s) exits 0, runs 39 tests, 0 failures (before the line: 3 failures) | rc 0, 39 tests, 0 failures | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_passes_under_w_error_resourcewarning |
| AP2 | no loop or socket warning is left: the stderr of that same run holds 0 lines with `unclosed event loop` and 0 lines with `unclosed <socket` | 0 + 0 lines | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_no_unclosed_loop_or_socket_line_in_the_w_error_run |
| AP3 | the discover glob form passes: a subprocess `python3 -m unittest discover -s tests -t tests -p 'test_g11_feed_intake*.py'` (timeout 120 s) is run 3 times, each exits 0 with `Ran 45 tests` (45 once the new handle file of #726 and this file are counted: the builder sets the number to the real count of the merged head) | 3 runs, 3 rc 0 | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_discover_glob_form_passes_3_of_3_runs |
| AP4 | the dotted form is unchanged: `python3 -m unittest tests.test_g11_feed_intake` exits 0 and runs 39 tests | rc 0, 39 tests | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_dotted_form_still_runs_39_tests_ok |
| AP5 | the edit is one added line and nothing else: the old file text holds exactly 1 line `self.addCleanup(self.kvl.loop.close)`, directly after `self.kvl = Kvl(self.store)`, and the fake's `close` body is still the single line `self.closed = True` (the loop is closed at the end of the test, not in `close`, because 3 old tests call the tool twice on one fake) | 1 added line, 1 line in close | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_gets_one_cleanup_line_and_close_keeps_its_one_line |
| AP6 | no new string: the engine text, the tool output lines and the Words list are unchanged; the new test file holds 0 new tool-output strings (it only reads the exit codes and counts of subprocess runs) | 0 new strings | no layout | no layout | tests | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_new_file_asserts_only_codes_and_counts |

## Words

None. No engine text changes; no UI text; no new string.

## Source of truth

engine/tests/test_g11_feed_intake.py:51-68 (the fake `Kvl`: loop at :56, `close` at :67-68), engine/tests/test_g11_feed_intake.py:101 (`self.kvl = Kvl(self.store)` in `Apply.setUp`, where the one line goes after it), engine/tests/test_g11_feed_intake.py:157 (the assert that shows the stderr of test_create_goes_through_guard_write_create_only), engine/bifrost/kv_ledger.py:249 (production `KVLedger.close` closes its loop), Row 1948 open question 1 (the source of this row), PR #726 head ea403820868283ce6a97df516c919cca1ac3a36f (the file that makes the failure show in one discover run).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change adds one line to a test file and one new test file; no write to the KV, the ledger, GitHub or the board; no live send; no tool or engine file is touched.

## Open questions

1. The edit of an existing test file (1 added line at :102) needs Wanda's WO id on the EXACT text; the builder stops without it. Owner: Wanda; default: grant the edit of exactly `        self.addCleanup(self.kvl.loop.close)` after :101 of engine/tests/test_g11_feed_intake.py, nothing else in that file. Default (proposed, Alan to confirm): the exact line above, as measured in the scratch copy; the builder cites her WO id in the PR body.
2. The brief named `Kvl.close` as the place; the measurement says that breaks 3 old tests (fact 4), so this row puts the line in `setUp`. Owner: Jarvis; default: follow the measurement (setUp cleanup). Default (proposed, Alan to confirm): addCleanup in `Apply.setUp`; `Kvl.close` stays as it is.
3. The unclosed test-side FILES (:190, :250, :310, :315, :380, :413) stay open and keep warning. Owner: Wanda; default: not edited here, they fail no test. Default (proposed, Alan to confirm): leave them; a later row may close them with the same grant.
4. Order with PR #726 (Row 1948): the discover glob failure only shows with the handle file in the run, so this row is built on a main that holds #726. Owner: Jarvis; default: build after #726 merged. Default (proposed, Alan to confirm): after the merge of #726; the builder re-reads :101 and the test counts (39, 45) on that head.
5. `run_tests.py` ended rc=1 in my scratch copy with the line `2 ready events without a body_hash` and was not run on the unchanged head. Owner: Hawkeye; default: the QA run records run_tests.py before and after the line, rc and the last 3 lines. Default (proposed, Alan to confirm): same as the default; the row does not claim run_tests.py green, only that the old and new files pass.

## Definition of done

DoD-1 | AP1: the old file passes under -W error::ResourceWarning, 39 tests, 0 failures | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_passes_under_w_error_resourcewarning
DoD-2 | AP2: 0 unclosed loop lines and 0 unclosed socket lines in that run | engine/tests/test_g11_feed_intake_loop.py::Loop::test_no_unclosed_loop_or_socket_line_in_the_w_error_run
DoD-3 | AP3: the discover glob form passes 3 of 3 runs | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_discover_glob_form_passes_3_of_3_runs
DoD-4 | AP4: the dotted form is unchanged, 39 tests OK | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_dotted_form_still_runs_39_tests_ok
DoD-5 | AP5: one added line in the old file, `Kvl.close` unchanged | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_gets_one_cleanup_line_and_close_keeps_its_one_line
DoD-6 | AP6: no new string | engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_new_file_asserts_only_codes_and_counts

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha, Wanda's WO id and the per-AP test results from one command.

## Five items

Size: S
Split: none; one added line in one old test file and one new small test file
Risk: none
Test cases:
1. the old file under -W error::ResourceWarning exits 0 with 39 tests and 0 failures | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_passes_under_w_error_resourcewarning
2. the stderr of that run holds 0 unclosed event loop lines and 0 unclosed socket lines | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_no_unclosed_loop_or_socket_line_in_the_w_error_run
3. the discover glob form exits 0 in 3 of 3 runs | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_discover_glob_form_passes_3_of_3_runs
4. the dotted form still runs 39 tests OK | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_dotted_form_still_runs_39_tests_ok
5. the old file has 1 added cleanup line and `Kvl.close` keeps its 1 line | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_old_file_gets_one_cleanup_line_and_close_keeps_its_one_line
6. the new file asserts only exit codes and counts, no new string | test: engine/tests/test_g11_feed_intake_loop.py::Loop::test_the_new_file_asserts_only_codes_and_counts
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
