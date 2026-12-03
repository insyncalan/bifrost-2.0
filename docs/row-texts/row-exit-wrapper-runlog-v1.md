**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N1b): exit_tick_run passes the run log, the KV switch and the outbox file to exit_tick (and optionally --db), so the hourly wrapper drives the exit check from the real signal and the facts file the facts producer writes; no exit-tickets.json producer is built, the tool makes its own tickets.**

## Scope in and out

In: tools/exit_tick_run.py (`build_command`, `_main` flags, `cron_lines`), docs/exit-tick-install.md (text only), new tests.
Facts (read on main c92ea03f, 03-12-2026):
1. `build_command(python, apply, state_dir, tickets, facts)` (tools/exit_tick_run.py:103-106) builds only `exit_tick.py --tickets T --facts F --done DIR/exit-done.json [--apply]`. The wrapper has no `--runlog`, `--db`, `--kv` or `--outbox` flag (argparse, tools/exit_tick_run.py:147-157). Its docstring says so: "this wrapper passes no --runlog or --db yet" (docstring line 12). So an allowed `--apply` always ends REFUSED, exit 2.
2. `exit_tick.py` already builds the tickets itself: `--runlog FILE --db LEDGER` replaces `--tickets` (tools/exit_tick.py:14-15, 171-205, `tickets_from_runlog`), and row NEW-N1a adds `--kv --runlog FILE --outbox FILE`. So an `exit-tickets.json` file is not needed and no producer is built for it: a second producer would be a second copy of the stage and signal rules. The default `--tickets DIR/exit-tickets.json` stays for the old path.
3. The facts file: the wrapper's default `--facts` is DIR/exit-facts.json (tools/exit_tick_run.py:149, 207); that is the file `tools/exit_facts.py --out` writes (docs/exit-facts-install.md "Run it": `--out STATE/exit-facts.json --write`). Nothing schedules exit_facts. Its inputs `--gh-facts DIR` (tools/gh_facts_collect.py) and `--bodies FILE` (no producer, docs/exit-facts-install.md "Limits") are other rows.
4. Existing tests pin the wrapper: engine/tests/test_exit_tick_run.py:144-146 calls `build_command("python3", False, "S", "S/t.json", "S/f.json")` with 5 positional arguments and expects `cmd[:2] == [python3, TOOL]` and `--apply` last for apply; :130-137 pins `--done`, `--facts`, `--tickets` absolute. The docstring of the wrapper must keep the text `Without --db, exit_tick has no writer` (engine/tests/test_g11_v1_exit_text.py:17). The install doc must keep `heartbeat.JOBS` lists `exit_tick_run` (engine/tests/test_g11_v1_jobs_c1.py:66-72). New parameters therefore go after the five and default to the old behaviour; no existing test line is edited.
5. docs/exit-tick-install.md:16-18 still says "No BUILD_EXIT_CHECKED writer is named yet. `--apply` writes nothing and exits 2" and ":18" is stale since row 1968 (V1 re-run finding).
6. `heartbeat.JOBS` already has `exit_tick_run` (hourly, minute 14, engine/bifrost/heartbeat.py:25); this row adds no job key and no interval.
7. The KV mode needs the tower python (nats-py): `--python` already exists on the wrapper; the doc names `~/wo/venv/bin/python` as kv_ledger.open_live does (engine/bifrost/kv_ledger.py:381-383). Not run on the tower: NOT CHECKED.
Out: exit_tick itself (row NEW-N1a), exit_facts scheduling and its two inputs, the heartbeat keys, installing anything, the tower crontab.
Rule used: the wrapper never turns anything live: `--apply` stays refused until the run log ends with 3 clean dry runs, and only a person types `--apply` into a crontab; `--print-cron` never prints `--apply`; the switch that stays off is the `--apply` flag itself.

## Numbered points

| AP1 | new flags `--runlog FILE`, `--kv`, `--db FILE`, `--outbox FILE` (paths made absolute like `--facts`); with `--kv` the command is `exit_tick.py --kv --runlog R --facts F --done D --outbox O` (+ `--apply`); with `--db` it is `--runlog R --db B --facts F --done D` (+ `--apply`); the dry and the apply command differ only by `--apply` | "commands as listed" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_kv_and_db_commands_carry_the_new_flags |
| AP2 | with none of the new flags the command is exactly as before (`--tickets T --facts F --done D`), and `build_command` called with the old 5 arguments gives the old list | "old list" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_old_command_is_unchanged |
| AP3 | bad mixes are REFUSED, exit 2, nothing run and nothing logged as a run: `--kv` with `--db`; `--runlog` with neither `--kv` nor `--db`; `--kv` or `--db` without `--runlog`; `--runlog` together with `--tickets`; `--outbox` without `--kv` | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Args::test_bad_flag_mixes_are_refused |
| AP4 | the default `--outbox` is DIR/exit-outbox.db when `--kv` is given and `--outbox` is not | "default path" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_default_outbox_is_in_the_state_dir |
| AP5 | the 3-clean-dry-runs gate, the stop file, the lock, the summary parse and the run line are unchanged for the new modes (an `--apply --kv` with fewer than 3 clean dry runs is REFUSED, exit 2, and the runner is never called) | REFUSED, 0 runner calls | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Gate::test_apply_kv_without_3_clean_dry_runs_never_calls_the_runner |
| AP6 | `--print-cron` with the new flags prints the same two lines with the flags in the command (`--kv --runlog R` etc.), never `--apply`; without them the two lines are as before; `--print-cron --apply` is still REFUSED | "cron lines" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Cron::test_print_cron_carries_the_flags_and_never_apply |
| AP7 | hostile paths: a `--runlog` that is a FIFO, a symlink or missing makes the TOOL answer NOT CHECKED (exit 2); the wrapper turns exit 2 with a summary into its run line and exit 2, never a traceback; a runner that raises is `NOT CHECKED: exit_tick did not run (<ClassName>)`; KeyboardInterrupt and SystemExit propagate | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Hostile::test_runner_failures_are_not_checked_and_interrupts_propagate |
| AP8 | docs/exit-tick-install.md: the "First PR: dry only" section is replaced by the three modes (`--tickets`, `--db`, `--kv`), the stale "No BUILD_EXIT_CHECKED writer is named yet" is gone, the chain is written down (exit_facts at minute 9, then exit_tick_run at minute 14; the tower python for `--kv`; the `--apply` rule), and the text still says `heartbeat.JOBS` lists `exit_tick_run` | "doc greps" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_install_doc_names_the_modes_and_drops_the_stale_text |
| AP9 | the wrapper docstring says the new flags and keeps the text `Without --db, exit_tick has no writer` | "text grep" | no layout | no layout | tests | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_docstring_keeps_the_pinned_sentence_and_names_the_flags |

## Words

New printed words: none in the wrapper's output lines (the run line and the summary are unchanged). New refusal lines (exit 2), each printed once:
- `REFUSED: --kv and --db are two stores, give one`
- `REFUSED: --runlog needs --kv or --db`
- `REFUSED: --kv and --db need --runlog`
- `REFUSED: --runlog replaces --tickets, give one`
- `REFUSED: --outbox needs --kv`
The cron comment line and the cron line keep their form (the flags are added to the command part only).

## Source of truth

tools/exit_tick_run.py, tools/exit_tick.py (`--runlog`, `--db`, `--kv` after row NEW-N1a), tools/exit_facts.py (`--out`), docs/exit-tick-install.md, docs/exit-facts-install.md, engine/bifrost/heartbeat.py (JOBS), engine/tests/test_exit_tick_run.py, row 1926, row 1968, row 1987.
First cited fact: tools/exit_tick_run.py:103 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). tools/, docs/ and engine/tests/ only; no file under .github/.

## Open questions

1. Which mode the tower uses live: `--kv` is the live ledger (docs/row-state-stores.md:3); `--db` only if a sqlite ledger file is kept by the feed (docs/feed-install.md:37: NOT KNOWN). The doc names `--kv` as the live mode; NOT CHECKED which the owner picks. Owner: the coordinator. Ruling: pending.
2. The bodies file (`exit_facts --bodies`) has no producer; until a row makes it, every ticket stays NOT CHECKED in exit_facts and no pass is possible. NOT CHECKED whether a row exists; this row does not make it. Owner: the coordinator. Ruling: pending.
3. The feed run log path on the tower (`--runlog`): NOT CHECKED, the owner names it. Owner: the coordinator. Ruling: pending.
4. The existing test line engine/tests/test_exit_tick_run.py:144-146 is NOT edited (new parameters have defaults); if a builder finds it must change, that is an existing-test edit that needs a grant. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the new flags build the commands | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_kv_and_db_commands_carry_the_new_flags
DoD-2 | AP2: the old command is unchanged | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_old_command_is_unchanged
DoD-3 | AP3: bad mixes are refused | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Args::test_bad_flag_mixes_are_refused
DoD-4 | AP4: the default outbox | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_default_outbox_is_in_the_state_dir
DoD-5 | AP5: the 3 clean dry runs gate holds for --kv | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Gate::test_apply_kv_without_3_clean_dry_runs_never_calls_the_runner
DoD-6 | AP6: print-cron carries the flags, never --apply | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Cron::test_print_cron_carries_the_flags_and_never_apply
DoD-7 | AP7: runner failures are NOT CHECKED, interrupts propagate | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Hostile::test_runner_failures_are_not_checked_and_interrupts_propagate
DoD-8 | AP8: the install doc | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_install_doc_names_the_modes_and_drops_the_stale_text
DoD-9 | AP9: the docstring | engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_docstring_keeps_the_pinned_sentence_and_names_the_flags

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (about 60 changed lines of code, 40 of doc, 200 of tests); it merges after row NEW-N1a, because the `--kv` and `--outbox` flags it passes are made there.
Risk: data
Test cases:
1. the new flags build the kv and db commands | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_kv_and_db_commands_carry_the_new_flags
2. the old command is unchanged | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_old_command_is_unchanged
3. bad flag mixes are refused | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Args::test_bad_flag_mixes_are_refused
4. the default outbox is in the state dir | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Command::test_default_outbox_is_in_the_state_dir
5. apply with --kv needs 3 clean dry runs | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Gate::test_apply_kv_without_3_clean_dry_runs_never_calls_the_runner
6. print-cron carries the flags and never --apply | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Cron::test_print_cron_carries_the_flags_and_never_apply
7. runner failures are NOT CHECKED, interrupts propagate | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Hostile::test_runner_failures_are_not_checked_and_interrupts_propagate
8. the install doc names the modes and drops the stale text | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_install_doc_names_the_modes_and_drops_the_stale_text
9. the docstring keeps the pinned sentence and names the flags | test: engine/tests/test_g11_v1_n1b_exit_wrapper.py::Doc::test_docstring_keeps_the_pinned_sentence_and_names_the_flags
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
