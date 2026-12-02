**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1918): close the file handle that the live ticket intake leaves open when it reads the state file, so that the two tests that fail under `python -m unittest discover` pass there as well.**

## Scope in and out

In: tools/feed_events.py (the state read at :271 on main, and the same pattern at :374), engine/tests/test_g11_feed_intake_handle.py (NEW file, new class `Handle`).
Facts (read on origin/main 6ee9d45, 02-12-2026, after PR #718 was merged as a0a345f2; the failing run below I DID run, in a scratch copy of main outside the repo, with `python3 -m unittest tests.test_g11_feed_intake` from engine/): 39 tests, 2 FAIL: Apply::test_create_goes_through_guard_write_create_only (test_g11_feed_intake.py:154) and OneLedger::test_no_sqlite_and_no_fallback (:371; the failing assert is :374 on err). The text that lands in captured stderr is `tools/feed_events.py:271: ResourceWarning: unclosed file <_io.TextIOWrapper name='.../state.json' mode='r' ...>` with the source line `state = json.load(open(a.state_file)) if os.path.isfile(a.state_file) else {}`.
CORRECTION of the brief: the unclosed handle is the STATE FILE READ at :271 (`json.load(open(a.state_file))`), not the lock file. The lock file is opened at :251 (`lock = open(a.state_file + ".lock", "a")`) and IS closed: `lock.close()` in the finally at :266, on every path (busy, crash, normal). The same unclosed pattern is at :374 (the plain path, `json.load(open(a.state_file))`).
With the fix (a helper `_load(path)` that does `with open(path) as f: return json.load(f)` and replaces :271 and :374; tried in the scratch copy, not in the repo) the whole file runs 39 tests OK under `python3 -m unittest` (default flags). So the two failures are the state read only; the asyncio loop does NOT cause them.
The unclosed asyncio loop (checked, found): the loop is created in the test fake, `Kvl.__init__` in engine/tests/test_g11_feed_intake.py:56 (`self.loop = asyncio.new_event_loop()`), and the fake `Kvl.close` (:67-68) only sets `self.closed = True`, it never closes the loop. The production class closes its loop: `KVLedger.close` ends with `self.loop.close()` (engine/bifrost/kv_ledger.py:249), and `open_live` / `open_issuebody` close the loop they make on a failed open (kv_ledger.py:391, :415, :418). So the leak is a TEST-FAKE leak in a file this row does not edit; with `-X dev` it prints `ResourceWarning: unclosed event loop` and unclosed sockets at exit, but it is not in the captured stderr of any test, and the two tests pass without fixing it. Another unclosed handle in the same test file: :249 and :412 `json.load(open(self.state))` (test side; warns, does not fail). This row does NOT fix the loop or those lines; Open question 1.
Out: any edit of test_g11_feed_intake.py (the loop at :56/:67-68, the reads at :249 and :412); run_tests.py and CI (green, unchanged); any other file; the state-file regular-file check (separate row `row-intake-state-file-regular`).

## Numbered points

| AP1 | the state file read of the live path closes its handle: a normal `--kv --apply` run (fake KV, fake fetch, fake send) under `warnings.catch_warnings(record=True)` with `simplefilter("always")` and `gc.collect()` records 0 ResourceWarning that names the state file | 0 warnings on the happy run | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_state_read_leaves_no_resource_warning_on_a_normal_run |
| AP2 | the same on the error path: a state file that holds a json list (`[1]`) is NOT CHECKED (`the state file is not readable`), exit 2, and records 0 ResourceWarning | exit 2, 0 warnings | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_an_unreadable_state_file_is_not_checked_and_leaves_no_resource_warning |
| AP3 | the lock handle stays closed on both exits: with `open` wrapped to record the file objects whose name ends in `.lock`, a normal run and a run that finds the lock held (the `feed intake busy` line, exit 0) each leave their lock object with `closed` True | 2 runs, 2 closed lock handles | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_lock_handle_is_closed_on_a_normal_run_and_on_a_busy_run |
| AP4 | no `open(...)` call is left inside a `json.load(...)` in tools/feed_events.py (an AST walk of the file text, no import side effects), so the pattern at :271 and at :374 cannot come back | 0 nested open calls, 2 sites fixed | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_no_open_call_is_nested_in_json_load_in_feed_events |
| AP5 | the two failing tests pass under the default runner: a subprocess runs `python3 -m unittest` on test_create_goes_through_guard_write_create_only and test_no_sqlite_and_no_fallback from engine/ and gets exit 0, 2 tests run, 0 failures | 2 tests, exit 0 | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_two_old_tests_pass_under_python_m_unittest |
| AP6 | the production loop is closed on close: `kv_ledger.KVLedger(bucket, guard, by).close()` over a stub with no nc leaves `loop.is_closed()` True (pins kv_ledger.py:249, so that the fake in the old test is the only open loop) | 1 loop closed | no layout | no layout | tests | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_production_kvledger_close_closes_its_event_loop |

## Words

None new. No engine text changes (the lines the tool prints stay as they are). No UI text.

## Source of truth

tools/feed_events.py:271 (the unclosed read, main 6ee9d45), tools/feed_events.py:374 (the same pattern, plain path), tools/feed_events.py:251 and :266 (the lock open and its close in the finally), tools/feed_events.py:242-266 (main_kv_apply), engine/bifrost/kv_ledger.py:234-249 (KVLedger.__init__ makes the loop, close closes it), engine/bifrost/kv_ledger.py:387-393 and :411-421 (loops closed on a failed open), engine/tests/test_g11_feed_intake.py:51-68 (the fake Kvl: loop at :56, close at :67-68), engine/tests/test_g11_feed_intake.py:154 and :371-377 (the two failing tests), Open question 10 of Row intake-optin-hardening (the source).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change closes a read handle in a CLI tool; no write to the KV, the ledger, GitHub or the board; no live send; the tests use the fakes of test_g11_feed_intake.py.

## Open questions

1. The unclosed event loop is in the test fake (engine/tests/test_g11_feed_intake.py:56 and :67-68), not in the tool, so this row does not fix it and does not claim to; the two tests pass without it. Owner: Wanda (an edit of an existing test file needs her WO id); default: leave it, file a one-line follow-up (`self.loop.close()` in `Kvl.close`) only if Wanda grants the edit. Default (proposed, Alan to confirm): not in this row; `-X dev` runs still print the loop and socket warnings at exit until that one line is edited. Ruling: Romanoff PM 02-12 12:15: the default stands.
2. The test-side reads `json.load(open(self.state))` at test_g11_feed_intake.py:249 and :412 warn under the default runner (they do not fail a test today). Owner: Wanda; default: same as question 1, not edited here. Default (proposed, Alan to confirm): leave them; a later edit of the old file can close both with the loop. Ruling: Romanoff PM 02-12 12:15: the default stands.
3. The brief said the handle is the lock file; the code says it is the state read (the lock is closed at :266). Owner: Jarvis; default: this row follows the code (the state read, :271 and :374). Default (proposed, Alan to confirm): fix the state read at both sites with one helper and say so in the PR body. Ruling: Romanoff PM 02-12 12:15: the default stands.
4. The fix of :374 (plain path) is included although the live path is :271 only: same file, same pattern, one helper. Owner: Jarvis; default: include it, covered by AP4 (a static check, because the plain path needs a ledger db fixture). Default (proposed, Alan to confirm): include it; the live behaviour of the plain path is NOT run here. Ruling: Romanoff PM 02-12 12:15: the default stands.
5. Overlap with the state-file row (`row-intake-state-file-regular`): both change the lines near :271. Owner: Jarvis; default: build this row first (it is smaller), the other row re-reads its line numbers after the merge. Default (proposed, Alan to confirm): lock-handle row first. Ruling: Romanoff PM 02-12 12:15: the default stands.

## Definition of done

DoD-1 | AP1: a normal run leaves no ResourceWarning for the state file | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_state_read_leaves_no_resource_warning_on_a_normal_run
DoD-2 | AP2: an unreadable state file leaves no ResourceWarning | engine/tests/test_g11_feed_intake_handle.py::Handle::test_an_unreadable_state_file_is_not_checked_and_leaves_no_resource_warning
DoD-3 | AP3: the lock handle is closed on a normal and on a busy run | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_lock_handle_is_closed_on_a_normal_run_and_on_a_busy_run
DoD-4 | AP4: no open call nested in json.load in feed_events.py | engine/tests/test_g11_feed_intake_handle.py::Handle::test_no_open_call_is_nested_in_json_load_in_feed_events
DoD-5 | AP5: the two old tests pass under python -m unittest | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_two_old_tests_pass_under_python_m_unittest
DoD-6 | AP6: the production loop is closed on close | engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_production_kvledger_close_closes_its_event_loop

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one helper in one tool, one new test file, no existing test edited
Risk: none
Test cases:
1. a normal run records 0 ResourceWarning for the state file | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_state_read_leaves_no_resource_warning_on_a_normal_run
2. a state file that holds a list is NOT CHECKED with exit 2 and 0 ResourceWarning | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_an_unreadable_state_file_is_not_checked_and_leaves_no_resource_warning
3. the lock handle is closed after a normal run and after a busy run | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_lock_handle_is_closed_on_a_normal_run_and_on_a_busy_run
4. the source has no open call inside json.load (both sites) | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_no_open_call_is_nested_in_json_load_in_feed_events
5. the two old tests pass under python -m unittest, 2 tests, exit 0 | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_two_old_tests_pass_under_python_m_unittest
6. the production KVLedger.close closes its event loop | test: engine/tests/test_g11_feed_intake_handle.py::Handle::test_the_production_kvledger_close_closes_its_event_loop
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
