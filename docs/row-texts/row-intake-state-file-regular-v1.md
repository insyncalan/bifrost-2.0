**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1918): live ticket intake refuses a --state-file that is not a regular file (a FIFO, a directory, a dangling symlink, a symlink to one of those), and the create-once check of the existing test test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it is made strong.**

## Scope in and out

In: tools/feed_events.py (ONE check in `main_kv_apply`, before the lock file is opened), engine/tests/test_g11_feed_intake_state.py (NEW file, new class `StateFile`), and ONE edit of an existing test in engine/tests/test_g11_feed_intake.py (AP8, needs Wanda's WO id).
Facts (read on origin/main 6ee9d45, 02-12-2026, after PR #718 was merged as a0a345f2; read in the code, the new behaviour NOT run): `main_kv_apply` (tools/feed_events.py:242-266) checks `--state-file` is set (:244), the kill switch (:247-249), then opens `a.state_file + ".lock"` in mode "a" (:251), which creates the lock file. `_apply_locked` (:269-276) reads the state with `json.load(open(a.state_file)) if os.path.isfile(a.state_file) else {}` (:271 on main; `os.path.isfile` is False for a FIFO, a directory and a dangling symlink, so each reads as `{}` and the run primes as if the file were new). The write is `open(a.state_file + ".tmp", "w")` then `os.replace(tmp, a.state_file)` (:339-342 on main as read; the lines move by the fix of Row `follow-up: lock handle`): os.replace on a FIFO or a symlink as the destination replaces the FIFO or the link with a regular file. A symlink to a regular file passes `os.path.isfile` (it follows the link), is read, and is then replaced by a regular file on the write; the target keeps its old content. The sweep tick has the same family of check: `read_json` (tools/sweep_tick.py:132-147) uses `os.stat` (follows a symlink), refuses a non-regular file with "not a regular file" (:136-137), and `prep_state` prints `REFUSED: --state %s is not a json object file` and returns 1 (:166-171). So the sweep tick ACCEPTS a symlink to a regular file; this row follows it for the read (Q9 ruling by Jarvis, WO-M39913, 00:05: refuse a non-regular state file and strengthen the test).
Decision, the rule: the state file is accepted when it does not exist (as today: first run, primes) or when `os.stat(path)` succeeds and `stat.S_ISREG` is true (a regular file, or a symlink to one). Everything else that exists or is a link (`os.path.lexists`) is REFUSED: FIFO, directory, socket, device, dangling symlink, symlink to a FIFO or a directory. REFUSED means exit 1, nothing polled, nothing written (no lock file, no .tmp file, no state change), printed through `out`, before the lock file is opened.
The existing test (read on main): test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it is engine/tests/test_g11_feed_intake.py:407-416 (class Review). Its create-once assertion is the last line, :416 `self.assertEqual((rc, sorted(self.store)), (0, ["5", "6", "7"]))`, and the line before it, :414 `self.store.clear()`, wipes the rows the first run created. So the test proves only that the store holds 5, 6, 7 after the second run, which is also true when the second run re-writes all three. I ran the same two runs WITHOUT :414 in a scratch copy of main (not in the repo): the first run leaves rows 5, 6 and last_id 1 with guard calls [(5, create), (6, create)]; the second run prints `created=1`, `exists: KV row 5, not touched`, `exists: KV row 6, not touched`, ends with guard calls [(5, create), (6, create), (7, create)] and state {'last_id': 7, 'etag': 'e'}.
Out: the plain (non-kv) path state read in `main` (tools/feed_events.py:374 on main, `--db` and `--lock-file`): same pattern, not in this row (Open question 3); the invalid-json state file (stays NOT CHECKED exit 2, :274-276); the size cap and the nesting depth of the state file (sweep has them, intake does not: not asked); the lock file being a non-regular file; the docstring text (lines 1-10).

## Numbered points

| AP1 | a state file that is a FIFO is REFUSED: exit 1, the sentinel `fetch` is called 0 times, the run returns within 5 s (the FIFO is never opened for read) | 1 FIFO, 0 polls | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_fifo_state_file_is_refused_and_never_opened |
| AP2 | a state file that is a directory is REFUSED: exit 1, 0 polls, 0 sends | 1 directory, 0 sends | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_directory_state_file_is_refused |
| AP3 | a dangling symlink and a symlink to a directory are each REFUSED: exit 1, 0 polls | 2 link cases | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_dangling_symlink_and_a_symlink_to_a_directory_are_refused |
| AP4 | nothing is written by a refusal: the folder listing before and after is the same (no `.lock`, no `.tmp`), the FIFO is still a FIFO (`stat.S_ISFIFO`), the symlink is still a symlink (`os.path.islink`), the KV store is empty and the guard has 0 calls | 0 new files, 0 guard calls | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_refusal_writes_nothing_no_lock_no_tmp_link_and_fifo_unchanged |
| AP5 | a regular file and a symlink to a regular file are accepted: the target holds `{"last_id": 1}`, the fetch is called once, 1 row is created from a fake event 7; the link target is READ (the same row count for both) | 2 accepted cases, 1 row each | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_regular_file_and_a_symlink_to_a_regular_file_are_read_and_run |
| AP6 | a state file that does not exist is not refused: exit as on main (first run, primes, the file is created), 0 REFUSED lines | 0 REFUSED lines | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_missing_state_file_is_not_refused_and_is_created |
| AP7 | the line is exactly `REFUSED: --state-file <path> is not a regular file, nothing polled, nothing written`, printed once through `out`, stderr empty, no traceback | 1 line, 1 new string | no layout | no layout | tests | engine/tests/test_g11_feed_intake_state.py::StateFile::test_the_refused_line_is_the_one_new_string_printed_once |
| AP8 | the existing test is strengthened (EDIT of an existing test, only with Wanda's WO id): in test_g11_feed_intake.py::Review::test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it, delete :414 `self.store.clear()` and replace :416 by: the store keys before the second run are `["5", "6"]`, after it `["5", "6", "7"]`; the guard calls are the three keys 5, 6, 7 in that order, each mode "create" (5 and 6 are NOT written a second time); the second run prints `created=1` and 2 `exists:` lines; the state `last_id` is 7 | 2 lines edited, 5 asserts | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Review::test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it |

## Words

ONE new engine text: `REFUSED: --state-file <path> is not a regular file, nothing polled, nothing written`. It is in the family of two lines that exist: `REFUSED: --state <path> is not a json object file` (tools/sweep_tick.py:170) and `REFUSED: <name> is off, nothing polled, nothing written` (tools/feed_events.py:248 on main). Not reused as it stands, because the intake flag is `--state-file` and the sweep text says "json object", which this row does not check. No UI text.

## Source of truth

tools/feed_events.py:242-266 (main_kv_apply: the place of the check, between :249 and :251), tools/feed_events.py:251 (the lock file opened in mode "a"), tools/feed_events.py:269-276 and :339-342 (the state read and the os.replace write, main 6ee9d45), tools/sweep_tick.py:132-147 and :166-171 (read_json, prep_state: the family and the symlink rule), engine/tests/test_g11_feed_intake.py:93-130 (Env, `apply` helper, reused by import in the new file), engine/tests/test_g11_feed_intake.py:407-416 (the existing test), Jarvis ruling WO-M39913 (Q9), Open question 9 of Row intake-optin-hardening (the source).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change adds a refusal before any read, poll or write; it writes nothing new. The write path (guard.write mode create) and the KV are not touched. No live send: the tests use the fakes of test_g11_feed_intake.py.

## Open questions

1. A symlink to a regular file is accepted for the read (as the sweep tick does), but the write `os.replace(tmp, state_file)` replaces the link with a regular file and leaves the old target stale; this is today's behaviour and the row does not change it. Owner: Jarvis; default: accept and document in the PR body, no change to the write. Default (proposed, Alan to confirm): accept the read, leave the write as it is, and say so; a stricter rule (refuse every symlink with `os.path.islink`) is a one-line change if Alan prefers it.
2. The check runs before the lock is taken, so a race (the file is swapped for a FIFO between the check and the read) is not closed; the cron runs once a minute under one `flock` and the state dir belongs to the tower user. Owner: Jarvis; default: accept the race, no second check inside the lock. Default (proposed, Alan to confirm): accept; the tower owns the folder.
3. The plain path (`feed_events.py` without --kv, state read at :374 on main with `--lock-file`) has the same blind spot. Owner: Jarvis; default: not in this row, file a separate small row only if that path is still in use. Default (proposed, Alan to confirm): out of scope; Row 1918 is the live intake path.
4. The edit of the existing test (AP8: delete :414, replace :416). Owner: Wanda; default: no edit until Wanda gives a WO id in a message; the builder cites that id in the PR body and STOPS on AP8 without it (the other 7 APs do not need it). Default (proposed, Alan to confirm): hold AP8 for the WO id; the builder does not edit the file on his own reading of a grant.
5. The new REFUSED text (the Words section). Owner: Jarvis; default: the text as written, with `--state-file` and "nothing polled, nothing written". Default (proposed, Alan to confirm): accept the text as written.

## Definition of done

DoD-1 | AP1: a FIFO state file is refused and never opened | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_fifo_state_file_is_refused_and_never_opened
DoD-2 | AP2: a directory state file is refused | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_directory_state_file_is_refused
DoD-3 | AP3: a dangling symlink and a symlink to a directory are refused | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_dangling_symlink_and_a_symlink_to_a_directory_are_refused
DoD-4 | AP4: a refusal writes nothing | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_refusal_writes_nothing_no_lock_no_tmp_link_and_fifo_unchanged
DoD-5 | AP5: a regular file and a symlink to one are read and run | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_regular_file_and_a_symlink_to_a_regular_file_are_read_and_run
DoD-6 | AP6: a missing state file is not refused | engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_missing_state_file_is_not_refused_and_is_created
DoD-7 | AP7: the one new REFUSED line, printed once | engine/tests/test_g11_feed_intake_state.py::StateFile::test_the_refused_line_is_the_one_new_string_printed_once
DoD-8 | AP8: the create-once assertion is strong | engine/tests/test_g11_feed_intake.py::Review::test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one check, one new test file, one existing test edited under Wanda's WO id (AP8 can follow as its own commit if the id comes late)
Risk: none
Reason for the risk word: the change only adds a refusal that runs before any read, poll or write; it writes nothing new and it removes the one path (os.replace over a FIFO or a link) that could replace a non-regular file. It changes what the tool does with a bad state file (it stops instead of priming), which is the ruling.
Test cases:
1. a FIFO as the state file is refused with exit 1, 0 polls, and the run does not hang | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_fifo_state_file_is_refused_and_never_opened
2. a directory as the state file is refused with exit 1 and 0 sends | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_directory_state_file_is_refused
3. a dangling symlink and a symlink to a directory are each refused | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_dangling_symlink_and_a_symlink_to_a_directory_are_refused
4. a refusal leaves the folder as it was: no lock file, no tmp file, FIFO and link intact | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_refusal_writes_nothing_no_lock_no_tmp_link_and_fifo_unchanged
5. a regular file and a symlink to a regular file run and create 1 row each | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_regular_file_and_a_symlink_to_a_regular_file_are_read_and_run
6. a missing state file is created as today and prints no REFUSED line | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_a_missing_state_file_is_not_refused_and_is_created
7. the refused text is the one new line, printed once, with an empty stderr | test: engine/tests/test_g11_feed_intake_state.py::StateFile::test_the_refused_line_is_the_one_new_string_printed_once
8. the second run of the unread-key test creates only row 7 and re-writes rows 5 and 6 never | test: engine/tests/test_g11_feed_intake.py::Review::test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
