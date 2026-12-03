**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N2c): the hourly sweep reads the Ready to Merge and Rework rungs (merge_queue) and the Merged rung (cut), so sweep_tick is no longer NOT CHECKED on them; read only, the sweep stays dry.**

## Scope in and out

In: engine/bifrost/sweep_readers.py (adds to the module of row NEW-N2b), tools/sweep_tick.py (`default_gather`, `default_verify`, two new flags `--cut` and `--repo`, `cron_line`), docs/sweep-tick-install.md (text only), new tests, and one existing-test edit that needs a grant (see Guarded).
Facts (read on main c92ea03f, 03-12-2026):
1. `default_gather` returns None for `merge_queue` and `cut`, and `default_verify` gives no verdict for `left_stage` and `not_left_out_of_a_cut` (tools/sweep_tick.py:81-110; the verify names appear only in engine/rules/sweep.json).
2. Rungs (engine/rules/sweep.json): stage 4 hours 0 (`always`), 2, 4, 6 (`left_stage`, fail: escalate one role, then two roles, then two roles (sweep.json)); stage "4R" hours 2 and 4 (`left_stage`); stage 5 every hour from 1 (gather `cut`, verify `not_left_out_of_a_cut`, fail: escalate the two named roles, `once`); stage 5 hour 0 has gather `none` and verify `done_check_passes`. `gather` and `verify` get the ticket but not the rung or the hour (sweep_runner.py:75).
3. Design text (docs/design-v2.0.md, "Hourly rungs: Ready to Merge" and "Hourly rungs: Merged"): the Ready to Merge rung verifies "still not merged" and escalates with the queue state; the Merged rung escalates "only when a cut ran and a passing row's merge sha is an ancestor of the cut sha but the row is not Released".
4. A ticket is visited at a stage only because its row is at that stage in the rows read at the start of the run; to know that it left the stage the reader must read the row again: `KVLedger.get(ticket)` gives `(row, revision)` or None, and `kv_ledger.row_engine_stage(row)` its engine stage (kv_ledger.py:112-125, `get`); `sweep_tick.tickets_from_rows` makes "4R" from `sub_state == "rework"` (tools/sweep_tick.py:53-54). The PR number of a row is `sweep_tick.pr_of(row)` (:63-79).
5. The cut: tools/cut_run.py writes `<STATE>/cut.json` = `{tag, ubuntu, macos, published, actor, when}` (docstring lines 11-15: ubuntu is "pass", "fail" or None; a skip writes `{skipped: true, ...}`; a failed or unread cut writes no file). The merge sha of a row is `row["gh_state"]["merge_sha"]` (tools/release_tick.py:13, :83; not on the row = None). The in-tag check is `engine/release/in_tag.py check_tag(rows, tag, repo, run=subprocess)`: for each `{ticket, merge_sha}` it runs `git -C repo merge-base --is-ancestor <sha> <tag>^{commit}` and returns `released`, `not_in_tag`, `not_checked` (in_tag.py:18-32). release_tick already uses it with `--repo` (tools/release_tick.py:15).
6. The Mergify queue state is read from GitHub and is not in the KV: this row does NOT read it (no GitHub call in the sweep); the gather says `queue: not read`.
7. Pinned by an existing test: engine/tests/test_g11_v1_sweep_wiring.py:130-137 (`test_a_rung_whose_fact_no_code_can_gather_is_not_read_never_a_pass`) expects `NOT CHECKED: ticket 3: gather merge_queue was not read` for a stage 4 row at hour 0 (verify `always`) and `pass=0`; after this row that rung passes (the gather reads the row), so the pair ("3", "merge_queue") and the `pass=0` in that test must change: an existing-test edit that needs a grant. The `cut` pair stays unread there (no `--cut` file given).
Out: the queue state from Mergify, the stage-5 hour-0 verify `done_check_passes` (tower `done_check.py`: NOT CHECKED), any message for the escalation (row N11), producing `cut.json` (cut_run does), any write: `ALLOWED` stays empty.
Rule used: a fact not read is None and NOT CHECKED, never a pass; `left_stage` reads the row AGAIN (fresh) and says False while the ticket is still at the stage, as the design says; the cut verdict needs a real cut (ubuntu pass, a valid tag, a 40-hex merge sha, a git answer) and anything less is NOT CHECKED; git is run only through `check_tag` with an injected `run`.

## Numbered points

| AP1 | gather `merge_queue` for a ticket: reads the row again (`kv.get`), gives `{stage: <engine stage, "4R" for rework>, pr: <pr_of or None>}`; a failed or missing read, a row outside the stage rules is None | "data or None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_gather_reads_the_row_again_and_a_failed_read_is_not_read |
| AP2 | verify `left_stage`: False while the fresh stage is 4 or "4R" (still in the lane: the design's "still not merged"), True when it is any other stage (it left), None when the data has no stage | "False / True / None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_left_stage_verdict |
| AP3 | the rung result in the sweep report: a stage 4 ticket at hour 0 passes, at hours 2, 4, 6 reports `fail` (dry: `would` lists the escalation, nothing is written); a ticket whose row moved to 5 between the two reads reports `pass` | "pass or fail" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_sweep_tick_stage_4_and_4r_rungs |
| AP4 | gather `cut` for a stage 5 ticket: reads `--cut FILE` (`exit_tick._load`) and the merge sha `gh_state.merge_sha`; the cut counts only when it is an object with `ubuntu == "pass"`, a tag text matching `v<digits>.<digits>.<digits>` and no `skipped` true; then `check_tag([{ticket, merge_sha}], tag, repo, run=run)` with `--repo DIR`; data `{tag, in_tag: True|False}` when the ticket is in `released` (True) or `not_in_tag` (False); no `--cut` or `--repo`, no file, a skipped cut, ubuntu not pass, no merge sha, `not_checked` or a git error = None | data or None | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_cut_data_needs_a_real_cut_a_sha_and_a_git_answer |
| AP5 | verify `not_left_out_of_a_cut`: False when `in_tag` is True (the merge sha is in the cut tag and the row is still Merged: left out), True when `in_tag` is False (not in this cut: it waits for the next), None otherwise | "False / True / None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_not_left_out_of_a_cut_verdict |
| AP6 | `--cut` and `--repo` are paths made absolute; git is run through `check_tag` with `timeout=60` only for a stage 5 ticket that is visited at hour 1 or later; at most one `check_tag` call per ticket per run; with 5000 stage 5 rows and a fake git the run makes 5000 calls at most and finishes (cost linear) | "calls <= tickets" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_one_git_call_per_ticket_and_linear_cost |
| AP7 | hostile: `--cut` FIFO, symlink, folder, 70 MB, bad UTF-8, nested json, `ubuntu` not text, tag with control characters or a leading `-`, merge sha not 40-hex, `gh_state` not an object: None, never a traceback; a git that raises `OSError`, times out or answers a code other than 0 or 1 is None; KeyboardInterrupt and SystemExit propagate | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Hostile::test_bad_cut_files_and_git_failures_are_not_read_and_interrupts_propagate |
| AP8 | read only and dry: no `kvl.move`, no write to the KV or to any file; `would_write` is 0 (ALLOWED empty); the cron line is unchanged unless `--cut` or `--repo` is given (then they are added to the command); the verbose lines are `sweep gather <t> merge_queue stage=<s> pr=<n or -> queue: not read` and `sweep gather <t> cut tag=<tag> in_tag=<yes or no>` | "lines" | no layout | no layout | tests | engine/tests/test_g11_v1_n2c_sweep_readers.py::Lines::test_verbose_lines_dry_and_cron |

## Words

New printed words (only with `--verbose`): `sweep gather <t> merge_queue stage=<s> pr=<n or -> queue: not read` and `sweep gather <t> cut tag=<tag> in_tag=<yes or no>`. New flag texts: `--cut FILE: the cut file of tools/cut_run.py (a stage 5 ticket is read against it)` and `--repo DIR: the git checkout that holds the cut tag`. The other lines are the existing sweep lines.

## Source of truth

tools/sweep_tick.py, engine/bifrost/sweep_readers.py (row NEW-N2b), engine/rules/sweep.json, engine/bifrost/sweep_runner.py, engine/release/in_tag.py, tools/cut_run.py (the cut file), tools/release_tick.py (`gh_state.merge_sha`, `--repo`), engine/bifrost/kv_ledger.py (`get`, `row_engine_stage`), docs/design-v2.0.md (the Ready to Merge and Merged rungs).
First cited fact: tools/sweep_tick.py:81 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). engine/bifrost/, engine/release/ (read, not changed), tools/, engine/tests/ and docs/; no file under .github/.

Existing-test edit needs a grant: engine/tests/test_g11_v1_sweep_wiring.py:130-137 (remove the pair ("3", "merge_queue") from the not-read loop and change `pass=0` to the count the new data gives; the test keeps the other three pairs).

## Open questions

1. The Mergify queue state (design: "read the Mergify queue state and log it") needs GitHub: not read here; a later row may add a `queue` field to the gather data. NOT CHECKED. Owner: the coordinator. Ruling: pending.
2. `left_stage` is False for every ticket still in the lane by construction (it was visited because it is there): the rung at hours 2, 4, 6 therefore fails every ticket that is still not merged, as the design table says ("Verify: still not merged"); the dry run lists the escalation only. NOT CHECKED whether the owner wants that before the senders (row N11) exist. Owner: the coordinator. Ruling: pending.
3. Where `cut.json` and the git checkout live on the tower: NOT CHECKED (cut_run `--state` and `--out`; the checkout path). Both flags default to none, so the cut rung stays NOT CHECKED until a person adds them to the cron line. Owner: the coordinator. Ruling: pending.
4. `gh_state.merge_sha` on live rows: NOT CHECKED (no KV access); a row without it is None. Owner: the coordinator. Ruling: pending.
5. The hour-0 Merged rung (`done_check_passes`) stays NOT CHECKED: it needs the tower done check, which is not in this repo. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: merge_queue gather reads the row again | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_gather_reads_the_row_again_and_a_failed_read_is_not_read
DoD-2 | AP2: left_stage verdict | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_left_stage_verdict
DoD-3 | AP3: stage 4 and 4R rungs in the report | engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_sweep_tick_stage_4_and_4r_rungs
DoD-4 | AP4: cut data needs a real cut | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_cut_data_needs_a_real_cut_a_sha_and_a_git_answer
DoD-5 | AP5: cut verdict | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_not_left_out_of_a_cut_verdict
DoD-6 | AP6: one git call per ticket, linear | engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_one_git_call_per_ticket_and_linear_cost
DoD-7 | AP7: hostile input and git failures | engine/tests/test_g11_v1_n2c_sweep_readers.py::Hostile::test_bad_cut_files_and_git_failures_are_not_read_and_interrupts_propagate
DoD-8 | AP8: dry, lines and cron line | engine/tests/test_g11_v1_n2c_sweep_readers.py::Lines::test_verbose_lines_dry_and_cron

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (about 120 lines added to the module of row NEW-N2b, about 40 in sweep_tick, tests about 300 lines); it merges after row NEW-N2b, whose module and flags it extends.
Risk: data
Test cases:
1. merge_queue gather reads the row again | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_gather_reads_the_row_again_and_a_failed_read_is_not_read
2. the left_stage verdict | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_left_stage_verdict
3. the stage 4 and 4R rungs in the report | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Queue::test_sweep_tick_stage_4_and_4r_rungs
4. cut data needs a real cut, a sha and a git answer | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_cut_data_needs_a_real_cut_a_sha_and_a_git_answer
5. the not_left_out_of_a_cut verdict | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_not_left_out_of_a_cut_verdict
6. one git call per ticket and linear cost | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Cut::test_one_git_call_per_ticket_and_linear_cost
7. bad cut files and git failures are not read, interrupts propagate | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Hostile::test_bad_cut_files_and_git_failures_are_not_read_and_interrupts_propagate
8. verbose lines, dry and cron line | test: engine/tests/test_g11_v1_n2c_sweep_readers.py::Lines::test_verbose_lines_dry_and_cron
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
