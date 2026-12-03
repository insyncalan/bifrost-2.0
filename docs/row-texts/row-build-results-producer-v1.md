**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N3a): a new tool tools/build_results.py makes STATE/build-results.json, the file tools/build_progress_tick.py --results reads (hour, history, named-test results of every ticket at stage 2; the junit xml is read from the QA Server run folder), read only and dry by default, with its install doc, cron line and heartbeat key.**

## Scope in and out

In: tools/build_results.py (new, reads `RUNS/<pr>-<head8>/junit.xml`), docs/build-results-install.md (new), engine/bifrost/heartbeat.py (one JOBS key), the three existing pins of the JOBS table and the state-writer list (see AP11), new tests.
Facts (read on main c92ea03f, 03-12-2026):
- tools/build_progress_tick.py:1-25 says the results file is `{"<ticket>": {"named": [...], "results": {"<test>": "pass"|...}, "hour": int, "history": [int, ...]}}` and "Who produces this file is NOT CHECKED (another row)"; judge (:55-73) reads only those four keys and ignores others; a ticket with no entry is NOT CHECKED (:54-58, :124-127); stage 2 = `stage_2` (:49); the KV is opened by `live_reader` (:40, `kv_ledger.open_live(by="build-progress")`).
- engine/bifrost/build_progress.py:step (:30-48): `history` = the counts logged in the window, oldest first; `moved = count > last`, so a history that already holds the current count reads as "no movement" (the producer must NOT put the current hour's count in `history`); `passing` (:24-28) counts a named test only when its result is exactly "pass".
- engine/bifrost/sweep_runner.py:hour_of (:27-36): hour = (now - latest event of the stage's clock list) // 3600; engine/rules/sweep.json clocks["2"] = ["BUILD_ENTRY_CHECKED", "QA_FAILED"]; the events come from a file `[{"ticket","event","ts"}]` read by tools/sweep_tick.py:events_from_file (:199, limit MAX_EVENTS_BYTES :38); who makes that events file is another row (NOT CHECKED here).
- tools/exit_facts.py:_named (:103-126) turns the `DoD-` lines of a ticket body into `tests/<file>.py::<name>` ids (class segment dropped, each once, at most 200); tools/exit_tick.py:open_regular (:208), :_load (:226), :safe_line (:47), MAX_INPUT (:44) are the one copy of the hostile-input reader.
- engine/bifrost/heartbeat.py:17-40 JOBS has 23 keys, `UNSCHEDULED = ()` (:43); a tool in JOBS ends with `sys.exit(heartbeat.run("<name>", main, os.environ.get("BIFROST_HEARTBEATS")))` (engine/tests/test_g11_heartbeat_jobs.py:39-48 checks every JOBS key against tools/<key>.py).
- No file in the repo produces build-results.json: grep for `build-results` finds only docs/build-progress-install.md and the caller.
- RULING (coordinator WO-M42360, 03-12 04:35, R4 option b): the junit xml of the named tests is written by tools/qa_server/qa_run.sh ON THE QA SERVER in its run folder `$FACTS/<pr>-<head8>/` (default `/home/creaite/bifrost2/qa-runs/facts`, qa_run.sh:13-14, :30; the same folder row NEW-N7b reads, row-qa-facts-producer-v1.md Fact 3), as the file `junit.xml` (made by row NEW-N3c; no new runner). git grep for `junit` on main finds nothing in tools/qa_server, engine/bifrost/qa_glue.py or docs/qa-server.md: qa_run.sh writes NO junit today, so until N3c is live and merged every ticket is NOT CHECKED here. The ticket's PR is `row["pr"]` and the head `row["gh_state"]["head_sha"]` (engine/bifrost/qa_feed.py:74-77, :114-118); qa_run.sh names the folder with the PR number as ref (qa_run.sh:24, :30).
Out: running any test (the producer reads results, it never executes a test or any code of a PR), writing the junit file (row NEW-N3c, tools/qa_server/qa_run.sh), the sweep-events file, the BUILD_STOPPED writer (row NEW-N3b), installing the cron line, GitHub, the live KV, the tower crontab (NOT CHECKED).
Rule used: a number that was not read is NOT CHECKED, never 0 and never a pass; a ticket the producer cannot fully read is left out of the file (the caller then says NOT CHECKED for it).

## Numbered points

| AP1 | for each ticket at stage 2 (KV read only, `build_progress_tick.stage_2`) with a clock event of sweep.json clocks["2"] in --events, the entry has `hour` = `sweep_runner.hour_of` and `since` = the ts of that latest event; a ticket with no clock event, a clock in the future or no row is NOT CHECKED and left out | "hour and since correct, others left out" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Hour::test_hour_and_since_from_the_stage_clock_event |
| AP2 | `named` = the ids of the DoD lines of the ticket body in --bodies (`exit_facts._named`); a body with no DoD line, a bad id or over 200 tests is NOT CHECKED and left out | "named list as the DoD lines" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Named::test_named_from_the_dod_lines_and_none_means_not_checked |
| AP3 | `results` = for each named id "pass", "fail" or "missing" read from the junit xml `RUNS/<pr>-<head8>/junit.xml` in the QA run folder (`--runs RUNS`, default `/home/creaite/bifrost2/qa-runs/facts`; pr = `row["pr"]`, head8 = the first 8 of `gh_state.head_sha`; a ticket with no pr or no 40-hex head is NOT CHECKED and left out); a testcase with classname `test_x.Class` (the shape row NEW-N3c writes; `engine.tests.test_x.Class` and `tests.test_x` also read) and name `test_y` gives id `tests/test_x.py::test_y`; no failure, error or skipped child = pass; any such child = fail; two testcases of one id (two classes) = fail if either is not a pass; a named test not in the file = missing, never pass; no `junit.xml` in the folder = NOT CHECKED (never missing, never a pass) | "map as the xml says" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_pass_fail_skipped_and_missing |
| AP4 | the junit file is read as hostile input: not a regular file (FIFO, folder, symlink), over 8 MB, bad UTF-8, a `<!DOCTYPE` or `<!ENTITY` anywhere (refused before any parse), malformed xml or nesting over 100 deep is NOT CHECKED for that ticket (a run folder that is missing or a symlink: NOT CHECKED too), exit 2, never a traceback and never a hang | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_hostile_junit_files_are_not_checked |
| AP5 | the junit file must be for the ticket's head: the root element `<testsuites>` carries `head` (40-hex) and `ref` (the PR number as text) as written by row NEW-N3c; a `head` that is not the row's `gh_state.head_sha`, a `ref` that is not `row["pr"]`, or a root with no `head` is NOT CHECKED, left out (a result of an old head is not a count; no mtime rule is used) | "file of another head left out" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_a_junit_file_of_another_head_is_not_checked |
| AP6 | `history` = the counts logged at EARLIER hours of the same window (oldest first), never the current hour's; --history FILE keeps `{ticket: {"since": int, "by_hour": {"<h>": count}}}`; a run in the same hour replaces that hour's count (idempotent); a new `since` (a QA fail or a new entry) starts a new window with no counts; hour 0 gives `history` [] | "history as described" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::History::test_history_excludes_the_current_hour_and_resets_on_a_new_since |
| AP7 | the file this tool writes, read by `build_progress_tick.judge`, gives baseline at hour 0, "movement" when the count rose since the last logged hour and "no movement" when it did not (judged on files made by two runs one hour apart) | "the three words" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::History::test_the_caller_reads_the_made_file |
| AP8 | dry is the default: nothing is written (not --out, not --history); with --write both go out by temp file in the same folder then os.replace, mode 0600; an --out or --history that exists and is not a regular file is REFUSED (exit 2) dry or not; a run that made 0 entries never replaces a good --out with an empty one | "files as stated" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_refuses_non_regular |
| AP9 | one summary line `build_results tickets=<n> entries=<n> not_checked=<n> written=<path or ->` after one `NOT CHECKED: ticket <t>: <why>` line per ticket left out; every line is escaped (`exit_tick.safe_line`); exit 0 = all entries made (or no ticket at stage 2), 2 = anything NOT CHECKED, a bad argument, an unreadable --events, --bodies or KV; KeyboardInterrupt and SystemExit propagate, any other crash is `NOT CHECKED: build_results crashed (<Class>)` exit 2 | "lines and codes as stated" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback |
| AP10 | `--print-cron --state-dir STATE [--python P] [--checkout D] [--logs-dir D] [--runs D]` prints a `mkdir -p` comment and ONE line `2-57/5 * * * * flock -n STATE/build-results.cron.lock timeout -k 10 120 PYTHON CHECKOUT/tools/build_results.py --events STATE/sweep-events.json --bodies STATE/bodies.json --runs RUNS --history STATE/build-history.json --out STATE/build-results.json >> LOGS/build-results.out 2>&1` (minute offset 2 so it runs after the :00/:05 caller line and its file is at most 5 min old at the next); the line never carries --write (a person types it), nothing is installed | one line, no --write | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Cron::test_print_cron_one_line_without_write |
| AP11 | JOBS gets `"build_results": dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes")`; the tool ends with `sys.exit(heartbeat.run("build_results", main, os.environ.get("BIFROST_HEARTBEATS")))`; existing-test edit needs a grant: engine/tests/test_g11_heartbeat_jobs.py:31 and :40 (23 -> 24 keys, 19 -> 20 wrapped names), engine/tests/test_g11_heartbeat_jobs_entry.py:46, :65 and :49 (the key set) (23 -> 24 and the key set), engine/tests/test_g11_row_state_stores.py STATE_WRITERS (add "tools/build_results.py": "the build results file and the build history file made from the stage clock, the DoD lines and junit xml (a producer output for build_progress_tick, not row state)") | "pins updated, tests green" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper |
| AP12 | docs/build-results-install.md exists with the five sections (what one run does, the state folder table: sweep-events.json, bodies.json, build-history.json, build-results.json, locks and logs, and the QA run folder RUNS/<pr>-<head8>/junit.xml written by qa_run.sh (row NEW-N3c); the entry shape; install by hand with the cron line of AP10; exit codes) and a NOT CHECKED list; it has exactly one cron line | "one line, sections present" | no layout | no layout | tests | engine/tests/test_g11_v1_n3a_build_results.py::Doc::test_install_doc_has_one_cron_line_and_the_sections |

## Words

New printed words, listed in full:
- `build_results tickets=<n> entries=<n> not_checked=<n> written=<path or ->`
- `NOT CHECKED: ticket <t>: <why>` with why one of: `no stage 2 clock event in the events file`, `the ticket body names no test`, `junit file <name>: <reason>`, `junit file is for head <h8> but the ticket head is <h8>`, `no junit.xml in the QA run folder <pr>-<h8>`, `no pr or head on the row`, `no row`
- `NOT CHECKED: build_results crashed (<Class>), nothing more done`
- `REFUSED: <path> exists and is not a regular file`

## Source of truth

tools/build_progress_tick.py (the file shape), engine/bifrost/build_progress.py (step, passing, stop_hour), engine/bifrost/sweep_runner.py (hour_of), engine/rules/sweep.json (clocks "2"), tools/exit_facts.py (_named), tools/exit_tick.py (open_regular, _load, safe_line), tools/sweep_tick.py (events_from_file), engine/bifrost/heartbeat.py (JOBS), docs/build-progress-install.md.
First cited fact: tools/build_progress_tick.py:1 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The builder changes only tools/, docs/, engine/bifrost/heartbeat.py and engine/tests/; nothing under .github/.

## Open questions

1. Junit producer: RULED (coordinator WO-M42360, R4 option b): qa_run.sh on the QA Server writes `junit.xml` in its run folder (row NEW-N3c). Order: N3c first for live use; this row may merge first and stays NOT CHECKED for every ticket until the file exists (fail-closed: no file, unreadable or head mismatch = NOT CHECKED, never a pass). Whether this tool runs on the QA Server or reads the folder over a mount from the tower is NOT CHECKED (the folder path is `--runs`). Owner: the coordinator. Ruling: pending.
2. Who makes STATE/sweep-events.json (row N2) and STATE/bodies.json (the ticket bodies, the same input as tools/exit_facts.py --bodies): NOT CHECKED; this tool only reads them. Owner: the coordinator. Ruling: pending.
3. The junit classname layout of the real run (`test_x.Class` from N3c, plus the two older shapes): NOT CHECKED against a real file; AP3 pins the three shapes on a fixture. Owner: the coordinator. Ruling: pending.
4. Not run against the live KV, GitHub, Dum-E or the tower crontab (NOT CHECKED). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: hour and since from the stage clock event | engine/tests/test_g11_v1_n3a_build_results.py::Hour::test_hour_and_since_from_the_stage_clock_event
DoD-2 | AP2: named from the DoD lines | engine/tests/test_g11_v1_n3a_build_results.py::Named::test_named_from_the_dod_lines_and_none_means_not_checked
DoD-3 | AP3: pass, fail, skipped and missing | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_pass_fail_skipped_and_missing
DoD-4 | AP4: hostile junit files | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_hostile_junit_files_are_not_checked
DoD-5 | AP5: a junit file of another head | engine/tests/test_g11_v1_n3a_build_results.py::Results::test_a_junit_file_of_another_head_is_not_checked
DoD-6 | AP6: history excludes the current hour | engine/tests/test_g11_v1_n3a_build_results.py::History::test_history_excludes_the_current_hour_and_resets_on_a_new_since
DoD-7 | AP7: the caller reads the made file | engine/tests/test_g11_v1_n3a_build_results.py::History::test_the_caller_reads_the_made_file
DoD-8 | AP8: dry and atomic write | engine/tests/test_g11_v1_n3a_build_results.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_refuses_non_regular
DoD-9 | AP9: lines and exit codes | engine/tests/test_g11_v1_n3a_build_results.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback
DoD-10 | AP10: one cron line without --write | engine/tests/test_g11_v1_n3a_build_results.py::Cron::test_print_cron_one_line_without_write
DoD-11 | AP11: JOBS key and heartbeat wrapper | engine/tests/test_g11_v1_n3a_build_results.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
DoD-12 | AP12: the install doc | engine/tests/test_g11_v1_n3a_build_results.py::Doc::test_install_doc_has_one_cron_line_and_the_sections

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (reader, history and doc together, about 350 changed lines with tests); the stop writer is its own row NEW-N3b and the junit producer is row NEW-N3c (qa_run.sh; N3c first for live use, N3a can merge first)
Risk: data
Test cases:
1. hour and since come from the stage clock event | test: engine/tests/test_g11_v1_n3a_build_results.py::Hour::test_hour_and_since_from_the_stage_clock_event
2. named tests come from the DoD lines | test: engine/tests/test_g11_v1_n3a_build_results.py::Named::test_named_from_the_dod_lines_and_none_means_not_checked
3. junit from the QA run folder gives pass, fail, skipped and missing | test: engine/tests/test_g11_v1_n3a_build_results.py::Results::test_pass_fail_skipped_and_missing
4. hostile junit files are NOT CHECKED | test: engine/tests/test_g11_v1_n3a_build_results.py::Results::test_hostile_junit_files_are_not_checked
5. history leaves out the current hour and resets on a new window | test: engine/tests/test_g11_v1_n3a_build_results.py::History::test_history_excludes_the_current_hour_and_resets_on_a_new_since
6. the caller reads the made file | test: engine/tests/test_g11_v1_n3a_build_results.py::History::test_the_caller_reads_the_made_file
7. dry writes nothing, write is atomic | test: engine/tests/test_g11_v1_n3a_build_results.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_refuses_non_regular
8. summary, exit codes, no traceback | test: engine/tests/test_g11_v1_n3a_build_results.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback
9. print-cron prints one line without --write | test: engine/tests/test_g11_v1_n3a_build_results.py::Cron::test_print_cron_one_line_without_write
10. JOBS key and wrapper | test: engine/tests/test_g11_v1_n3a_build_results.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
