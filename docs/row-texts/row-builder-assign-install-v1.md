**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N14b): `tools/builder_assign_tick.py` writes a heartbeat when it runs, reads `--builders` safely, and `docs/builder-assign-tick-install.md` says how it is run (by the pickup caller or by hand, dry by default, with one example line from `--print-cron`) and why it has NO heartbeat JOBS key; nothing is installed and `--apply` stays refused until the tower wires a notifier.**

## Scope in and out

In: tools/builder_assign_tick.py (`main`, `_builders`, the `__main__` block, new `--print-cron`), a new doc docs/builder-assign-tick-install.md, new tests engine/tests/test_g11_v1_builder_assign_install.py.
Facts (read on main c92ea03f, 03-12-2026):
1. The tool ends with `sys.exit(main())` (builder_assign_tick.py:115-116): it writes no beat; there is no doc and no JOBS key (heartbeat.py JOBS has 23 keys, none named builder_assign_tick). `heartbeat.UNSCHEDULED = ()` (heartbeat.py:43) and a tick named in UNSCHEDULED makes `heartbeat_tick` print "NOT CHECKED: <job>: no schedule" (heartbeat_notify.py:139): adding the tool there would make every heartbeat_tick run exit 2.
2. The tool needs `tickets` as positional arguments (`nargs="+"`, :54), and, for the pickup plan, `--head <full main sha>` and `--quote "<pickup words and time>"` (:56-57, :92-96): both change on every pick, so no fixed cron line can carry them. The tickets come from the pickup plan (docstring :2-3).
3. Dry is the default: `--apply` without an injected `notify` prints `NOT_WIRED` = "NOT CHECKED: --apply needs a notifier (none is wired in this tool), nothing written" and exits 2 (:20, :66-68); the tool installs no notifier (docstring :9). Exit: 0 report printed with nothing NOT CHECKED, 2 anything NOT CHECKED (:112).
4. `_builders(path)` reads `--builders` with a plain `open` and `json.load`, catching only OSError and ValueError (:23-31): a FIFO blocks the run, a 70 MB file is read whole, nested JSON raises RecursionError (traceback). `exit_tick._load` (exit_tick.py:226) is the safe reader on main.
5. test_builder_assign_tool.py:103 pins that the tool source holds no "subprocess"; test_builder_assign_driver.py:161 the same for the driver. This row adds no subprocess.
6. Other cron lines on main follow `flock -n LOCK timeout -k 10 120 PY TOOL ... >> LOG 2>&1` (heartbeat_tick.py:37).
Out: a JOBS key and UNSCHEDULED entry for this tool (see the rule), a scheduled caller of the tool (the pickup caller owns the tickets, head and quote: NOT CHECKED), a notifier or sender, the KV write (unchanged), engine/bifrost/builder_assign.py, the `--outbox` Team order (row 1959, unchanged).
Rule used: a tool run on demand gets a beat (so a run is seen) but not an interval (a made-up interval would escalate "late" for a job nobody schedules); the printed example line is dry and never `--apply`.

## Numbered points

| AP1 | running the file as a script writes ONE beat for job `builder_assign_tick`: ok for exit 0, fail for exit 2, through `heartbeat.run("builder_assign_tick", main, os.environ.get("BIFROST_HEARTBEATS"))`; the process exit code is unchanged; with the env unset nothing is written | 1 beat | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_a_run_writes_one_beat_and_keeps_the_exit_code |
| AP2 | `heartbeat.JOBS` and `heartbeat.UNSCHEDULED` are NOT changed: there is no `builder_assign_tick` key and UNSCHEDULED stays `()`, so `heartbeat_tick` does not list the tool | "no key" | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_no_jobs_key_and_no_unscheduled_entry |
| AP3 | `--print-cron --state-dir DIR --heartbeats FILE TICKET... [--head SHA --quote TEXT] [--builders FILE] [--python P] [--checkout C] [--logs-dir L]` prints a `mkdir -p` comment and ONE EXAMPLE line `BIFROST_HEARTBEATS=FILE flock -n DIR/builder-assign.cron.lock timeout -k 10 120 P C/tools/builder_assign_tick.py TICKET... --head SHA --quote TEXT [--builders FILE] >> L/builder-assign.out 2>&1` with a leading `# example, run on demand, not a schedule:` comment; shell-quoted, writes nothing, never carries `--apply` or `--outbox` | 2 lines + comment, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_prints_a_dry_example_and_writes_nothing |
| AP4 | `--print-cron` without `--state-dir` or `--heartbeats` or any ticket, or without `--head` and `--quote`, is REFUSED "REFUSED: --print-cron needs --state-dir, --heartbeats, a ticket, --head and --quote", exit 2; the line has no time fields a person could mistake for a schedule (it begins with the example comment and the env, not five cron fields) | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_refuses_missing_parts_and_is_not_a_schedule |
| AP5 | `--builders` that is a FIFO, a directory, a symlink, 70 MB, bad UTF-8, NaN, nested JSON 100000 deep (RecursionError) or a non-list is "NOT CHECKED" with the existing builder-list text, exit 2, no traceback, no hang, nothing written; KeyboardInterrupt and SystemExit propagate | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_unsafe_builders_files_are_not_checked |
| AP6 | a good builders file reads as before (same list, same JSON report on a fake KV) | "same report" | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_good_builders_file_reads_as_before |
| AP7 | `--apply` stays REFUSED without an injected notifier: `NOT_WIRED`, exit 2, nothing written, and the printed example line has no `--apply` | "refused" | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Gate::test_apply_stays_refused_and_is_never_in_the_example |
| AP8 | docs/builder-assign-tick-install.md has: what one run does (dry JSON report, `builder` field only, no session, no stage move, never `owner`), the inputs (tickets from the pickup plan, `--head`, `--quote`, `--builders`), exit codes, the beat (job `builder_assign_tick`, ok for 0, fail for 2) and WHY there is no JOBS key (on demand: no interval), `--print-cron` and its example line, the live step (`--apply` needs the tower to wire a notifier; a person decides; not in this repo), removal, NOT CHECKED (the caller of the tool, the notifier, the tower python for the KV) | "words present" | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_install_doc_pins |
| AP9 | the doc's example line equals the printed one and the doc has no `--apply` inside a code block | "equal, dry" | no layout | no layout | tests | engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_doc_example_equals_the_printed_line_and_is_dry |

## Words

New printed words: (1) "REFUSED: --print-cron needs --state-dir, --heartbeats, a ticket, --head and --quote" (NEEDS JARVIS) (stdout, exit 2); (2) the printed comment line "# example, run on demand, not a schedule:" (NEEDS JARVIS). Everything else is existing text (`NOT_WIRED`, the builder-list NOT CHECKED).

## Source of truth

tools/builder_assign_tick.py, tools/exit_tick.py (_load), engine/bifrost/heartbeat.py (JOBS, UNSCHEDULED, run), engine/bifrost/heartbeat_notify.py (not_checked_of), engine/tests/test_builder_assign_tool.py, engine/tests/test_g11_v1_jobs_c2.py (unscheduled is empty).
First cited fact: builder_assign_tick.py:115 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools/, docs/ and engine/tests/ only, nothing under .github/). Switch that stays off: `--apply` (needs a notifier the tower wires, not in this repo); the example line is dry.

## Open questions

1. DECISION FOR THE LEAD: the V1 list asks for a heartbeat JOBS key for this tool. This row does NOT add one: the tool has no schedule (head and quote change per pick), a made-up interval makes the panel call it late and a UNSCHEDULED entry makes heartbeat_tick exit 2 for ever. If a scheduled caller is built later, that row adds the JOBS key with the caller's own interval; adding a key now needs an edit of the exact-set pin in test_g11_heartbeat_jobs_entry.py:49 (existing-test edit needs a grant) and a grant with its WO id. NOT CHECKED: which caller will run the tool. Owner: the coordinator. Ruling: pending.
2. Who calls the tool with tickets, head and quote: NOT CHECKED (the pickup caller, a later row, or by hand). The doc says "by the pickup caller or by hand". Owner: the coordinator. Ruling: pending.
3. The tower python path, the KV and the notifier are NOT CHECKED. Owner: the coordinator. Ruling: pending.
4. Order: if NEW-N3 also edits the JOBS exact-set pin, the two rows touch different files (this row touches no JOBS pin), so no order is needed. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: a run writes one beat and keeps the exit code | engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_a_run_writes_one_beat_and_keeps_the_exit_code
DoD-2 | AP2: no JOBS key and no UNSCHEDULED entry | engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_no_jobs_key_and_no_unscheduled_entry
DoD-3 | AP3: --print-cron prints a dry example and writes nothing | engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_prints_a_dry_example_and_writes_nothing
DoD-4 | AP4: missing parts are refused and the line is not a schedule | engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_refuses_missing_parts_and_is_not_a_schedule
DoD-5 | AP5: unsafe builders files are NOT CHECKED | engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_unsafe_builders_files_are_not_checked
DoD-6 | AP6: a good builders file reads as before | engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_good_builders_file_reads_as_before
DoD-7 | AP7: --apply stays refused | engine/tests/test_g11_v1_builder_assign_install.py::Gate::test_apply_stays_refused_and_is_never_in_the_example
DoD-8 | AP8: the install doc pins | engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_install_doc_pins
DoD-9 | AP9: the doc example equals the printed line and is dry | engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_doc_example_equals_the_printed_line_and_is_dry

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (a beat wrapper, one safe read, one example printer and one doc; about 50 changed lines of code, 9 tests)
Risk: none
Test cases:
1. a run writes one beat and keeps the exit code | test: engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_a_run_writes_one_beat_and_keeps_the_exit_code
2. no JOBS key and no UNSCHEDULED entry | test: engine/tests/test_g11_v1_builder_assign_install.py::Beat::test_no_jobs_key_and_no_unscheduled_entry
3. --print-cron prints a dry example and writes nothing | test: engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_prints_a_dry_example_and_writes_nothing
4. missing parts are refused | test: engine/tests/test_g11_v1_builder_assign_install.py::Cron::test_print_cron_refuses_missing_parts_and_is_not_a_schedule
5. unsafe builders files are NOT CHECKED | test: engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_unsafe_builders_files_are_not_checked
6. a good builders file reads as before | test: engine/tests/test_g11_v1_builder_assign_install.py::Hostile::test_good_builders_file_reads_as_before
7. --apply stays refused | test: engine/tests/test_g11_v1_builder_assign_install.py::Gate::test_apply_stays_refused_and_is_never_in_the_example
8. the install doc pins | test: engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_install_doc_pins
9. the doc example equals the printed line and is dry | test: engine/tests/test_g11_v1_builder_assign_install.py::Doc::test_doc_example_equals_the_printed_line_and_is_dry
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
