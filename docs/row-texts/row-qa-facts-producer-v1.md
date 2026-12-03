**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N7b): `tools/qa_facts_make.py`, the producer of the facts file that `tools/qa_tick.py --facts` reads: it reads the QA Server run folder of the head (written by `tools/qa_server/qa_run.sh`) and writes the QA_CHECK_RESULT lines (test_honesty, ci, server) with the start and named facts; dry first, it starts no QA run unless a person has switched it on (plan P3 gap 2: "qa_tick --facts is a hand file"; second of N7a to N7e).**

## Scope in and out

In: tools/qa_facts_make.py (new), docs/qa-facts-install.md (new), engine/tests/test_g11_v1_qa_facts_make.py (new). No change to qa_run.sh, qa_glue.py, qa_tick.py or any engine module.
Facts (read on main c92ea03f, 03-12-2026):
1. The consumer: `tools/qa_tick.py --kv --facts FILE` reads `{ticket: {start, named, reads, order, apply}}` (qa_tick.py:13, :189). The shapes, from engine/tests/test_g13_qa_tick_cli.py:26-32: start `{repo, head, base, verdict_heads, facts_verdict}` (qa_start.py:14-16), named `{body, added}` (qa_named.py:5-6), order and apply `{head, need, lines}` (qa_order.py:6, qa_apply.py:5), reads `{head, need, reads, oks, author}` (qa_reads.py). With `--gh-facts`, qa_feed.feed_all MAKES need, reads and the read and by_eye lines and keeps every other line as it is (qa_feed.py:130-139, :184-196); it needs start.repo, start.head == the row head, and named.body (qa_feed.py:74-95). So this row must supply start, named and the test_honesty, ci and server lines; reads comes from qa_feed.
2. Nothing writes that file today: grep of tools/ and engine/ finds no writer of a facts file with `order`/`apply` lines; the qa_tick docstring calls it "a json file" input (qa_tick.py:13). qa_tick's start step is RECORDING only (qa_tick.py:5-6: "start, named, reads and order stay recording (no qa_run.sh, no GitHub)"), so nothing in the repo runs qa_run.sh either.
3. qa_run.sh: `bash tools/qa_server/qa_run.sh <pr>` clones the PR head and writes `$FACTS/<pr>-<head8>/` with verdict.txt (last line `QA <pr> <head8> PASS|QA_FAILED|NOT_CHECKED <what>`), test_honesty.json, and for PR runs ci_runs.json and ci.txt (qa_run.sh:30, :72, :117-135; docs/qa-server.md "Where the run files go"). Default `$FACTS` = `/home/creaite/bifrost2/qa-runs/facts` (qa_run.sh:13-14). It says in its own words that scope, read and by-eye are NOT RUN (qa_run.sh:9).
4. The readers of that folder exist: qa_glue.server_verdict (qa_glue.py:32), run_stamp (:48, run_id = whole seconds of the verdict.txt mtime, finished_at ISO), server_line (:65), ci_line (:78), and qa_results.result (qa_results.py:38) for the test_honesty line. TRAP found on main: `qa_glue.read_run(run_dir, ticket, ...)` (qa_glue.py:57) compares the ref word of verdict.txt with `str(ticket)` (qa_glue.py:40), but a PR run's ref is the PR number, not the row number. So the producer must check the verdict with `server_verdict(run_dir, <pr as text>, head)` and build the line with `qa_results.result("test_honesty", code, honesty_json_text, <ticket>, head, run_id, finished_at)` itself. Second TRAP: qa_run.sh writes ci_runs.json as `[{name,status,conclusion}]` with NO head_sha (qa_run.sh:122), while `qa_glue.ci_line` keeps only runs whose `head_sha == head` (qa_glue.py:85); so on the real file ci_line gives "not checked" every time. The producer adds `head_sha` (the folder is for exactly that head) before calling ci_line. The job name ci_line looks for is `engine` (qa_glue.py:21).
5. Row fields: the PR number is `row["pr"]` and the head `row["gh_state"]["head_sha"]` (qa_feed.py:114-118, :74-77). The tickets at stage 3 come from `qa_tick._tickets(rows)` (qa_tick.py:30-44); KV is opened read-only with `kv_ledger.cli_open(by)` (kv_ledger.py:223). The tests added by the head: `exit_check.tests_changed(repo, base, head)` (exit_check.py:34); the DoD ids come from the ticket body (`qa_named.named_tests`); the base is `git merge-base origin/main <head>` (qa_tick.git_merge_base, qa_tick.py:77).
6. No scope producer exists in this repo: tools/ has no scope script (ls tools), `qa_results.CHECKS = ("scope", "test_honesty")` (qa_results.py:19) takes a script's output but nothing here runs one. A `scope` line missing means `owed`, so QA_PASSED can NOT come out of this chain; QA_FAILED can (qa.verdict: any fail wins). See Open question 1.
Out: the `scope` line (no script in this repo), the read and by_eye lines (qa_feed makes them), the wrapper and cron (NEW-N7a), the apply step (qa_tick --apply, tested in NEW-N7d), the QA Server box itself, GitHub.
Rule used: a run folder that is missing, for another head or ref, or unreadable is NOT CHECKED, never a pass and never a guessed line; the tool does not touch the QA Server unless a person has made the switch file.

## Numbered points

| AP1 | dry (default): for each ticket at KV engine stage 3 with a PR and a full head, the tool reads `RUNS/<pr>-<head8>/` and PRINTS the facts it would write, `would write N tickets`, and writes no file, starts no process, puts nothing in the KV (the KV handle is read-only) | 0 files, 0 runner calls | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Dry::test_dry_prints_and_writes_nothing |
| AP2 | a PASS run folder gives a test_honesty line `{check, ticket, head, result: pass, run_id, finished_at, exit_code, files, deleted, skips, asserts, errors}` through `qa_results.result` with the ROW number as ticket and the PR number checked against the verdict.txt ref; a QA_FAILED folder naming `test_honesty` gives result fail; a folder whose verdict.txt names another ref or head8 is NOT CHECKED, no line | pass, fail, not checked in 3 cases | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_test_honesty_line_uses_the_pr_ref_and_the_row_ticket |
| AP3 | the ci line is made from ci_runs.json with `head_sha` of the folder's head added to each run: `[{name: engine, status: completed, conclusion: success}]` gives pass, `failure` gives fail, an unfinished or missing file gives not checked (no line when the folder has no ci_runs.json: a local run) | "pass, fail, not checked" | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_ci_line_gets_the_head_sha_the_file_does_not_carry |
| AP4 | the server line (qa_glue.server_line): a QA_FAILED verdict naming `tests:<module>` or `npm_ci` gives a `server` fail line, PASS gives a `server` pass line, anything else no line; run_id and finished_at of every line come from `qa_glue.run_stamp` (verdict.txt mtime, whole seconds) | 3 cases | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_server_line_and_run_stamp |
| AP5 | the entry of one ticket holds `start {repo: --repo, head, base: merge-base, verdict_heads: [head] when the folder has a valid verdict else [], facts_verdict: bool}`, `named {body: BODIES[ticket], added: tests_changed}`, and `order` and `apply` each `{head, need: {test_honesty, scope, ci: true, read: false, by_eye: false}, lines}` with the same lines; no `scope` line is invented; a ticket with no body, no pr, no head or an unreadable base is NOT CHECKED (one line) and has no entry | "entry keys equal the text" | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Entry::test_entry_has_start_named_order_apply_and_no_invented_scope |
| AP6 | `--write` writes the whole file at once (temp file in the same folder, fsync, `os.replace`), mode 0600, only when `--out` is a path whose folder exists; an `--out` that is a FIFO, a symlink or a folder is REFUSED, exit 2; a ticket not checked is left out of the file (no half entry) and the old entry of an earlier run does not stay | "file equals the entries" | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Write::test_write_is_atomic_0600_and_refuses_hostile_out |
| AP7 | LIVE gate: `--run` alone is `REFUSED: --run needs --live-file FILE and that file must exist`, exit 2, runner not called; with the switch file present (a regular file made by a person) the tool runs `bash <checkout>/tools/qa_server/qa_run.sh <pr>` through the injected runner for each ticket that has NO valid folder for its head, at most `--max-runs N` per pass (default 1), under a non-blocking lock next to `--out`; a runner exit other than 0, 1, 2 or a timeout is NOT CHECKED for that ticket; the row creates no switch file and the doc says "the switch stays off until a person creates it" | 0 runs without the file, N runs with it | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Live::test_run_needs_the_switch_file_and_obeys_max_runs |
| AP8 | hostile input: a bodies or base file that is a FIFO, symlink, folder, bigger than 8 MiB, bad UTF-8, nested json 100k deep, `NaN`, or not an object gives one `NOT CHECKED: ...` line and exit 2, never a traceback; a verdict.txt or ci_runs.json of 70 MB or a FIFO is not read (lstat, O_NONBLOCK, O_NOFOLLOW, fstat); a ticket id that is not digits is skipped with a line; KeyboardInterrupt and SystemExit propagate; exit 0 all made, 1 a rule REFUSED, 2 anything NOT CHECKED | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Hostile::test_hostile_files_are_not_checked_never_a_traceback |
| AP9 | the file this tool writes is accepted by the consumer: `qa_tick.kv_run` over fake KV rows with that file (dry) gives 0 `facts not read` and 0 `the <step> facts were not read` for `start`, `named`, `order`, `apply` (reads is made by qa_feed, so it is the one NOT CHECKED left without --gh-facts) | 4 steps read | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Consumer::test_qa_tick_reads_every_step_the_producer_wrote |
| AP10 | docs/qa-facts-install.md names the command, the inputs (`--bodies`, `--repo`, `--runs` default `/home/creaite/bifrost2/qa-runs/facts`), the switch file, `--max-runs`, that `scope` has no producer here, and what the QA Server owner must provide (the box, `gh` login, the load gate, a checkout of the repo with `origin/main` fetched) | 6 items present | no layout | no layout | tests | engine/tests/test_g11_v1_qa_facts_make.py::Doc::test_doc_names_inputs_switch_and_the_scope_gap |

## Words

New printed words (tools/qa_facts_make.py):
1. `would write <n> tickets` (dry) and `wrote <n> tickets to <path>` (--write)
2. `REFUSED: --run needs --live-file FILE and that file must exist`
3. `NOT CHECKED: ticket <t>: no QA run folder for head <head8> (RUNS/<pr>-<head8>)`
4. `NOT CHECKED: ticket <t>: <why>` (verdict for another ref or head, no body, no pr, no head, base not read)
5. `started: qa_run.sh <pr> (ticket <t>)` and `NOT CHECKED: ticket <t>: qa_run.sh did not finish (<reason>)`
6. `REFUSED: --out <path> is not a regular file or a new file in an existing folder`
Existing words reused: `NOT CHECKED:` and `REFUSED:` as everywhere.

## Source of truth

engine/bifrost/qa_glue.py (server_verdict, run_stamp, server_line, ci_line), qa_results.py (result), qa_feed.py, qa_start.py, qa_named.py, qa_order.py, qa_apply.py, tools/qa_tick.py (consumer, `_tickets`, `git_merge_base`), tools/qa_server/qa_run.sh, docs/qa-server.md, tools/exit_facts.py (the model of a facts producer: dry default, `--write` atomic, 0600), engine/bifrost/exit_check.py:34.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). tools/, docs/ and engine/tests/ only.

## Open questions

1. SCOPE LINE: no `scope` check producer is in this repo (no tools/ file; qa_run.sh:9 says scope needs a ticket spec). Until one exists a ticket can fail but never pass: QA_PASSED stays owed. NOT CHECKED whether the clark scope script is to be called here or a later row is wanted; this needs a ruling from the lead (the lead) before the chain is called complete. Owner: the coordinator.
2. The QA Server box: whether the tower or the QA box runs this tool, where `gh` is logged in, and the real `$FACTS` path on it are NOT CHECKED. The owner provides the box, `gh` access and the checkout; this row proves everything with fake run folders in temp dirs. Owner: the coordinator. Ruling: pending.
3. A run takes minutes (npm ci, tests under the load gate): `--timeout` default 1800 s is a guess, NOT CHECKED against a real run; qa_run.sh `rm -rf` its own `pr-<N>` clone folder (qa_run.sh:21; the clone folder is removed first) so two runs of one PR must not overlap (the lock covers one tool, not a hand run). Owner: the coordinator. Ruling: pending.
4. For a local `--repo` run the ref in verdict.txt is `local` (qa_run.sh:28); the producer only reads PR-form folders. NOT CHECKED whether the box also uses the local form. Owner: the coordinator. Ruling: pending.
5. `tests_changed` reads git in `--repo`; whether that checkout has the head fetched is NOT CHECKED (a missing head is a NOT CHECKED line for that ticket). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: dry prints and writes nothing | engine/tests/test_g11_v1_qa_facts_make.py::Dry::test_dry_prints_and_writes_nothing
DoD-2 | AP2: the test_honesty line | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_test_honesty_line_uses_the_pr_ref_and_the_row_ticket
DoD-3 | AP3: the ci line | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_ci_line_gets_the_head_sha_the_file_does_not_carry
DoD-4 | AP4: the server line and the stamp | engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_server_line_and_run_stamp
DoD-5 | AP5: the entry | engine/tests/test_g11_v1_qa_facts_make.py::Entry::test_entry_has_start_named_order_apply_and_no_invented_scope
DoD-6 | AP6: atomic write | engine/tests/test_g11_v1_qa_facts_make.py::Write::test_write_is_atomic_0600_and_refuses_hostile_out
DoD-7 | AP7: the live gate | engine/tests/test_g11_v1_qa_facts_make.py::Live::test_run_needs_the_switch_file_and_obeys_max_runs
DoD-8 | AP8: hostile input | engine/tests/test_g11_v1_qa_facts_make.py::Hostile::test_hostile_files_are_not_checked_never_a_traceback
DoD-9 | AP9: the consumer reads it | engine/tests/test_g11_v1_qa_facts_make.py::Consumer::test_qa_tick_reads_every_step_the_producer_wrote
DoD-10 | AP10: the doc | engine/tests/test_g11_v1_qa_facts_make.py::Doc::test_doc_names_inputs_switch_and_the_scope_gap

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one tool, one doc, one test file; the runner is an injected function in the same tool)
Risk: data
Test cases:
1. dry prints and writes nothing | test: engine/tests/test_g11_v1_qa_facts_make.py::Dry::test_dry_prints_and_writes_nothing
2. the test_honesty line uses the PR ref and the row ticket | test: engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_test_honesty_line_uses_the_pr_ref_and_the_row_ticket
3. the ci line gets the head_sha the file does not carry | test: engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_ci_line_gets_the_head_sha_the_file_does_not_carry
4. the server line and the run stamp | test: engine/tests/test_g11_v1_qa_facts_make.py::Lines::test_server_line_and_run_stamp
5. the entry has start, named, order, apply and no invented scope | test: engine/tests/test_g11_v1_qa_facts_make.py::Entry::test_entry_has_start_named_order_apply_and_no_invented_scope
6. the write is atomic, 0600 and refuses a hostile out | test: engine/tests/test_g11_v1_qa_facts_make.py::Write::test_write_is_atomic_0600_and_refuses_hostile_out
7. --run needs the switch file and obeys --max-runs | test: engine/tests/test_g11_v1_qa_facts_make.py::Live::test_run_needs_the_switch_file_and_obeys_max_runs
8. hostile files are NOT CHECKED, never a traceback | test: engine/tests/test_g11_v1_qa_facts_make.py::Hostile::test_hostile_files_are_not_checked_never_a_traceback
9. qa_tick reads every step the producer wrote | test: engine/tests/test_g11_v1_qa_facts_make.py::Consumer::test_qa_tick_reads_every_step_the_producer_wrote
10. the doc names inputs, the switch and the scope gap | test: engine/tests/test_g11_v1_qa_facts_make.py::Doc::test_doc_names_inputs_switch_and_the_scope_gap
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
