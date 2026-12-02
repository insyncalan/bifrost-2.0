**Bug (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1947): the live ticket intake hangs when `<state-file>.lock` is a FIFO, because main_kv_apply opens the lock path with open(..., 'a') before anything checks it (found by the non-author read of PR #728).**

## Scope in and out

In: tools/feed_events.py (ONE check of the lock path in `main_kv_apply`, after the live switch and the state-file check, before the lock open), engine/tests/test_g11_feed_intake_lock.py (NEW file, class `LockPath`).
Facts (read on origin/main 391a8f47 after PR #728 merged; the new behaviour NOT run): `main_kv_apply` checks the state file is a regular file (row 1947) and then opens `a.state_file + ".lock"` in mode "a". open(...,'a') on a FIFO with no reader blocks for ever, so the cron run hangs and holds the one flock slot.
Decision, the rule: the lock path is accepted when it does not exist or `os.stat` succeeds and `stat.S_ISREG` is true; any other existing or linked path is REFUSED (exit 1, nothing polled, nothing written), as for the state file.
Out: the plain (non-kv) path; the swap race between the check and the open; the folder permissions; the docstring.

## Numbered points

| AP1 | a state lock path (<state>.lock) that is a FIFO is REFUSED: exit 1, the sentinel fetch is called 0 times, the run returns within 5 s (the FIFO is never opened) | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_fifo_lock_path_is_refused_and_never_opened |
| AP2 | a lock path that is a directory, a dangling symlink or a symlink to a FIFO or a directory is REFUSED the same way: exit 1, 0 polls | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_directory_or_bad_symlink_lock_path_is_refused |
| AP3 | a refusal writes nothing: no new file in the folder, the FIFO is still a FIFO, the KV store is empty, 0 guard calls | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_lock_refusal_writes_nothing |
| AP4 | a missing lock path (first run) and a regular lock file are accepted and the run creates its rows as on main | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_missing_or_regular_lock_file_still_runs |
| AP5 | with the live switch unset a FIFO lock path is a dry run, exit 0, nothing opened (the order of main stays: switch first) | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_unset_switch_with_a_fifo_lock_path_is_dry |
| AP6 | the refusal line is printed once through out with an empty stderr and no traceback | see the test | no layout | no layout | tests | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_the_lock_refusal_line_is_printed_once |

## Words

ONE new engine text, in the family of row 1947: `REFUSED: --state-file lock <path> is not a regular file, nothing polled, nothing written`. Not approved until the lead covers it (RULES 14).

## Source of truth

tools/feed_events.py:251 (the lock opened in mode "a", re-ground on main 391a8f47), tools/feed_events.py (the state-file check added by PR #728), PR #728 and Stark's READ note.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). One refusal before a lock open; no write path changes. No live send: the tests use the fakes of test_g11_feed_intake.py.

## Open questions

1. The words of the refusal line. Owner: Jarvis; default: the text in the Words section. Default (proposed, Alan to confirm): accept the text as written.
2. A swap race between the check and the open is not closed (the cron runs once a minute under one flock and the folder belongs to the tower user). Owner: Jarvis; default: accept the race. Default (proposed, Alan to confirm): accept.
3. The same open on the plain path (--lock-file). Owner: Jarvis; default: out of scope here. Default (proposed, Alan to confirm): out of scope; the live path is the kv path.

## Definition of done

DoD-1 | AP1 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_fifo_lock_path_is_refused_and_never_opened
DoD-2 | AP2 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_directory_or_bad_symlink_lock_path_is_refused
DoD-3 | AP3 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_lock_refusal_writes_nothing
DoD-4 | AP4 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_missing_or_regular_lock_file_still_runs
DoD-5 | AP5 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_unset_switch_with_a_fifo_lock_path_is_dry
DoD-6 | AP6 | engine/tests/test_g11_feed_intake_lock.py::LockPath::test_the_lock_refusal_line_is_printed_once

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one check and one new test file
Risk: none
Reason for the risk word: the change only adds a refusal before a lock open; it writes nothing new.
Test cases:
1. a state lock path (<state>.lock) that is a FIFO is REFUSED | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_fifo_lock_path_is_refused_and_never_opened
2. a lock path that is a directory, a dangling symlink or a symlink to a FIFO or a directory is REFUSED the same  | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_directory_or_bad_symlink_lock_path_is_refused
3. a refusal writes nothing | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_lock_refusal_writes_nothing
4. a missing lock path (first run) and a regular lock file are accepted and the run creates its rows as on main | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_a_missing_or_regular_lock_file_still_runs
5. with the live switch unset a FIFO lock path is a dry run, exit 0, nothing opened (the order of main stays | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_unset_switch_with_a_fifo_lock_path_is_dry
6. the refusal line is printed once through out with an empty stderr and no traceback | test: engine/tests/test_g11_feed_intake_lock.py::LockPath::test_the_lock_refusal_line_is_printed_once
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
