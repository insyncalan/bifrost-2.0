**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N7c): the by-eye runner seam: `engine/bifrost/byeye_run.py` and `tools/byeye_tick.py` list the tickets at QA that still owe a by-eye look, hand each to an INJECTED runner that starts a fresh reader, check what comes back with the rules of `byeye.py`, and put the `BYEYE` comment line in an outbox file; no model call and no GitHub call in repo code (plan P3 gap 3: "no Sonnet/by-eye runner (byeye.py only checks a comment line)"; third of N7a to N7e).**

## Scope in and out

In: engine/bifrost/byeye_run.py (new, pure), tools/byeye_tick.py (new), docs/byeye-tick-install.md (new), engine/tests/test_g11_v1_byeye_run.py (new). No change to byeye.py, qa_feed.py or qa_tick.py.
Facts (read on main c92ea03f, 03-12-2026):
1. byeye.py is PURE glue that only READS a comment line: the line is the first line of a PR comment `BYEYE <PR> <sha8> OK (<Name>, widths 1400 900)` (byeye.py:1-2; the regex is read_record.BYEYE, read_record.py:97, `parse_byeye_line` :100). `oks_of(ticket, facts, owner)` (byeye.py:33-81) returns `(oks, notes)` and drops, with a REFUSED note, a looker who is a relay/bot login, not login-shaped, a word for nobody, in two scripts, or the PR author or the row owner. Its LIMIT lines say: that a fresh reader looked at widths 1400 and 900 "is the reader's word, not checked by this code" (byeye.py:5); the line carries no verdict but OK, a failed by-eye is a READ CHANGES or no line (byeye.py:9).
2. Nothing in the repo STARTS a reader: grep for a caller of byeye finds only qa_feed (qa_feed.py:160, which reads the comments of the facts file) and the tests; qa_tick's start step is recording only (qa_tick.py:5-6).
3. Who needs a by-eye: `qa_feed.need_of(ticket, row, f, numstat, merge_base)` (qa_feed.py:74) gives `need["by_eye"]` from the declared size and risk and the git diff; the facts file (NEW-N7b output) supplies `start.repo`, `start.head` and `named.body`; `qa_tick.git_numstat` and `qa_tick.git_merge_base` (qa_tick.py:65, :77) are the git readers. The PR facts folder `<ticket>-<head8>.json` of tools/gh_facts_collect.py holds `byeyes`, `pr`, `head8`, `pr_author` (qa_feed.py:114-127, byeye.py:33-50).
4. The by-eye line reaches the ledger through the row's `qa[head8]` list as a `by_eye` line made by qa_reads (qa_record.py docstring "SCHEMA ROOM FOR A LATER by_eye LINE"; qa_feed.py:5-10). So the only thing missing is the COMMENT, which a fresh reader writes; this row produces the text of that comment as a file line.
5. Posting to GitHub is the relay's (Dum-E) job in this repo: tools never call GitHub write endpoints (tools/read_tick.py:2 "never calls GitHub", tools/qa_tick.py:6 "no GitHub"). So the seam ends at an outbox file.
Out: starting a model or a browser (no model call in repo code), posting the comment (relay), the READ comment (a different reader and line, `READ <pr> <sha8> APPROVE|CHANGES`, read_tick), a cron line and a JOBS key (this tool is NOT scheduled by this row; scheduling it is a later row and needs a JOBS key plus an existing-test edit, which needs a grant, the grant WO id), changes to byeye.py.
Rule used: a reader's word is a claim, never a pass: the returned name goes through the SAME rules as a posted comment (`byeye.oks_of`) before its line is written, and a name that fails is dropped with a REFUSED line; the tool turns nothing live on its own: the runner starts only behind a switch file a person makes.

## Numbered points

| AP1 | `byeye_run.orders(rows, facts, gh_dir, numstat, load, merge_base)` (PURE except the injected readers) lists one order for each ticket at KV engine stage 3 whose `qa_feed.need_of` says `by_eye` true AND for which `byeye.oks_of` over the PR facts of the row's head gives no ok; a ticket that does not need a by-eye, or already has an ok on this head, or whose need or facts cannot be made (NOT CHECKED line) has no order | 1 order of 4 tickets | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Orders::test_only_a_ticket_that_needs_a_by_eye_and_has_no_ok_gets_an_order |
| AP2 | an order is `{ticket, pr, head, head8, widths: [1400, 900], not_readers: [the PR author, the row owner as given], line_form: "BYEYE <pr> <head8> OK (<Name>, widths 1400 900)"}` with exactly these keys, json-safe, no secret and no path of the tower | "keys equal the text" | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Orders::test_the_order_has_exactly_the_documented_keys |
| AP3 | `byeye_run.take(order, answer, now)` checks an answer `{reader, ok, note}` from the runner: `ok` must be exactly `true` and `reader` a text; the line `BYEYE <pr> <head8> OK (<reader>, widths 1400 900)` is built and sent through `byeye.oks_of` as a synthetic comment; a reader who is the author, the owner, a bot or relay login, a look-alike, a word for nobody, not login-shaped, or in two scripts is REFUSED (no line); `ok` false gives `no by-eye ok` (no line, the note is reported); the built line round-trips through `read_record.parse_byeye_line` to the same pr, sha8 and name | 1 line, 6 refusals | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Take::test_answer_is_checked_with_the_byeye_rules_before_a_line_is_made |
| AP4 | dry (default): `python3 tools/byeye_tick.py --kv --facts FILE --gh-facts DIR --outbox FILE` prints the orders as one json document and the line `byeye_tick orders=<n> ran=0 lines=0 not_checked=<n>`, calls NO runner, opens the KV read-only and writes nothing, not even the outbox | 0 runner calls, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Tool::test_dry_lists_orders_and_calls_no_runner_and_writes_nothing |
| AP5 | live gate: `--run` needs `--runner-cmd PATH` and `--live-file FILE` (a regular file a person made); without the file `REFUSED: --run needs --live-file FILE and that file must exist`, exit 2, runner not called; with it, each order is given as one json line on the STDIN of `PATH` (an argv list, never a shell), its stdout (at most 64 KiB, first line only) is the answer, a timeout (`--timeout`, default 600) or an exit other than 0 is NOT CHECKED for that ticket, at most `--max-runs N` (default 1) orders per pass | 0 runs without the file | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Tool::test_run_needs_the_switch_file_a_runner_and_obeys_max_runs |
| AP6 | an accepted line is appended to the outbox file as one json line `{ticket, pr, head8, body: "<the line>"}` (O_APPEND, regular file only, lstat + O_NOFOLLOW + fstat, a FIFO or symlink outbox is REFUSED); the same (ticket, head8) already in the outbox is not appended twice; the tool never calls GitHub | 1 line, a rerun adds 0 | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Tool::test_outbox_line_is_appended_once_and_a_hostile_outbox_is_refused |
| AP7 | hostile runner output and files: an answer that is not json, a json that is not an object, nested 100k deep, `NaN`, bad UTF-8, a 70 MB stdout, a reader of 10 000 characters, a facts or gh-facts file that is a FIFO, symlink or folder: one `NOT CHECKED: ticket <t>: ...` line, exit 2, never a traceback; KeyboardInterrupt and SystemExit from the runner propagate; exit 0 all done or nothing to do, 1 a REFUSED reader, 2 anything NOT CHECKED | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Hostile::test_bad_runner_output_and_files_are_not_checked_never_a_traceback |
| AP8 | chain with the consumer: with a fake runner that answers a valid reader, the outbox body placed as the comment of the PR facts file makes `qa_feed.feed_one` produce a `by_eye` pass line on the head (the loop closes without a model) | "by_eye line pass" | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Chain::test_the_outbox_line_becomes_a_by_eye_pass_line_through_qa_feed |
| AP9 | docs/byeye-tick-install.md states: what the tool does, the switch file, the order json, the answer json, and WHAT THE OWNER OR RELAY MUST PROVIDE: (a) an executable `--runner-cmd` that starts a fresh Sonnet reader (not the builder, not the PR author or the row owner), has it look at the preview of the head at widths 1400 and 900, and prints one json line `{"reader": "<login-shaped name>", "ok": true|false, "note": "..."}`; (b) a poster that takes outbox lines and posts each body as the FIRST line of a PR comment; (c) a preview of the PR head the reader can open | the 3 items and the switch named | no layout | no layout | tests | engine/tests/test_g11_v1_byeye_run.py::Doc::test_doc_says_what_the_owner_must_provide |

## Words

New printed words (tools/byeye_tick.py):
1. `byeye_tick orders=<n> ran=<n> lines=<n> not_checked=<n>`
2. `REFUSED: --run needs --live-file FILE and that file must exist`
3. `REFUSED: --run needs --runner-cmd PATH`
4. `no by-eye ok: <note>` (the reader said ok false)
5. `REFUSED: ticket <t>: reader <name>: <the byeye.oks_of reason>`
6. `NOT CHECKED: ticket <t>: <why>`
The comment line itself is the existing form of read_record.BYEYE: no new comment word.

## Source of truth

engine/bifrost/byeye.py (oks_of, rules and LIMITs), read_record.py:97-106 (BYEYE, parse_byeye_line), qa_feed.py (need_of, feed_one), qa_record.py (the by_eye line schema room), tools/qa_tick.py (git readers), tools/gh_facts_collect.py (PR facts), engine/tests/test_g11_byeye.py.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). engine/bifrost, tools/, docs/ and engine/tests/ only.

## Open questions

1. WHAT THE OWNER OR RELAY MUST PROVIDE (NOT CHECKED, nothing of it is in this repo): the reader runner (a fresh Sonnet session that opens the preview and answers the json), the preview host for the head, and the poster of the comment. The row proves the seam with fakes only. Who owns each is for the lead to say (the lead). Owner: the coordinator. Ruling: pending.
2. Whether a failed look should become a `READ CHANGES` comment by the reader: byeye.py says a failed by-eye is a READ CHANGES or no line (byeye.py:9); this row writes nothing for `ok` false and only reports the note. NOT CHECKED whether a person wants an outbox line for it. Owner: the coordinator. Ruling: pending.
3. Reader independence is the reader's word: the code checks the name only (byeye.py:5). A reader that lies about being fresh is not detectable here. Owner: the coordinator. Ruling: pending.
4. How many tickets at once need a by-eye in practice, and the right `--max-runs` and `--timeout` defaults: NOT CHECKED, guesses (1 and 600 s). Owner: the coordinator. Ruling: pending.
5. Not scheduled: no cron line, no heartbeat key in this row (see Out). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: orders only for a ticket that owes a by-eye | engine/tests/test_g11_v1_byeye_run.py::Orders::test_only_a_ticket_that_needs_a_by_eye_and_has_no_ok_gets_an_order
DoD-2 | AP2: the order keys | engine/tests/test_g11_v1_byeye_run.py::Orders::test_the_order_has_exactly_the_documented_keys
DoD-3 | AP3: the answer is checked with the byeye rules | engine/tests/test_g11_v1_byeye_run.py::Take::test_answer_is_checked_with_the_byeye_rules_before_a_line_is_made
DoD-4 | AP4: dry calls no runner | engine/tests/test_g11_v1_byeye_run.py::Tool::test_dry_lists_orders_and_calls_no_runner_and_writes_nothing
DoD-5 | AP5: the live gate | engine/tests/test_g11_v1_byeye_run.py::Tool::test_run_needs_the_switch_file_a_runner_and_obeys_max_runs
DoD-6 | AP6: the outbox | engine/tests/test_g11_v1_byeye_run.py::Tool::test_outbox_line_is_appended_once_and_a_hostile_outbox_is_refused
DoD-7 | AP7: hostile output | engine/tests/test_g11_v1_byeye_run.py::Hostile::test_bad_runner_output_and_files_are_not_checked_never_a_traceback
DoD-8 | AP8: the loop closes through qa_feed | engine/tests/test_g11_v1_byeye_run.py::Chain::test_the_outbox_line_becomes_a_by_eye_pass_line_through_qa_feed
DoD-9 | AP9: the doc says what the owner provides | engine/tests/test_g11_v1_byeye_run.py::Doc::test_doc_says_what_the_owner_must_provide

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one pure module, one thin tool, one doc, one test file; the runner is an argument)
Risk: data
Test cases:
1. only a ticket that needs a by-eye and has no ok gets an order | test: engine/tests/test_g11_v1_byeye_run.py::Orders::test_only_a_ticket_that_needs_a_by_eye_and_has_no_ok_gets_an_order
2. the order has exactly the documented keys | test: engine/tests/test_g11_v1_byeye_run.py::Orders::test_the_order_has_exactly_the_documented_keys
3. an answer is checked with the byeye rules before a line is made | test: engine/tests/test_g11_v1_byeye_run.py::Take::test_answer_is_checked_with_the_byeye_rules_before_a_line_is_made
4. dry lists orders, calls no runner, writes nothing | test: engine/tests/test_g11_v1_byeye_run.py::Tool::test_dry_lists_orders_and_calls_no_runner_and_writes_nothing
5. --run needs the switch file and a runner and obeys --max-runs | test: engine/tests/test_g11_v1_byeye_run.py::Tool::test_run_needs_the_switch_file_a_runner_and_obeys_max_runs
6. the outbox line is appended once and a hostile outbox is refused | test: engine/tests/test_g11_v1_byeye_run.py::Tool::test_outbox_line_is_appended_once_and_a_hostile_outbox_is_refused
7. bad runner output and files are NOT CHECKED, never a traceback | test: engine/tests/test_g11_v1_byeye_run.py::Hostile::test_bad_runner_output_and_files_are_not_checked_never_a_traceback
8. the outbox line becomes a by_eye pass line through qa_feed | test: engine/tests/test_g11_v1_byeye_run.py::Chain::test_the_outbox_line_becomes_a_by_eye_pass_line_through_qa_feed
9. the doc says what the owner must provide | test: engine/tests/test_g11_v1_byeye_run.py::Doc::test_doc_says_what_the_owner_must_provide
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
