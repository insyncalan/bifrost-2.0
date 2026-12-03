**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N6b): `tools/pickup_tick_run.py` gets a live sender seam for the digest: the options `--sender MODULE:FUNCTION` and `--outbox FILE` are read ONLY with `--apply` and `--plan`, so a person who writes a sender can hand it in from the crontab line; the repo ships no sender and the tool never turns anything live itself (the live switch stays the person-typed `--apply`, the 3-clean-dry-runs gate and a sender that does not exist yet).**

## Scope in and out

In: tools/pickup_tick_run.py (new options `--sender`, `--outbox`; new functions `load_sender`, `open_outbox_checked`; `main` hands them to the existing `hooks`), the section "The digest (row 1970)" of docs/pickup-tick-install.md (the sender paragraph), new tests engine/tests/test_g11_v1_pickup_digest_sender.py.
Facts (read on main c92ea03f, 03-12-2026):
1. tools/pickup_tick_run.py: `main(argv, run, now, out, digest, sender, con)` (:183) takes `digest`, `sender`, `con` as arguments only; the `__main__` block (:340-343) calls `heartbeat.run("pickup_tick_run", main, ...)` and passes none of them. So with `--apply --plan FILE` a real cron run reaches `send_plan_digest` (:267) with `sender=None, con=None`, and `digest_send.send_digest` raises `ValueError("a live send needs con and sender")` (digest_send.py:27-28), printed as `NOT CHECKED: digest not sent (a live send needs con and sender)` (:285). No sender exists in the repo (tools/heartbeat_tick.py:7 says the same for its own live mode).
2. `send_plan_digest` (:267-285): reads the plan with `read_plan` (:253), calls `send(a.digest_deadline, int(now.timestamp()), plan=plan, con=con, sender=sender, dry=not a.apply)`, prints each message, catches `Exception` (not KeyboardInterrupt or SystemExit) as one NOT CHECKED line; it is called once per run, after the run line and the log line (`_run` :288, last lines), and never changes the exit or the log. The hooks tuple `(digest, sender, con)` is passed from `main` to `_run` (:183, :214 region).
3. engine/bifrost/notifier.py: the sender is `sender(to, text, key)` that raises on failure (:4, `_send` :69); `open_outbox(path)` (:34) opens or CREATES the sqlite outbox file with the outbox table only. `notifier.notify` (:107) writes the outbox row before it sends and marks the row sent only when the sender did not raise; a repeat of the same line on the same day is the notifier's duplicate (docs/pickup-tick-install.md "The digest").
4. `--print-cron` (`cron_lines` :109) copies `--plan` and `--digest-deadline` into the line when given and never `--apply` (pinned by engine/tests/test_g11_v1_pickup_print_cron.py and test_pickup_tick_run.py; their exact-output tests do not pass the new options, so they are unchanged).
5. The file guards to reuse: `open_regular` (:47, lstat, O_NONBLOCK|O_NOFOLLOW, S_ISREG on the fd), `NotRegular` (:42).
Out: writing a sender (the tower names it; NOT CHECKED), the plan producer (row NEW-N6a), the outbox schema, notifier.py, digest_send.py, pickup_path.py, the exit code and the log line of the pickup run, the quote and the pickup pause, the crontab (a person types `--apply`, `--sender`, `--outbox`).
Rule used: dry is the default and the only mode the repo ever runs; a live send needs three things a PERSON provides (`--apply` in the line, a sender module that exists on the tower, an outbox path); anything that cannot be loaded is `NOT CHECKED: digest not sent (...)` and nothing is sent; the sender is named, never guessed; the module is imported only on a live digest run.

## Numbered points

| AP1 | dry is unchanged: without `--apply` the options `--sender` and `--outbox` are parsed but NEVER used: no import of the named module, no outbox file opened or created, the messages are printed and `send_digest` gets `dry=True` with `sender=None` and `con=None` | 0 imports, 0 files, 0 sends | no layout | no layout | tests (the named module is a temp module that would write a marker file on import; the marker never appears) | engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_options_are_not_used_without_apply |
| AP2 | with `--apply --plan FILE --digest-deadline TEXT --sender MOD:FN --outbox FILE` (the pickup run itself passed its gates): `load_sender` imports MOD with `importlib.import_module` and takes FN (a callable), `open_outbox_checked` opens the outbox, and `send_digest` is called once with `dry=False`, that sender and that connection; the connection is closed after the call (also when it raises) | 1 call, 1 close | no layout | no layout | tests with a fake sender module in a temp folder and a temp outbox | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_apply_with_sender_and_outbox_sends_once_and_closes_the_outbox |
| AP3 | an injected `sender` or `con` of `main(...)` (the existing arguments) wins over the options; with neither the options nor injected values, `--apply --plan` prints exactly the line it prints on main: `NOT CHECKED: digest not sent (a live send needs con and sender)` and sends nothing | "text equal to main" | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_injected_hooks_win_and_no_options_gives_the_old_not_checked_line |
| AP4 | `--sender` must match `^[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*$` (one module path, one name; no path separator, no space, no NUL); a spec that does not match, a module that cannot be imported (any exception on import, SystemExit and KeyboardInterrupt excepted), a name that is missing or not callable is `NOT CHECKED: digest not sent (sender not loadable: <reason>)` (reason = a fixed word or the exception class name, never the traceback, never the spec text), nothing is sent, no outbox row is written, and the pickup run's exit and log line are unchanged | 0 sends, 0 outbox rows | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_bad_spec_missing_module_and_non_callable_send_nothing |
| AP5 | `--apply --plan --sender` without `--outbox`, or with `--outbox` and no `--sender`: `NOT CHECKED: digest not sent (a live send needs --sender and --outbox)`, nothing imported, nothing opened | 0 imports | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_one_option_without_the_other_sends_nothing |
| AP6 | the outbox path is checked with `open_regular` BEFORE sqlite sees it: a link, FIFO, folder or device at the path is `NOT CHECKED: digest not sent (outbox not usable: <ErrorName>)`, never opened blocking and never followed; a missing path is allowed (`notifier.open_outbox` makes it); a path that is not a sqlite file is the sqlite error name in the same line; no traceback | 0 hangs, 0 tracebacks | no layout | no layout | tests with a real FIFO and a symlink in a temp folder | engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_fifo_link_and_folder_outbox_are_refused_and_never_hang |
| AP7 | a sender that raises for one line: the notifier's own rule stands (that line stays pending and is escalated, the other lines still go); the pickup run's exit code and its log line are the same as without the digest; `KeyboardInterrupt` and `SystemExit` from the sender or the import propagate (not caught) | "exit and log equal" | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_a_raising_sender_never_changes_exit_or_log_and_interrupts_propagate |
| AP8 | `--print-cron` copies `--sender` and `--outbox` into the line only when given (each shell-quoted, after `--digest-deadline`), still prints exactly two lines and never `--apply`; with the options absent the two lines are byte for byte the lines of main | 2 lines, equal to main when absent | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Cron::test_print_cron_carries_the_options_only_when_given_and_never_apply |
| AP9 | nothing in the repo is a sender: the tool names no module of its own as a default (no default for `--sender`), `tools/` and `engine/` gain no file that calls Dum-E, wo.py, a webhook or `smtplib`/`requests`/`urllib` for sending, and `pickup_path.py`, `pickup.py`, `digest_send.py`, `notifier.py` are byte for byte unchanged | 0 senders, 4 files equal | no layout | no layout | tests (hash of the 4 files at the base; a source read of the new code) | engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_the_repo_ships_no_sender_and_the_four_files_are_unchanged |
| AP10 | the doc paragraph replaces "NOT CHECKED: a live sender, the tower cron line with `--plan`" with: the two options, the 3 things a person provides, the exact `NOT CHECKED: digest not sent (...)` lines of AP3 to AP6, and "the repo ships no sender"; the live digest stays off until a person types `--apply --sender --outbox` into the crontab line | "doc has the lines" | no layout | no layout | tests | engine/tests/test_g11_v1_pickup_digest_sender.py::Doc::test_doc_names_the_options_the_three_things_and_the_not_checked_lines |

## Words

New printed words (engine text): `NOT CHECKED: digest not sent (sender not loadable: <reason>)`; `NOT CHECKED: digest not sent (a live send needs --sender and --outbox)`; `NOT CHECKED: digest not sent (outbox not usable: <ErrorName>)`. The line `NOT CHECKED: digest not sent (a live send needs con and sender)` is the existing one. The digest message words are the existing ones of `pickup.digest_lines`; no new message text.

## Source of truth

tools/pickup_tick_run.py (`main`, `send_plan_digest`, `read_plan`, `open_regular`, `cron_lines`), engine/bifrost/digest_send.py (`send_digest`), engine/bifrost/notifier.py (`open_outbox`, `notify`, the sender contract), tools/heartbeat_tick.py (the same gap), docs/pickup-tick-install.md, engine/tests/test_pickup_tick_run.py, engine/tests/test_g11_v1_pickup_print_cron.py, the V1 re-run list item N6.
First cited fact: digest_send.py:27 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). Files: tools/, docs/, tests; no .github/ file.

## Open questions

1. WHICH SWITCH STAYS OFF: the live digest needs `--apply` in the tick's crontab line (a person), the quote and 3 clean dry runs (already enforced), a sender module and an outbox path. This row creates none of them; the tower sender is NOT CHECKED (who writes it, its address book, which channel). Needs the pipeline lead and the owner of the pipeline. Owner: the coordinator. Ruling: pending.
2. Importing a module named on the command line runs its code: acceptable only because the line is typed by a person into the crontab and only on a live digest run; the spec regex (AP4) refuses a path or a file name. Whether the tower prefers a different seam (an env var, a config file) is NOT CHECKED. Owner: the coordinator. Ruling: pending.
3. The sender must be importable by the cron python (`PYTHONPATH` in the cron line): NOT CHECKED on the tower. Owner: the coordinator. Ruling: pending.
4. Existing tests: none is edited (the options are new and optional); if a test in engine/tests/test_pickup_tick_run.py pins the exact usage text of the docstring, that line needs a grant: NOT CHECKED by name (none found by grep on main for the digest sender text). Owner: the coordinator. Ruling: pending.
5. The outbox file and the digest ticket id `digest`: a repeat of the same line on the same day is the notifier's duplicate; a 5-minute schedule sends a line once a day (doc). The plan's staleness is row NEW-N6a Open question 4. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the options are unused without --apply | engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_options_are_not_used_without_apply
DoD-2 | AP2: --apply with sender and outbox sends once and closes | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_apply_with_sender_and_outbox_sends_once_and_closes_the_outbox
DoD-3 | AP3: injected hooks win, no options keeps the old line | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_injected_hooks_win_and_no_options_gives_the_old_not_checked_line
DoD-4 | AP4: a bad spec, module or name sends nothing | engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_bad_spec_missing_module_and_non_callable_send_nothing
DoD-5 | AP5: one option without the other sends nothing | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_one_option_without_the_other_sends_nothing
DoD-6 | AP6: a FIFO, link or folder outbox is refused | engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_fifo_link_and_folder_outbox_are_refused_and_never_hang
DoD-7 | AP7: a raising sender never changes exit or log | engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_a_raising_sender_never_changes_exit_or_log_and_interrupts_propagate
DoD-8 | AP8: --print-cron carries the options only when given | engine/tests/test_g11_v1_pickup_digest_sender.py::Cron::test_print_cron_carries_the_options_only_when_given_and_never_apply
DoD-9 | AP9: no sender in the repo, four files unchanged | engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_the_repo_ships_no_sender_and_the_four_files_are_unchanged
DoD-10 | AP10: the doc names the options and the lines | engine/tests/test_g11_v1_pickup_digest_sender.py::Doc::test_doc_names_the_options_the_three_things_and_the_not_checked_lines

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (about 70 lines in one tool plus the doc paragraph; the plan file producer is row NEW-N6a and shares no file with this row except the doc, which is a different paragraph)
Risk: security
Test cases:
1. the options are unused without --apply | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_options_are_not_used_without_apply
2. --apply with sender and outbox sends once and closes the outbox | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_apply_with_sender_and_outbox_sends_once_and_closes_the_outbox
3. injected hooks win and no options keeps the old NOT CHECKED line | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_injected_hooks_win_and_no_options_gives_the_old_not_checked_line
4. a bad spec, a missing module and a non-callable send nothing | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_bad_spec_missing_module_and_non_callable_send_nothing
5. one option without the other sends nothing | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_one_option_without_the_other_sends_nothing
6. a FIFO, link or folder outbox is refused and never hangs | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Hostile::test_fifo_link_and_folder_outbox_are_refused_and_never_hang
7. a raising sender never changes exit or log, interrupts propagate | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Live::test_a_raising_sender_never_changes_exit_or_log_and_interrupts_propagate
8. --print-cron carries the options only when given and never --apply | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Cron::test_print_cron_carries_the_options_only_when_given_and_never_apply
9. the repo ships no sender and the four files are unchanged | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Dry::test_the_repo_ships_no_sender_and_the_four_files_are_unchanged
10. the doc names the options, the three things and the NOT CHECKED lines | test: engine/tests/test_g11_v1_pickup_digest_sender.py::Doc::test_doc_names_the_options_the_three_things_and_the_not_checked_lines
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
