**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N5): the pickup queue producer gets its scheduled caller: a run wrapper `tools/pickup_queue_run.py` (like pickup_tick_run and queue_tick_run) with a lock, a stop file, a dry default, `--print-cron` (every 5 minutes), an install doc section and a heartbeat JOBS key `pickup_queue_run` whose name is the beat name the wrapper writes. The row turns nothing live: the queue file is written only while a file a person made exists.**

## Scope in and out

In: a new tool tools/pickup_queue_run.py (`main`, `cron_lines`, `real_run`), a new section "The queue run (row NEW-N5)" in docs/pickup-tick-install.md, one new entry in engine/bifrost/heartbeat.py `JOBS`, new tests engine/tests/test_g11_v1_pickup_queue_run.py, and the count pins listed in Open question 3 (existing-test edit needs a grant).
Facts (read on main c92ea03f, 03-12-2026):
1. tools/pickup_queue.py (#762, row 1962) is the only producer of the queue file that `pickup_tick_run --queue` reads. It has a `main(argv, reader, now, out)` (pickup_queue.py:103), a dry default and `--write FILE` (docstring lines 3-5; `check_target` :50, `write_list` :59), exit 0 or 2. Its `__main__` block (:143) has no heartbeat wrapper. A grep of engine/ and tools/ finds `pickup_queue` named only in tools/pickup_queue.py itself and tools/rework_prs.py: no run wrapper, no cron line, no install-doc cron line, no JOBS key calls it. The doc names it (docs/pickup-tick-install.md "The queue file (row 1962)") and ends "who runs this tool on the tower and when (no crontab line is given here)".
2. The wrappers to copy: tools/queue_tick_run.py (lock `DIR/queue-tick.lock`, one fixed command, `--send` only when a file `DIR/queue-tick.send` exists, `--print-cron` prints a mkdir comment and one line, TIMEOUT 540 under the cadence, the run line `queue-tick-run <ts Dubai> exit=<code> mode=<dry|send>`; queue_tick_run.py docstring and `real_run`) and tools/pickup_tick_run.py (`open_regular` :47, `real_run` :86, `cron_lines` :109 with `flock -n <STATE>/<name>.cron.lock timeout -k 10 600 ... >> LOGS/<name>.out 2>&1`, `main` :183, `__main__` :340-343 `heartbeat.run("pickup_tick_run", main, os.environ.get("BIFROST_HEARTBEATS"))`).
3. engine/bifrost/heartbeat.py: `JOBS` (:17) is a table {job: dict(interval, at, tz, schedule)}; `"pickup_tick_run": dict(interval=300, ... schedule="every 5 minutes")` is at :24; there is NO key for the queue producer. `heartbeat.run(job, fn, path)` (:232) writes one beat named `job` (ok for exit 0, fail for any other code or a raise; the raise is re-raised). A beat name that is not a JOBS key is never watched (`check` :260 loops over JOBS only).
4. The doc cron line for the tick is pinned by engine/tests/test_g11_v1_pickup_cadence.py (`CRON` regex needs `flock .*pickup_tick_run\.py`; exactly 1 match; interval 300 equals the `*/5` in the line). A new line that names `pickup_queue_run.py` does not match that regex.
5. Count pins on JOBS that a new key breaks: engine/tests/test_g11_heartbeat_jobs.py:31 (`len(heartbeat.JOBS) == 23`), engine/tests/test_g11_heartbeat_jobs_entry.py:46 (23), :49 (the exact set of names), :65 (`len(rows) == 23`). The name lists at test_g11_heartbeat_jobs_entry.py:36 and :100 only list jobs that get a fresh beat; they need no edit for a job with no beat (never_seen), and are NOT edited here.
6. The tick runs `*/5` already (pickup-tick-install.md "Install"); the queue file must be fresh before it. A queue line at minutes 1,6,11,... runs 1 to 4 minutes before each tick.
Out: tools/pickup_queue.py and tools/pickup_tick_run.py (unchanged), the queue rule, the plan file and the digest (row NEW-N6a and NEW-N6b), the sender, GitHub, Dum-E, the tower crontab and its python (installing the line is a person's act: NOT CHECKED which lines are installed).
Rule used: tools in this repo are DRY by default; a live write is behind a switch a PERSON makes (the file `STATE/pickup-queue.write`), never built or created by this row; a tick that cannot run is NOT CHECKED (exit 2), never "no change"; the cron line never carries the write switch.

## Numbered points

| AP1 | `python3 tools/pickup_queue_run.py --state-dir DIR [--checkout DIR] [--python PATH] [--queue-file FILE]` runs ONE command under `timeout 240`: `PYTHON CHECKOUT/tools/pickup_queue.py`, plus `--write QUEUEFILE` ONLY when the file `DIR/pickup-queue.write` exists (default QUEUEFILE = `DIR/pickup-queue.json`); without that file the command has no `--write` and writes nothing (dry) | 0 writes without the switch file | no layout | no layout | tests with a fake runner | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_dry_without_the_write_file_has_no_write_flag |
| AP2 | with the switch file present the command ends `--write <abs QUEUEFILE>`; the tool never creates, removes or edits the switch file, never opens the queue file itself, and passes the path through `os.path.abspath` | 1 `--write` only with the file | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_write_flag_only_while_the_switch_file_exists |
| AP3 | every line pickup_queue printed is printed unchanged, then one run line `pickup-queue-run <date time Dubai> exit=<code> mode=<dry\|write>`; a call that raises, times out, exits with a code other than 0 or 2, or prints nothing is `NOT CHECKED: pickup_queue did not run (<reason>)` plus the run line with exit=2, exit 2 | 1 run line per run | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_output_unchanged_run_line_and_not_checked_when_the_call_fails |
| AP4 | the exit is pickup_queue's own (0 ok, 2 NOT CHECKED); 2 for anything else; a held lock prints `pickup-queue-run busy: another run holds the lock, nothing done`, exit 0, nothing started; `--state-dir` that is not a folder is `REFUSED: --state-dir <path> is not a folder`, exit 2, nothing started; the stop file `DIR/pickup-queue.stop` (anything at that path, a link or FIFO included, never opened) prints `pickup-queue-run stopped: <path> is present, nothing run`, exit 0, nothing started | "exit as named" | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Lock::test_held_lock_missing_folder_and_stop_file |
| AP5 | hostile files: the lock path or the switch file being a link, FIFO or folder is refused (lstat, then O_NONBLOCK\|O_NOFOLLOW, then S_ISREG on the fd): the lock gives `NOT CHECKED: pickup_queue did not run (lock file not usable: <ErrorName>)` exit 2; a switch file that is not a plain file counts as ABSENT (dry), never opened blocking; the run never hangs and prints no traceback; KeyboardInterrupt and SystemExit propagate | 0 hangs, 0 tracebacks | no layout | no layout | tests with a real FIFO and a symlink in a temp folder | engine/tests/test_g11_v1_pickup_queue_run.py::Hostile::test_fifo_and_link_in_place_of_lock_or_switch_never_hang |
| AP6 | `--print-cron` prints exactly two lines: a comment `# once, by hand, before installing the line below: mkdir -p LOGS` and `1-56/5 * * * * flock -n STATE/pickup-queue.cron.lock timeout -k 10 240 PYTHON CHECKOUT/tools/pickup_queue_run.py --state-dir STATE --checkout CHECKOUT [--queue-file F] >> LOGS/pickup-queue.out 2>&1`; it installs and writes nothing, opens no KV, and the line never names the switch file or any write flag | 2 lines, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Cron::test_print_cron_two_lines_every_5_minutes_never_a_write_flag |
| AP7 | heartbeat: the `__main__` block calls `heartbeat.run("pickup_queue_run", main, os.environ.get("BIFROST_HEARTBEATS"))`; `heartbeat.JOBS["pickup_queue_run"] == dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes")`; the key equals the string in the `heartbeat.run` call (read from the source) and the cron cadence of AP7 (every 5 minutes = 300 s) equals the interval | 1 key, 3 names equal | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_jobs_key_equals_the_beat_name_and_the_cron_interval |
| AP8 | the install doc docs/pickup-tick-install.md gets a section that names `tools/pickup_queue_run.py`, the exact `*/5`-style line of AP7 (one 4-space indented line), the switch file `STATE/pickup-queue.write` and who makes it (a person), the stop file, the run line, the exit codes, the beat name and the NOT CHECKED list; the one line of the tick section (`*/5 ... pickup_tick_run.py`, 1 match) and its test stay green; the sentence "No heartbeat entry exists for this job" of the tick section is left as it is (it is about the tick's own wrapper text; Open question 4) | doc section present, 0 other doc lines changed | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Doc::test_doc_has_the_section_and_the_one_cron_line_and_the_tick_line_is_unchanged |
| AP9 | nothing live: the module imports no sender, notifier or digest, opens no KV itself (pickup_queue does, in its own process), runs no other tool than `pickup_queue.py`, never builds `--apply`, `--send` or a plan flag, and sets no environment variable | 0 sends | no layout | no layout | tests (source read plus the command list of the fake runner) | engine/tests/test_g11_v1_pickup_queue_run.py::Dry::test_nothing_live_in_the_wrapper |
| AP10 | the 4 JOBS count pins move from 23 to 24 and the name set gains `pickup_queue_run` (the only edits to existing tests; each needs a grant), and `pickup_queue.py`, `pickup_tick_run.py` and their tests are byte for byte unchanged | 0 other diff lines | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_only_the_count_pins_changed_and_the_two_tools_are_unchanged |

## Words

New printed words (engine text, no ticket wording): `pickup-queue-run <date time Dubai> exit=<code> mode=<dry|write>`; `pickup-queue-run busy: another run holds the lock, nothing done`; `pickup-queue-run stopped: <path> is present, nothing run`; `REFUSED: --state-dir <path> is not a folder`; `NOT CHECKED: pickup_queue did not run (<reason>)` (the reason is a short text or an exception class name, never a traceback). The cron comment is the existing form of the other wrappers.

## Source of truth

tools/pickup_queue.py (`main`, `write_list`, exit codes), tools/queue_tick_run.py and tools/pickup_tick_run.py (the wrapper shape), engine/bifrost/heartbeat.py (`JOBS`, `run`), docs/pickup-tick-install.md, engine/tests/test_g11_v1_pickup_cadence.py, engine/tests/test_g11_heartbeat_jobs.py, engine/tests/test_g11_heartbeat_jobs_entry.py, the V1 re-run list item N5.
First cited fact: pickup_queue.py:103 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The files are tools/, docs/, engine/bifrost/heartbeat.py and tests; no .github/ file is touched.

## Open questions

1. Who creates `STATE/pickup-queue.write` and when: a person after 3 clean dry runs (the tick's rule); the queue file is a local file, not a KV or GitHub write, but the tick reads it, so the same person-switch is used. NOT CHECKED which file path the tower uses for STATE. Owner: the coordinator. Ruling: pending.
2. The minute `1-56/5` is a proposal so the queue is fresh before the tick (`*/5`); the tower crontab and its timezone are NOT CHECKED; a queue run that overlaps another `*/5` line only costs a read. Owner: the coordinator. Ruling: pending.
3. Existing-test edit needs a grant: engine/tests/test_g11_heartbeat_jobs.py:31, engine/tests/test_g11_heartbeat_jobs_entry.py:46, :49, :65 (23 to 24, the name set). Another row that adds a JOBS key in the same week moves these numbers too; the merge order decides the final count (the filer of the rows). Owner: the coordinator. Ruling: pending.
4. An empty Ready list is `pickup_queue` exit 2 ("no ready row in the KV"), so the beat is `fail` while nothing is Ready; a `fail` beat is not "missing" (heartbeat.check), but the heartbeat panel shows red. Whether to make the empty list exit 0 is a change of pickup_queue.py and is NOT in this row (needs the pipeline lead). Owner: the coordinator. Ruling: pending.
5. Which python opens the KV (the tower python): NOT CHECKED; the wrapper passes `--python`. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: no write flag without the switch file | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_dry_without_the_write_file_has_no_write_flag
DoD-2 | AP2: the write flag only while the switch file exists | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_write_flag_only_while_the_switch_file_exists
DoD-3 | AP3: output unchanged, run line, NOT CHECKED on a failed call | engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_output_unchanged_run_line_and_not_checked_when_the_call_fails
DoD-4 | AP4: lock, missing folder, stop file, exit codes | engine/tests/test_g11_v1_pickup_queue_run.py::Lock::test_held_lock_missing_folder_and_stop_file
DoD-5 | AP5: FIFO and link never hang | engine/tests/test_g11_v1_pickup_queue_run.py::Hostile::test_fifo_and_link_in_place_of_lock_or_switch_never_hang
DoD-6 | AP6: --print-cron, two lines, no write flag | engine/tests/test_g11_v1_pickup_queue_run.py::Cron::test_print_cron_two_lines_every_5_minutes_never_a_write_flag
DoD-7 | AP7: the JOBS key equals the beat name and the cron interval | engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_jobs_key_equals_the_beat_name_and_the_cron_interval
DoD-8 | AP8: the doc section and the unchanged tick line | engine/tests/test_g11_v1_pickup_queue_run.py::Doc::test_doc_has_the_section_and_the_one_cron_line_and_the_tick_line_is_unchanged
DoD-9 | AP9: nothing live in the wrapper | engine/tests/test_g11_v1_pickup_queue_run.py::Dry::test_nothing_live_in_the_wrapper
DoD-10 | AP10: only the count pins changed, the two tools unchanged | engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_only_the_count_pins_changed_and_the_two_tools_are_unchanged

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (a wrapper of about 150 lines, one JOBS line, one doc section and the tests; no second tool)
Risk: none
Test cases:
1. dry without the switch file has no write flag | test: engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_dry_without_the_write_file_has_no_write_flag
2. the write flag only while the switch file exists | test: engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_write_flag_only_while_the_switch_file_exists
3. output unchanged, run line, NOT CHECKED when the call fails | test: engine/tests/test_g11_v1_pickup_queue_run.py::Run::test_output_unchanged_run_line_and_not_checked_when_the_call_fails
4. a held lock, a missing folder and the stop file | test: engine/tests/test_g11_v1_pickup_queue_run.py::Lock::test_held_lock_missing_folder_and_stop_file
5. FIFO and link never hang | test: engine/tests/test_g11_v1_pickup_queue_run.py::Hostile::test_fifo_and_link_in_place_of_lock_or_switch_never_hang
6. --print-cron prints two lines and no write flag | test: engine/tests/test_g11_v1_pickup_queue_run.py::Cron::test_print_cron_two_lines_every_5_minutes_never_a_write_flag
7. the JOBS key equals the beat name and the cron interval | test: engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_jobs_key_equals_the_beat_name_and_the_cron_interval
8. the doc section is there and the tick line is unchanged | test: engine/tests/test_g11_v1_pickup_queue_run.py::Doc::test_doc_has_the_section_and_the_one_cron_line_and_the_tick_line_is_unchanged
9. nothing live in the wrapper | test: engine/tests/test_g11_v1_pickup_queue_run.py::Dry::test_nothing_live_in_the_wrapper
10. only the count pins changed | test: engine/tests/test_g11_v1_pickup_queue_run.py::Jobs::test_only_the_count_pins_changed_and_the_two_tools_are_unchanged
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
