**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1918): harden the live ticket intake of tools/feed_events.py `--kv --apply`: the live switch becomes OPT-IN, a per-run cap on creates, control characters and length of the stored title; no cron line with --apply until this row is merged.**

## Scope in and out

In: tools/feed_events.py (the switch read, the cap, the end lines, the docstring), engine/bifrost/kv_intake.py (the title clean-up), engine/tests/test_g11_feed_intake.py (new tests, and the edits of existing test code named below).
Facts (read on PR #718 head cc6885a0, 01-12-2026; the PR is in review, so this row starts AFTER #718 is merged and the line numbers are then re-read): the four non-blocking follow-ups of the non-author APPROVE of #718.
(b) The switch is OPT-OUT. tools/feed_events.py:151-152 holds `KILL_ENV = "BIFROST_FEED_INTAKE_LIVE"` and `OFF = ("0","off","false","no","stop")`; main_kv_apply refuses only when the value is in OFF (feed_events.py:237-239, `REFUSED ... exit 1`). With the variable UNSET the value is "" and the run goes LIVE: `--apply` alone creates rows through guard.write mode create (kv_intake.py:101).
(a) The summary of a live run. On the #718 head the run already prints one line per created row, `created KV row %s stage 0 (rev %s); owner: NOT CHECKED` (feed_events.py:314-315, pinned by Apply::test_create_goes_through_guard_write_create_only :178), and the count is `created=N` inside the `feed intake` line (feed_events.py:312). What is NOT there: a closing line with created, exists, not_checked and deferred together, and no line for a ticket that was not created because of a cap. So (a) here is: keep the per-row line, add the one closing `intake: created=N deferred=M not_checked=K` line, and pin both by tests (the follow-up text "prints no created lines" does not match the head: NOT CHECKED whether it meant another path).
(c) No cap: apply_creates (kv_intake.py:113-136) takes every planned create of one poll; feed_events.py:310 passes `res["creates"]` whole. tools/board_tick.py (main) has `--max-orders` default 20, REFUSED exit 1 when under 1, the rest `deferred`, and prints `deferred=%d` in its end line (board_tick.py:43, :54-56, :140).
(d) The title. kv_intake.title_of / _title_ok (kv_intake.py:52-73) keep any text with a non-blank strip and length up to MAX_TITLE = 1000 (kv_intake.py:15); NUL, newline, tab, other C0/C1 controls, U+2028/2029 and bidi overrides are stored as they come. Nothing in the 36 tests pins a length or a control character (grep on the test file: no hit).
House pattern (read on main): tools/sweep_tick.py is NOT on main (git ls-tree: no such file), so it could not be read. board_tick.py is dry by default, a flag (`--send`) makes it live, a dry run exits 0 ("ran clean"), exit 1 is REFUSED before anything ran (bad numbers, no state folder), exit 2 is anything NOT CHECKED. No tick on main reads an environment switch for its live mode (grep environ in tools/*tick*.py: only BIFROST_HEARTBEATS). So the intake is the one tick with an env switch; this row adds the opt-in env as a second key next to `--apply`, it does not replace the flag.
Out: any change to the poll (poller.poll_once), the Collector, the key or the row fields (stage, title, src, by, ts), the owner rule, the lock, the GET-only guard (_GetOnly), the plan path without --apply; the tower crontab and the env of the tower (Jarvis); any other tick.

## Numbered points

| AP1 | OPT-IN: `--kv --apply` creates rows ONLY when BIFROST_FEED_INTAKE_LIVE is set to the literal `1` after strip (no other text counts, not `true`, not `yes`, not `on`); with it unset, empty or any other text the run polls nothing, reads nothing, writes nothing, prints `intake: live switch not set, dry` and exits 0 | 1 literal value, 0 polls, 0 writes | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::OptIn::test_apply_without_the_switch_is_dry_and_polls_nothing |
| AP2 | the values that stay dry: unset, "", "0", "off", "true", "yes", "on", "2", "1 " with a trailing letter, "stop" all give the dry line and exit 0 with 0 fetch calls, 0 send calls and an empty store; the old refusal text is gone | 9 dry values | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::OptIn::test_every_value_but_the_literal_one_is_dry |
| AP3 | the docs: the docstring of feed_events.py (lines 1-10) says that `--apply` needs BIFROST_FEED_INTAKE_LIVE=1, that no cron line with --apply is installed until this row is merged and the tower owner has set the variable, and the `--apply` help text says the same; no `--print-cron` line is added to this tool | 2 texts | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::OptIn::test_docstring_and_help_say_opt_in_and_no_cron_with_apply |
| AP4 | the audit lines: a live run prints one `created KV row N stage 0 (rev R)` line per created row (as on the head) and ONE closing line `intake: created=N deferred=M not_checked=K` that adds up with the lines above it; a dry run prints no `created` line | 3 rows, 3 lines + 1 closing | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Audit::test_one_created_line_per_row_and_one_closing_count |
| AP5 | the cap: `--max-creates N` (default 20, below 1 is REFUSED exit 1 with the board_tick wording) lets one run create at most N rows; the rest are `deferred` and listed as `deferred: ticket T` lines; with 100 new tickets the first run creates 20, lists 80 deferred, writes 20 guard calls, and the poll state is NOT advanced past the deferred ones, so the next run reads them again and creates the next 20 (a create is idempotent) | cap 20, 100 tickets, 80 deferred | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Cap::test_100_new_tickets_create_20_and_defer_80_then_the_next_run_does_20_more |
| AP6 | the cap bounds: `--max-creates 0` and `--max-creates -1` are REFUSED (exit 1, nothing polled); with 5 new tickets and the default, all 5 are created and deferred is 0 | 2 refused values, 5 created | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Cap::test_cap_below_1_is_refused_and_5_tickets_are_not_deferred |
| AP7 | the title: control characters (C0 U+0000-001F and U+007F, C1 U+0080-009F, U+2028, U+2029, bidi U+202A-202E, U+2066-2069, U+200E/200F) are replaced by one space, runs of spaces collapsed, the result stripped, and cut at 256 characters (MAX_TITLE 1000 becomes 256 for the stored title); when the stored title differs from the issue.get title the row is still created and the run lists `NOT CHECKED: ticket T: title changed (control characters removed / cut to 256)` (exit 2, the poll state advances because the row was written); a title that is empty after the clean-up is NOT CHECKED, no row | 256 characters, 1 note per changed title | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Title::test_control_characters_are_removed_and_length_is_cut_at_256_with_a_note |
| AP8 | the old tests: the 36 existing tests stay green except the two edits named in the Scope: the helper Env.setUp gets the switch set to `1` for every test (one edit, mock.patch.dict(os.environ, {fe.KILL_ENV: "1"})), and test_kill_switch_refuses_before_anything_runs (:199-205) is rewritten to the opt-in form; no other existing test line changes; the edits are made only with Wanda's WO id | 2 edits, 34 untouched | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::OptIn::test_the_old_kill_switch_test_is_replaced_by_the_opt_in_pair |

## Words

New engine text: `intake: live switch not set, dry`; `intake: created=N deferred=M not_checked=K`; `deferred: ticket T`; `NOT CHECKED: ticket T: title changed (control characters removed / cut to 256)`; `REFUSED: --max-creates must be 1 or more`. Reused unchanged: `created KV row N stage 0 (rev R); owner: NOT CHECKED`, `exists: KV row N, not touched`. No UI text.

## Source of truth

tools/feed_events.py:151-152 (KILL_ENV, OFF), tools/feed_events.py:237-239 (the opt-out read, REFUSED exit 1), tools/feed_events.py:310 (creates passed whole to apply_creates), tools/feed_events.py:312-319 (summary and created lines), tools/feed_events.py:320-328 (state advance when not transient), tools/feed_events.py:338 (the --apply help), engine/bifrost/kv_intake.py:15 (MAX_TITLE 1000), engine/bifrost/kv_intake.py:52-73 (title_of, _title_ok), engine/bifrost/kv_intake.py:101 (guard.write mode create), engine/bifrost/kv_intake.py:113-136 (apply_creates), engine/tests/test_g11_feed_intake.py:100-143 (Env), engine/tests/test_g11_feed_intake.py:199-205 (the kill-switch test), tools/board_tick.py:43 and :54-56 (--max-orders 20, REFUSED), tools/board_tick.py:140 (deferred in the end line). All lines are from PR #718 head cc6885a0 or main; re-read after #718 merges.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change decides what a live run creates in the KV (Risk: data); the write path stays guard.write mode create only, no new write kind, no GitHub write. The tower env and crontab are not touched by this row.

## Open questions

1. Exit code of the dry opt-in case. House pattern read on main: board_tick dry run exits 0, REFUSED before anything ran is exit 1, NOT CHECKED is 2; but a missing switch on a cron line could hide a mistake. Owner: Jarvis; default: exit 0 with the line `intake: live switch not set, dry`. Default (proposed, Alan to confirm): exit 0, because the dry mode is a normal clean run in every other tick and exit 2 on every minute would flood the heartbeat with NOT CHECKED.
2. Strip or refuse a title with control characters. Owner: Wanda; default: strip (replace by a space) and create the row with the NOT CHECKED note. Default (proposed, Alan to confirm): strip and note, so one odd title does not block its ticket; refuse is the alternative.
3. Title cap value 256 (the Dum-E title limit named by Jarvis): cut or refuse a longer title. Owner: Jarvis; default: cut at 256 with the note. Default (proposed, Alan to confirm): cut, 256; the real Dum-E limit is NOT CHECKED here (no Dum-E source read).
4. The cap default 20 and the flag name `--max-creates`. Owner: Jarvis; default: 20, same default as board_tick --max-orders. Default (proposed, Alan to confirm): 20 per run, one run per minute, so 1200 rows an hour at most.
5. The edit permission for the existing test code (Env.setUp helper and test_kill_switch_refuses_before_anything_runs, :199-205). Owner: Wanda; default: no edit until Wanda gives a WO id in a message; the builder cites that id in the PR body. Default (proposed, Alan to confirm): the builder stops without a WO id.
6. Cron: no cron line with --apply may be installed, by anyone, until this row is merged AND the tower owner has set BIFROST_FEED_INTAKE_LIVE=1 on purpose; the dry cron line (no --apply) is not affected. Owner: Jarvis; default: no --apply cron line until the merge. Default (proposed, Alan to confirm): hold, and the first live run is by hand with --max-creates 5.
7. Order with #718: this row builds on main after #718 is merged; whether Row 1918 itself is changed instead in #718 is the call of its author. Owner: Jarvis; default: separate row after the merge. Default (proposed, Alan to confirm): hold the build until #718 is merged and re-read the line numbers.

## Definition of done

DoD-1 | AP1: unset switch is dry, poll nothing, exit 0 | engine/tests/test_g11_feed_intake.py::OptIn::test_apply_without_the_switch_is_dry_and_polls_nothing
DoD-2 | AP2: only the literal 1 is live | engine/tests/test_g11_feed_intake.py::OptIn::test_every_value_but_the_literal_one_is_dry
DoD-3 | AP3: docstring and help say opt-in and no cron with --apply | engine/tests/test_g11_feed_intake.py::OptIn::test_docstring_and_help_say_opt_in_and_no_cron_with_apply
DoD-4 | AP4: one created line per row and one closing count | engine/tests/test_g11_feed_intake.py::Audit::test_one_created_line_per_row_and_one_closing_count
DoD-5 | AP5: 100 tickets create 20, defer 80, the next run does 20 more | engine/tests/test_g11_feed_intake.py::Cap::test_100_new_tickets_create_20_and_defer_80_then_the_next_run_does_20_more
DoD-6 | AP6: cap below 1 refused, 5 tickets not deferred | engine/tests/test_g11_feed_intake.py::Cap::test_cap_below_1_is_refused_and_5_tickets_are_not_deferred
DoD-7 | AP7: control characters removed, cut at 256, note listed | engine/tests/test_g11_feed_intake.py::Title::test_control_characters_are_removed_and_length_is_cut_at_256_with_a_note
DoD-8 | AP8: the two edits only, the other tests green | engine/tests/test_g11_feed_intake.py::OptIn::test_the_old_kill_switch_test_is_replaced_by_the_opt_in_pair

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha, the WO id of Wanda's edit permission and the per-AP test results from one command.

## Five items

Size: S
Split: none; one switch, one cap, one title clean-up and their tests, one PR after #718 is merged. Risk is data: a live run now creates rows only on an explicit switch, at most 20 per run, with a clean title
Risk: data
Test cases:
1. --apply with the switch unset polls nothing, writes nothing, prints the dry line, exit 0 | test: engine/tests/test_g11_feed_intake.py::OptIn::test_apply_without_the_switch_is_dry_and_polls_nothing
2. every value but the literal 1 (0, off, true, yes, on, 2, stop, empty) stays dry | test: engine/tests/test_g11_feed_intake.py::OptIn::test_every_value_but_the_literal_one_is_dry
3. the docstring and the help text say opt-in and no cron with --apply | test: engine/tests/test_g11_feed_intake.py::OptIn::test_docstring_and_help_say_opt_in_and_no_cron_with_apply
4. 3 new tickets give 3 created lines and one closing count line that adds up | test: engine/tests/test_g11_feed_intake.py::Audit::test_one_created_line_per_row_and_one_closing_count
5. 100 new tickets create 20, defer 80, and the next run creates 20 more | test: engine/tests/test_g11_feed_intake.py::Cap::test_100_new_tickets_create_20_and_defer_80_then_the_next_run_does_20_more
6. a cap of 0 or -1 is refused, 5 tickets with the default are all created | test: engine/tests/test_g11_feed_intake.py::Cap::test_cap_below_1_is_refused_and_5_tickets_are_not_deferred
7. a title with NUL, newline, bidi and 300 characters is stored clean, cut at 256, with a note | test: engine/tests/test_g11_feed_intake.py::Title::test_control_characters_are_removed_and_length_is_cut_at_256_with_a_note
8. the old kill-switch test is replaced by the opt-in pair, the other tests are unchanged | test: engine/tests/test_g11_feed_intake.py::OptIn::test_the_old_kill_switch_test_is_replaced_by_the_opt_in_pair
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
