**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1916): harden the readers of the heartbeat beat file outside PR #713 (heartbeat.check, panel.pipeline_rows, tools/heartbeat_check.py and the shared helpers heartbeat._lines, read and last) so that hostile data in the beat file gives NOT CHECKED and never a traceback, a hang or a false "nothing missed".**

## Scope in and out

In: engine/bifrost/heartbeat.py (one shared safe reader, the helpers `_lines`, `read`, `last` and `check` use it), engine/bifrost/heartbeat_notify.py (it calls the shared reader instead of its own guard, see Open question 1), engine/bifrost/panel.py (`pipeline_rows`), tools/heartbeat_check.py (the exit), new tests engine/tests/test_g11_heartbeat_hardening.py.
Facts (read on main f047d56, 01-12-2026, and on PR #713 head 0d04aad5; #713 is in flight, so this row starts after #713 is merged and reuses #713's read guard: ONE shared safe reader lives in heartbeat.py and heartbeat_notify.py calls it, instead of two guards): a fresh reader attacked the beat file on #713 with hostile data, as real subprocesses (evidence: the PR comment starting `READ 713 0d04aad5 CHANGES (Hawkeye`, scripts and files in /tmp/claude-1000/h713/: gen.py, data/ with 244 files, res.txt). #713 guards ONLY its own read, `_beats` and `missed` in heartbeat_notify.py (:17-47 on #713): a bad ts anywhere raises `BeatsUnreadable` = NOT CHECKED. heartbeat.py is deliberately unchanged there, and its helpers have these holes (all on main):
(1) `_lines` (heartbeat.py:36-49) catches only OSError (:48) and ValueError of json (:43). Invalid UTF-8 or a binary line raises UnicodeDecodeError while the file is iterated (:40): a traceback (res.txt: badutf8.jsonl and binary.jsonl rc=1 tb=1 through the #713 tool, because heartbeat_notify calls heartbeat.read).
(2) a beat line whose job is a list or an object: `last` (:61) uses it as a dict key, TypeError unhashable (traceback).
(3) a deeply nested JSON line ('[' x 3,000,000): `json.loads` (:42) raises RecursionError, which is not a ValueError (res.txt: nested.jsonl and nestedobj.jsonl rc=1 tb=1).
(4) a path that is a FIFO: `open` (:38) blocks for ever (a hang). A directory path is caught by OSError (:48) as "no beats": `check` returns [] and tools/heartbeat_check.py exits 0, a false "nothing missing" for a file that cannot be read (I ran it on main: check over a directory = [], no error).
(5) a ts that is not a finite, non-negative, current number is counted as a real beat: NaN gives ValueError in the notify text (heartbeat.py:95, :100), a string ts gives TypeError at :61 and :95, a missing ts gives KeyError at :61, a ts of 1e30 makes `check` return [] (a future beat looks alive) and makes `panel.pipeline_rows` raise OverflowError (panel.py:95); -1 and a future ts are counted as the newest beat and hide a dead job (I ran these on main files, check and pipeline_rows: KeyError, ValueError, TypeError, OverflowError as listed).
The panel: `pipeline_rows` (panel.py:87-98) calls `heartbeat.last(path)` at :91 with no try, and `pipeline_page` (panel.py:114-116) calls `pipeline_rows` with no try; no except around either (the excepts of panel.py are at :18, :48, :70, :83, none on this path). The panel is a web page: a traceback in `pipeline_rows` takes the page down. Today a bad file gives that traceback; a missing file gives rows of "not checked".
The tool: tools/heartbeat_check.py (:17-32) exits 2 only for no file (:22-24) and for `--live` without a notifier (:25-27); every other exception is an uncaught traceback = exit 1 (the same code as "a job is missing", so a hostile file looks like a missed job); a directory or a missing file gives exit 0 when no job is missing (:32). The docstring says exit 2 = NOT CHECKED (heartbeat_check.py:7).
Good files today: the helpers skip a line that is not JSON (:43-44) and a JSON line that is not an object (:45); an escalation line is left out of `read` (:54); `last` keeps the newest ts per job (:61). This must not change (AP9).
Size: S or M? Size M, not S: 4 modules and 2 tools touched (heartbeat.py, heartbeat_notify.py, panel.py, heartbeat_check.py), 9 APs, the differential test and 4 subprocess cases (FIFO, deep nesting, the tool exit, the panel page); each change is a few lines, but the shared reader has to agree with #713's existing tests.
Out: any change to the beat WRITE path (`write`, `_beat`, `run`); any change to JOBS; the escalation text; a size cap on the file (Open question 3); the tower cron and its file permissions (Jarvis); any send.

## Numbered points

| AP1 | invalid UTF-8 or a binary line in the beat file: the shared reader raises `heartbeat.BeatsUnreadable` (NOT CHECKED), so `heartbeat.check` raises it, never UnicodeDecodeError; a file of 1 bad byte 0xff after a good line is NOT CHECKED as a whole | 1 bad byte (0xff) | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_bad_utf8_is_not_checked_not_a_traceback |
| AP2 | a beat line whose job is a list or an object: NOT CHECKED, never TypeError unhashable (the job of a beat must be a non-empty string) | 2 shapes (list, object) | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_list_or_object_job_is_not_checked |
| AP3 | a deeply nested JSON line ('[' x 3,000,000): NOT CHECKED, never RecursionError, and the call returns in less than 5 s | 3,000,000 brackets, under 5 s | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_deep_nesting_is_not_checked_not_recursion_error |
| AP4 | a path that is not a regular file (a FIFO, with no writer): NOT CHECKED within 5 s, never a hang of `open`; a directory is NOT CHECKED too, no longer "no beats" (a missing file stays "no beats" as today, Open question 4) | 1 FIFO, 5 s limit | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_fifo_and_directory_are_not_checked_without_a_hang |
| AP5 | a ts that is not a finite non-negative number not more than FUTURE_SLACK ahead of now is NOT CHECKED, never a counted beat and never a traceback: NaN, Infinity, -Infinity, -1, 301 s ahead of now, true, the string "5"; a beat with no ts is NOT CHECKED too (the same rule as #713 `_beats`, one function) | 7 bad ts values | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_non_finite_negative_future_ts_is_not_checked |
| AP6 | a line that is valid JSON but not an object (a number, a string, null, a list, true) is skipped as today (heartbeat.py:45): it is not a beat, never a traceback, and the good lines around it still count | 5 line kinds skipped | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_a_line_that_is_not_an_object_is_skipped_as_today |
| AP7 | `panel.pipeline_rows(path)` over any file of AP1-AP5 never raises: every row of the table has last_ran and last_result "not checked" (the page shows "not checked" instead of going down), and `panel.pipeline_page` returns its dict; over a good file the rows are as today | 8 rows "not checked" (the 8 JOBS of main) | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_panel_rows_are_not_checked_for_a_bad_file_never_an_exception |
| AP8 | tools/heartbeat_check.py as a real subprocess exits 2 and prints one line `heartbeat_check NOT CHECKED: heartbeat file unreadable`, with no `Traceback` in stderr, for each hostile file of AP1-AP5 (bad UTF-8, list job, deep nesting, FIFO, bad ts); exit 0 and 1 keep their meaning for good files | 5 hostile files exit 2 | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_tool_exits_2_not_checked_for_a_bad_file |
| AP9 | the old behaviour for GOOD files is byte-identical: over 200 random good files (seeded, 1-40 lines each, jobs from JOBS and others, escalation lines, non-JSON lines and non-object lines mixed in) the old and the new `read`, `last`, `check` (missing list, notify calls, written escalation lines) and `never_seen`, and `panel.pipeline_rows`, give equal results; the old code is copied into the test file as the oracle | 200 random good files | no layout | no layout | tests | engine/tests/test_g11_heartbeat_hardening.py::Differential::test_200_random_good_files_old_and_new_readers_are_equal |

## Words

One new engine line, from the tool: `heartbeat_check NOT CHECKED: heartbeat file unreadable`; the panel shows the existing word "not checked" (panel.py NC). Everything else is existing text.

## Source of truth

engine/bifrost/heartbeat.py:36-49 (_lines: :40 the iteration that raises on bad UTF-8, :42 json.loads, :43 and :48 the two excepts), engine/bifrost/heartbeat.py:52-63 (read, last: :61 the hashing and the ts compare), engine/bifrost/heartbeat.py:89-104 (check: :95, :98, :100, :103), engine/bifrost/heartbeat.py:107-109 (never_seen), engine/bifrost/panel.py:87-98 (pipeline_rows: :91 last, :95 ts arithmetic), engine/bifrost/panel.py:114-116 (pipeline_page), tools/heartbeat_check.py:17-32 (:22-27 the two exit 2 cases, :29 the check call, :32 the exit) and its docstring :7, engine/bifrost/heartbeat_notify.py:13-47 on PR #713 head 0d04aad5 (BeatsUnreadable, FUTURE_SLACK, _beats, missed: the guard to move), the PR comment `READ 713 0d04aad5 CHANGES (Hawkeye` and /tmp/claude-1000/h713/res.txt (the 244 attack files).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change is read-only code: no write to the beat file, the ledger, GitHub or the board; no send; check keeps its `record` write of an escalation line exactly as today (not touched).

## Open questions

1. Where does the guard live? #713 put it in heartbeat_notify.py (`BeatsUnreadable`, `_beats`, FUTURE_SLACK). Proposed design: move it to heartbeat.py (one shared safe reader, `heartbeat.BeatsUnreadable`) and have heartbeat_notify.py call it and keep the name `heartbeat_notify.BeatsUnreadable` as an alias so the #713 tests do not change; this row starts after #713 merges. Owner: Wanda; default: move the guard to heartbeat.py, alias kept in heartbeat_notify.py, no second guard.
2. Whole file or per line? One bad line (bad UTF-8, list job, bad ts) makes the whole file NOT CHECKED (the #713 rule: a bad beat must never hide a dead job) instead of skipping that line. Lines that are not JSON or not an object keep being skipped as today (AP6). Owner: Wanda; default: whole file NOT CHECKED for AP1-AP5, skip for AP6.
3. A size cap on the beat file (a huge file is read whole into memory by `_lines`): not in this row, no cap. Owner: Jarvis; default: no cap now, a separate row if the tower file ever grows past what a tick can read; NOT CHECKED how big the tower file is (no tower access).
4. A missing file: today `check` returns [] and the tool exits 0 with never_seen = every job; `panel` shows "not checked". Owner: Wanda; default: unchanged (a missing file is "no beats", exit 0 from the tool); only a file that exists but cannot be read is NOT CHECKED, as in #713 `missed`.
5. How `heartbeat.check` reports NOT CHECKED: it raises `BeatsUnreadable` (the tool and the panel catch it) instead of returning a value, so no caller can mistake it for an empty missed list. Owner: Wanda; default: raise.
6. The FIFO check is `os.stat` then `S_ISREG` before `open` (a race between the stat and the open is accepted; a FIFO swapped in after the stat still hangs). Owner: Jarvis; default: accept the race, the tower file is written by the engine only.

## Definition of done

DoD-1 | AP1: bad UTF-8 is NOT CHECKED, no traceback | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_bad_utf8_is_not_checked_not_a_traceback
DoD-2 | AP2: a list or object job is NOT CHECKED | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_list_or_object_job_is_not_checked
DoD-3 | AP3: 3,000,000 nested brackets are NOT CHECKED in under 5 s | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_deep_nesting_is_not_checked_not_recursion_error
DoD-4 | AP4: a FIFO or a directory is NOT CHECKED with no hang | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_fifo_and_directory_are_not_checked_without_a_hang
DoD-5 | AP5: 7 bad ts values are NOT CHECKED | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_non_finite_negative_future_ts_is_not_checked
DoD-6 | AP6: a non-object line is skipped as today | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_a_line_that_is_not_an_object_is_skipped_as_today
DoD-7 | AP7: the panel shows 8 rows "not checked", never an exception | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_panel_rows_are_not_checked_for_a_bad_file_never_an_exception
DoD-8 | AP8: the tool exits 2 for 5 hostile files | engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_tool_exits_2_not_checked_for_a_bad_file
DoD-9 | AP9: 200 random good files give equal results old and new | engine/tests/test_g11_heartbeat_hardening.py::Differential::test_200_random_good_files_old_and_new_readers_are_equal

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: M
Split: none; one shared reader and its 3 callers (check, panel, tool) belong in one PR after #713 is merged, because two readers would drift. If the reviewer wants it smaller: split the panel and the tool exit (AP7, AP8) into a second PR on the shared reader. Risk is none: the readers only read, no send, no write outside the tests
Risk: none
Test cases:
1. a beat file with an invalid UTF-8 byte is NOT CHECKED, never a UnicodeDecodeError | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_bad_utf8_is_not_checked_not_a_traceback
2. a job that is a list or an object is NOT CHECKED, never a TypeError | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_list_or_object_job_is_not_checked
3. a line of 3,000,000 open brackets is NOT CHECKED in under 5 s, never a RecursionError | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_deep_nesting_is_not_checked_not_recursion_error
4. a FIFO or a directory as the beat file is NOT CHECKED within 5 s, no hang | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_fifo_and_directory_are_not_checked_without_a_hang
5. NaN, Infinity, negative, future, boolean, string and missing ts are NOT CHECKED, never a counted beat | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_non_finite_negative_future_ts_is_not_checked
6. a line that is not an object is skipped as today and the good lines still count | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_a_line_that_is_not_an_object_is_skipped_as_today
7. the panel gives 8 "not checked" rows for a bad file and never raises | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_panel_rows_are_not_checked_for_a_bad_file_never_an_exception
8. the tool as a subprocess exits 2 with NOT CHECKED and no Traceback for a bad file | test: engine/tests/test_g11_heartbeat_hardening.py::Hardening::test_tool_exits_2_not_checked_for_a_bad_file
9. 200 random good files give equal results with the old and the new readers | test: engine/tests/test_g11_heartbeat_hardening.py::Differential::test_200_random_good_files_old_and_new_readers_are_equal
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
