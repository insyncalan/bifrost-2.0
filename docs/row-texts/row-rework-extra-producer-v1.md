**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N8c): the `--extra` file of the rework chain gets a scheduled producer: a new `tools/rework_jobs.py` makes the `--jobs` file of `tools/rework_extra.py` from the KV rows at 4R, and `tools/rework_tick_run.py --auto-extra` runs it, then `rework_extra.py`, then the producer `rework_prs.py` with the file made. Read-only: nothing is written to the KV, GitHub or any outbox.**

## Scope in and out

In: new tools/rework_jobs.py (`jobs_of`, `main`), tools/rework_tick_run.py (new flag `--auto-extra`, the two added steps, `paths`, `cron_lines`), docs/rework-tick-install.md, new tests engine/tests/test_g11_v1_n8c_rework_extra_producer.py.
Facts (read on main c92ea03f, 03-12-2026):
- The readers of the `--extra` content exist: tools/rework_extra.py makes `{ticket: {pr_files, fix_files, proofs}}` from a `--jobs FILE` `{ticket: {"pr": N, "failed_head": sha, "fixed_head": sha}}` and writes `--out FILE` atomically (rework_extra.py:204-227, `extra_entry` :168-184); a ticket with a NOT CHECKED part is left out of the file, so `rework_prs.py` lists it NOT CHECKED; exit 0 or 2 (:225-226). Rows 1982b (#783) and 1985 (#794) are on main.
- NOTHING makes the `--jobs` file: `grep -rln "rework_extra" tools engine docs` finds only tools/rework_extra.py itself and tests (no wrapper, no doc); the install doc says "Who makes the `--extra` file ... NOT CHECKED here, another row" (docs/rework-tick-install.md, section NOT CHECKED, first bullet). The wrapper takes `--extra FILE` and passes it on (rework_tick_run.py:138, :117) but no schedule makes the file.
- Where the jobs facts are in the KV row, as `tools/rework_prs.py:entry` reads them (rework_prs.py:71-80): failed head = `rework_job.head`, fixed head = `gh_state.head_sha` (both must match `[0-9a-f]{40}`), PR number = `gh_state.pr` (an int is required by `extra_entry`, rework_extra.py:170: `type(job.get("pr")) is not int` is NOT CHECKED). The 4R tickets are `rework_tick.kv_tickets(rows, {})` (rework_tick.py:205). The KV is opened read-only by `rework_prs.live_reader()` (rework_prs.py:32-39, `kv_ledger.open_live(by="rework-prs")`).
- The wrapper's step helper and cap: `step(run, cmd)` (rework_tick_run.py:90-98, timeout 280 s each, output cap `OUT_MAX`); the stale-file removal for the prs file (:108-112) is the pattern for the new files.
- The default body reader of rework_extra is a stub that raises NotChecked ("dume reader not wired: the bifrost repo is not allowed on this box", rework_extra.py:50-52) and the default `diff_names` reads the tower mirror `~/wo/mirror` (rework_extra.py:124-140). Off the tower every entry is NOT CHECKED; this is the honest result and stays so.
- Existing tests that must stay green unchanged: engine/tests/test_g11_v1_rework_chain.py `Wrapper` (the fake `run` returns the producer result for any command whose name has `rework_prs.py`; without `--auto-extra` the call list is the same two commands), `Doc`; engine/tests/test_g11_v1_rework_extra.py and test_g11_v1_rework_extra_merge.py.
Out: the real body reader and the mirror (no code can be tested live: NOT CHECKED), the apply switch and the JOBS key of the wrapper (row NEW-N8b), the notify wrapper (NEW-N8a), changing rework_extra.py or rework_prs.py, any write to the KV, GitHub or Dum-E.
Rule used: a fact that cannot be read is left out and listed NOT CHECKED, never filled in; an extra file that failed is removed so a stale one is never read as this run's; read only.
Switch: the flag `--auto-extra` is a person's choice in the crontab line (the printed line carries it only when it was given to `--print-cron`); nothing is turned live (the whole chain stays dry until row NEW-N8b's file exists).

## Numbered points

| AP1 | `tools/rework_jobs.py --out FILE` reads the KV once (injected `reader`, default `rework_prs.live_reader`) and writes `{ticket: {"pr": int, "failed_head": 40-hex, "fixed_head": 40-hex}}` for each ticket at 4R whose three facts are valid, atomically (`pickup_queue.write_list`), sorted, `allow_nan=False`; prints `rework-jobs entries=<n> not_checked=<n> written=<abs path>` | "exact json" | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_writes_the_three_facts_of_each_4r_ticket |
| AP2 | a 4R ticket with a missing or invalid fact (no `gh_state.pr`, a bool or text or float PR, a head not 40 lowercase hex, no `rework_job.head`) is left out and one line `NOT CHECKED: ticket <t>: <reason>` is printed; a ticket not at 4R is not in the file; a key whose read failed is NOT CHECKED, never a pass; exit 2 when any, else 0 | 0 invented values | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_a_ticket_with_an_unreadable_fact_is_left_out_and_listed |
| AP3 | the KV that cannot be read (`kv_ledger.NotChecked`, any exception from the reader) is `NOT CHECKED: rework_jobs did not run (<ExceptionName>)`, exit 2, the old `--out` file is untouched; the tool never calls a KV write, `move`, GitHub or the notifier (a fake KV counts 0 write calls) | 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_an_unreadable_kv_is_one_line_exit_2_and_nothing_written |
| AP4 | with `--auto-extra` the wrapper runs, in this order and each with the 280 s step rule: `PYTHON CHECKOUT/tools/rework_jobs.py --out STATE/rework-jobs.json`, `PYTHON CHECKOUT/tools/rework_extra.py --jobs STATE/rework-jobs.json --out STATE/rework-extra.json`, then the existing `rework_prs.py --out ... --extra STATE/rework-extra.json`, then the tick; the old `rework-jobs.json` and `rework-extra.json` are removed first | 4 commands in order | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_auto_extra_runs_jobs_extra_prs_tick_in_order |
| AP5 | without `--auto-extra` the wrapper runs exactly the two commands of main (same argv, same summary line); `--auto-extra` together with `--extra FILE` is `REFUSED: --auto-extra and --extra are two sources, give one`, exit 2, nothing run | 2 commands | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_without_the_flag_nothing_changes_and_both_sources_are_refused |
| AP6 | a step of the new two that exits 2 is not fatal when its output file exists (some tickets left out): the next step runs; a step that exits another code, raises, times out, or leaves no file: the extra file is removed, the producer runs WITHOUT `--extra` (every 4R ticket NOT CHECKED), the run adds `NOT CHECKED: rework extra did not complete (<reason>)` and exits 2; the tick is still started | tick started, exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_a_failed_extra_step_removes_the_file_and_the_tick_still_lists_not_checked |
| AP7 | `--print-cron ... --auto-extra` prints the line with `--auto-extra` after `--checkout` and without `--extra`; with neither it is byte-identical to main; the line never carries `--apply` | 1 cron line | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Cron::test_print_cron_carries_auto_extra_only_when_given |
| AP8 | hostile input: a KV row with `gh_state` or `rework_job` not an object, a head with bad UTF-8, a NaN or an int of 400 digits as the PR, nested json 100 deep, 70 MB of output from a step: one line per ticket or one NOT CHECKED line, exit 2, no traceback, memory capped by `OUT_MAX`; KeyboardInterrupt and SystemExit propagate | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Hostile::test_bad_rows_and_output_are_not_checked_lines_and_interrupts_propagate |
| AP9 | the install doc gets a section "The extra file" (what `--auto-extra` runs, that the body reader and the tower mirror are the tower's and are NOT CHECKED off the tower, that every ticket stays NOT CHECKED until they work); the first NOT CHECKED bullet about "who makes the extra file" is rewritten; no person names; the old Doc test regexes still match | "doc test passes" | no layout | no layout | tests | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Doc::test_install_doc_names_auto_extra_and_the_not_checked_readers |

## Words

New printed words:
1. tools/rework_jobs.py: `rework-jobs entries=<n> not_checked=<n> written=<abs path>`; `NOT CHECKED: ticket <t>: <reason>` (reasons: `no PR number in gh_state.pr`, `no fixed head in gh_state.head_sha`, `no failed head in rework_job.head`); `NOT CHECKED: rework_jobs did not run (<ExceptionName>)`.
2. tools/rework_tick_run.py: `REFUSED: --auto-extra and --extra are two sources, give one`; `NOT CHECKED: rework extra did not complete (<reason>)`.

## Source of truth

tools/rework_extra.py (main, extra_entry, default_reader, default_diff_names), tools/rework_prs.py (live_reader, entry, kv_tickets use), tools/rework_tick.py (kv_tickets), tools/rework_tick_run.py (step, _run, cron_lines), tools/pickup_queue.py (write_list), engine/bifrost/kv_ledger.py (open_live, NotChecked), docs/rework-tick-install.md, engine/tests/test_g11_v1_rework_extra.py, test_g11_v1_rework_extra_merge.py, test_g11_v1_rework_chain.py.
First cited fact: rework_extra.py:204 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools, engine and docs files only; nothing under .github/).

## Open questions

1. A real PR-body reader for `proofs` and a fetched tower mirror for `pr_files` and `fix_files` are not in this repo or not reachable from the QA box: NOT CHECKED. Until they work on the tower every ticket stays NOT CHECKED and no PASS can come from the chain (the safe result). Needs the owner. Owner: the coordinator. Ruling: pending.
2. Whether `gh_state.pr` and `gh_state.head_sha` are kept current by the poller for a ticket in 4R after the fix push: NOT CHECKED (no live KV). If `head_sha` is the failed head, `extra_entry` would diff the same sha twice and `own_fix_files` would be empty, which is NOT CHECKED ("the fix changed no file of the PR"), never a pass. Owner: the coordinator. Ruling: pending.
3. Order: this row edits the same file as row NEW-N8b (tools/rework_tick_run.py). Merge NEW-N8b first, then this row rebases. Owner: the coordinator. Ruling: pending.
4. Tower crontab, python, timezone and mirror path: NOT CHECKED. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the jobs file holds the three facts of each 4R ticket | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_writes_the_three_facts_of_each_4r_ticket
DoD-2 | AP2: an unreadable fact leaves the ticket out and listed | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_a_ticket_with_an_unreadable_fact_is_left_out_and_listed
DoD-3 | AP3: an unreadable KV is one line, nothing written | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_an_unreadable_kv_is_one_line_exit_2_and_nothing_written
DoD-4 | AP4: jobs, extra, prs, tick in order | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_auto_extra_runs_jobs_extra_prs_tick_in_order
DoD-5 | AP5: no flag, no change; two sources refused | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_without_the_flag_nothing_changes_and_both_sources_are_refused
DoD-6 | AP6: a failed extra step is NOT CHECKED, the tick still runs | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_a_failed_extra_step_removes_the_file_and_the_tick_still_lists_not_checked
DoD-7 | AP7: the cron line carries --auto-extra only when given | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Cron::test_print_cron_carries_auto_extra_only_when_given
DoD-8 | AP8: hostile rows and output | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Hostile::test_bad_rows_and_output_are_not_checked_lines_and_interrupts_propagate
DoD-9 | AP9: the install doc | engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Doc::test_install_doc_names_auto_extra_and_the_not_checked_readers

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (the jobs tool and the wrapper steps are one producer chain; the wrapper edit is about 40 lines)
Risk: data
Test cases:
1. the jobs file holds the three facts of each 4R ticket | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_writes_the_three_facts_of_each_4r_ticket
2. an unreadable fact leaves the ticket out and listed | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_a_ticket_with_an_unreadable_fact_is_left_out_and_listed
3. an unreadable KV is one line and nothing is written | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Jobs::test_an_unreadable_kv_is_one_line_exit_2_and_nothing_written
4. the wrapper runs jobs, extra, prs, tick in order | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_auto_extra_runs_jobs_extra_prs_tick_in_order
5. without the flag nothing changes; two sources are refused | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_without_the_flag_nothing_changes_and_both_sources_are_refused
6. a failed extra step is NOT CHECKED and the tick still runs | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Wrapper::test_a_failed_extra_step_removes_the_file_and_the_tick_still_lists_not_checked
7. the cron line carries --auto-extra only when given | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Cron::test_print_cron_carries_auto_extra_only_when_given
8. hostile rows and output are NOT CHECKED lines | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Hostile::test_bad_rows_and_output_are_not_checked_lines_and_interrupts_propagate
9. the install doc names --auto-extra and the NOT CHECKED readers | test: engine/tests/test_g11_v1_n8c_rework_extra_producer.py::Doc::test_install_doc_names_auto_extra_and_the_not_checked_readers
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
