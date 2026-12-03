**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N8a): `tools/rework_notify.py` (row 1971 piece c) gets its scheduled wrapper `tools/rework_notify_run.py`, a cron line printed by `--print-cron`, an install doc, a heartbeat key, and a sender seam. No live sender is added and nothing sends.**

## Scope in and out

In: new tools/rework_notify_run.py (`main`, `paths`, `cron_lines`), new doc docs/rework-notify-install.md, engine/bifrost/heartbeat.py (`JOBS`), new tests engine/tests/test_g11_v1_n8a_rework_notify_run.py. The wrapper follows tools/rework_tick_run.py (lock, stop file, one summary line, run log, `--print-cron`, `heartbeat.run`).
Facts (read on main c92ea03f, 03-12-2026):
- tools/rework_notify.py reads the outbox file read-only and tells the lead of each open REWORK_JOB row once per ticket and head: `main(argv, sender=None, con=None, now=None)` (rework_notify.py:58). Without `--apply` it prints `would send to <lead>: <text>` and sends nothing (:5, :76-80). With `--apply` and no sender or no connection it prints `NOT CHECKED: --apply needs a sender and a connection, nothing sent` and exits 2 (:72-74). A sent NOTIFY row for the ticket, lead and head is the record, so a rerun tells nobody twice (:53-56). Exit 0 done, 2 NOT CHECKED (:8).
- The tool's own docstring says "LIMIT: a live sender and the cron line are NOT CHECKED, nothing here is installed" (:9). No caller, no cron line, no install doc and no heartbeat key exist for it: `grep rework_notify` finds only tools/rework_notify.py and its tests; docs/rework-tick-install.md does not name it.
- The sender is `sender(to, text, key)` and raises on failure (engine/bifrost/notifier.py:4); `notifier.open_outbox(path)` opens or makes the outbox file (notifier.py:34). A real sender does not exist in the repo (tools/heartbeat_tick.py:7 says the same for its own sender).
- The outbox file is written only by `rework_tick.py --kv --apply --outbox FILE` (rework_tick.py:15). Row NEW-N8b makes the wrapper write `STATE/rework-outbox.sqlite`; this row reads the same name. Before the first apply run the file does not exist and `rework_notify.py` would exit 2 on it (open_regular raises, rework_notify.py:29).
- `heartbeat.run(job, main, path)` writes the beat (heartbeat.py:232); the test engine/tests/test_g11_heartbeat_jobs.py (test_every_watched_tool_is_wrapped_in_heartbeat_run, :38-47) requires every JOBS key that is a tool to name tools/<key>.py with `heartbeat.run("<key>", main, os.environ.get("BIFROST_HEARTBEATS"))` in its last block. `JOBS` has 23 keys (test_g11_heartbeat_jobs.py:31).
Out: any real sender (an owner and a later row: row NEW-N13 has the same gap for the heartbeat sender), the producer of the outbox (row NEW-N8b), editing tools/rework_notify.py, installing the cron line, the tower.
Rule used: dry by default; live only behind a state file a PERSON creates AND an injected sender; a run that cannot send is NOT CHECKED, never "sent".
Switch that stays OFF: `STATE/rework-notify.send` is not created by code or by the doc steps; and without a sender injected into `main(..., sender=)` the file alone still sends nothing (exit 2).

## Numbered points

| AP1 | the wrapper runs `rework_notify.main(["--outbox", STATE/rework-outbox.sqlite])` (no `--apply`) in the same process, prints every `would send to ...` line unchanged, then ONE summary line `rework-notify-run <date time Dubai> mode=dry would=<n> not_checked=<n> exit=<code>`, appends one json line to `STATE/rework-notify-runs.jsonl`, exits with the tool's exit | 1 summary line, 0 sends | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_dry_run_prints_would_send_lines_and_one_summary |
| AP2 | an outbox file that does not exist yet (no apply run so far) is not an error: the line `rework-notify-run <ts> mode=dry outbox=absent would=0 not_checked=0 exit=0`, exit 0, `rework_notify` is not called | exit 0 | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_an_absent_outbox_file_is_nothing_to_do |
| AP3 | the seam: `main(argv, run=None, now=None, out=print, sender=None)`; only when `STATE/rework-notify.send` is a regular file AND `sender` is not None the wrapper opens `notifier.open_outbox(outbox)` and calls `rework_notify.main([... "--apply"], sender=sender, con=con)`, then closes the connection (also when the call raises); mode in the line is `send` | 1 `--apply` call | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_and_an_injected_sender_apply_through_the_tool |
| AP4 | the send file with NO sender (always the case from the shell, `__main__` injects none) is `NOT CHECKED: rework-notify.send is set but no sender is wired, dry`, the run goes on dry, exit 2, `notifier.open_outbox` is not called, 0 sends | exit 2, 0 sends | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_without_a_sender_is_not_checked_and_dry |
| AP5 | a sender that raises or returns failure for one ticket is a NOT CHECKED line from the tool and exit 2; the next run tries that ticket again and a ticket already sent gets no second message (the NOTIFY row is the record) | 1 message per ticket and head | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_a_failed_send_is_retried_and_a_sent_one_is_not_repeated |
| AP6 | the stop file `STATE/rework-notify.stop` (anything at that path) prints `rework-notify-run stopped: <path> is present, nothing run`, logs mode `stopped`, exit 0, calls nothing; a held lock `STATE/rework-notify.lock` prints `rework-notify-run busy: another run holds the lock, nothing done`, exit 0; `--state-dir` not a folder is `REFUSED: --state-dir <path> is not a folder`, exit 2 | 0 calls | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Guards::test_stop_lock_and_bad_state_dir |
| AP7 | `--print-cron --state-dir STATE [--checkout DIR] [--python PATH] [--logs-dir DIR]` prints two lines (the `mkdir -p LOGS` comment and `*/10 * * * * flock -n STATE/rework-notify.cron.lock timeout -k 10 540 PYTHON CHECKOUT/tools/rework_notify_run.py --state-dir STATE >> LOGS/rework-notify.out 2>&1`), writes nothing, never carries the send file name | 2 lines, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Cron::test_print_cron_prints_two_lines_and_never_the_switch |
| AP8 | `heartbeat.JOBS` gets `"rework_notify_run": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes")`; the tool ends with `sys.exit(heartbeat.run("rework_notify_run", main, os.environ.get("BIFROST_HEARTBEATS")))` and the existing wrapped-tools test finds it | "key present" | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Jobs::test_rework_notify_run_is_a_watched_job |
| AP9 | hostile input: the outbox path a FIFO, a folder or a symlink, a 70 MB file, a file that is not sqlite, a payload with bad UTF-8, NaN or nested json 100 levels deep, a `rework_notify.main` that raises RecursionError: one `NOT CHECKED: rework notify did not complete (<reason>)` line, exit 2, no traceback, no hang; KeyboardInterrupt and SystemExit propagate | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Hostile::test_bad_outbox_is_one_not_checked_line_and_interrupts_propagate |
| AP10 | the install doc docs/rework-notify-install.md: what one run does, the two state files (stop, send), that no sender exists in the repo and the send file alone sends nothing, the cron line from `--print-cron`, the order (the tick writes the outbox only with its own switch), what NOT CHECKED means; no person names | "doc test passes" | no layout | no layout | tests | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Doc::test_install_doc_says_no_sender_and_names_the_files |

## Words

New printed words (all in tools/rework_notify_run.py):
1. `rework-notify-run <date time Dubai> mode=<dry|send> [outbox=absent] would=<n> not_checked=<n> exit=<code>`.
2. `rework-notify-run stopped: <path> is present, nothing run`.
3. `rework-notify-run busy: another run holds the lock, nothing done`.
4. `NOT CHECKED: rework-notify.send is set but no sender is wired, dry`.
5. `NOT CHECKED: rework notify did not complete (<reason>)`.
6. `REFUSED: --state-dir <path> is not a folder`.
The `would send to ...` lines are the tool's own and stay unchanged.

## Source of truth

tools/rework_notify.py (main, _read, _done, MESSAGE), engine/bifrost/notifier.py (open_outbox, notify, sender contract), tools/rework_tick_run.py (the wrapper pattern), tools/pickup_tick_run.py (open_regular, DUBAI), engine/bifrost/heartbeat.py (JOBS, run), engine/tests/test_g11_v1_rework_consumer.py (fakes), docs/rework-tick-install.md.
First cited fact: rework_notify.py:58 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools, engine and docs files only; nothing under .github/).

## Open questions

1. Existing-test edits that need a grant (the coordinator's WO id): engine/tests/test_g11_heartbeat_jobs.py:31 (23 -> 24) and :40 (the watched-tools count 19 -> 20), engine/tests/test_g11_heartbeat_jobs_entry.py:46, :65 (23 -> 24) and :49 (key set). If row NEW-N8b merges first the numbers are one higher. Owner: the coordinator. Ruling: pending.
2. Who writes the real sender and where it is loaded (an env variable naming a function, a module in the tower checkout, or Dum-E): NOT CHECKED, no sender code exists; the default in this row is injection only, so a person cannot turn sending on by a file alone. Needs the owner (shared with row NEW-N13). Owner: the coordinator. Ruling: pending.
3. The `--apply` run of the tick writes the outbox; until a person creates `rework-tick.apply` (row NEW-N8b) the wrapper here only ever prints `outbox=absent`. Owner: the coordinator. Ruling: pending.
4. Cron minute and the tower python, crontab, timezone: NOT CHECKED (no tower access). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: dry run prints the tool's lines and one summary | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_dry_run_prints_would_send_lines_and_one_summary
DoD-2 | AP2: an absent outbox is nothing to do | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_an_absent_outbox_file_is_nothing_to_do
DoD-3 | AP3: send file plus an injected sender applies through the tool | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_and_an_injected_sender_apply_through_the_tool
DoD-4 | AP4: the send file with no sender is NOT CHECKED and dry | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_without_a_sender_is_not_checked_and_dry
DoD-5 | AP5: a failed send is retried, a sent one not repeated | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_a_failed_send_is_retried_and_a_sent_one_is_not_repeated
DoD-6 | AP6: stop, lock and a bad state dir | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Guards::test_stop_lock_and_bad_state_dir
DoD-7 | AP7: the cron line is printed and never carries the switch | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Cron::test_print_cron_prints_two_lines_and_never_the_switch
DoD-8 | AP8: rework_notify_run is a watched job | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Jobs::test_rework_notify_run_is_a_watched_job
DoD-9 | AP9: a bad outbox is one NOT CHECKED line | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Hostile::test_bad_outbox_is_one_not_checked_line_and_interrupts_propagate
DoD-10 | AP10: the install doc | engine/tests/test_g11_v1_n8a_rework_notify_run.py::Doc::test_install_doc_says_no_sender_and_names_the_files

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (wrapper, doc and the JOBS key are one deliverable of about 300 changed lines; the sender seam is a few lines of the wrapper)
Risk: data
Test cases:
1. a dry run prints the would-send lines and one summary | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_dry_run_prints_would_send_lines_and_one_summary
2. an absent outbox file is nothing to do | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Dry::test_an_absent_outbox_file_is_nothing_to_do
3. the send file plus an injected sender applies through the tool | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_and_an_injected_sender_apply_through_the_tool
4. the send file with no sender is NOT CHECKED and dry | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_send_file_without_a_sender_is_not_checked_and_dry
5. a failed send is retried and a sent one not repeated | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Send::test_a_failed_send_is_retried_and_a_sent_one_is_not_repeated
6. stop file, held lock and a bad state dir | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Guards::test_stop_lock_and_bad_state_dir
7. the printed cron line never carries the switch | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Cron::test_print_cron_prints_two_lines_and_never_the_switch
8. rework_notify_run is in JOBS with interval 600 | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Jobs::test_rework_notify_run_is_a_watched_job
9. a bad outbox is one NOT CHECKED line, interrupts propagate | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Hostile::test_bad_outbox_is_one_not_checked_line_and_interrupts_propagate
10. the install doc says no sender and names the files | test: engine/tests/test_g11_v1_n8a_rework_notify_run.py::Doc::test_install_doc_says_no_sender_and_names_the_files
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
