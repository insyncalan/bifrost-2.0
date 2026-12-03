**Bug (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N16b): docs/exit-tick-install.md says "No BUILD_EXIT_CHECKED writer is named yet" and "A later row names the writer", but the writer exists on main (`--db`, row 1968), and nothing tests that the doc and the tool agree.**

## Scope in and out

In: docs/exit-tick-install.md (the section "First PR: dry only", lines 18-19), one new test file.
Facts (read on main c92ea03f, 03-12-2026): docs/exit-tick-install.md:18 says "No BUILD_EXIT_CHECKED writer is named yet. `--apply` writes nothing and exits 2 with `REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named`." and :19 says "`outbox_job_writer` ... exists but is not wired. A later row names the writer (a guarded KV event write) and the delivery of the job to the lead." The tool says the opposite: tools/exit_tick.py:13 "--db LEDGER names the writer (row 1968): ledger_writer = the BUILD_EXIT_CHECKED event through ledger.submit ... and the builder job through outbox_job_writer"; `ledger_writer` is defined at tools/exit_tick.py:113; `--db` is an argument at tools/exit_tick.py:296; `--apply` with no writer (no `--db`, none injected) still prints `REFUSED_APPLY` (tools/exit_tick.py:37, :309). A run that names the writer prints `exit_tick writer=ledger-event+outbox-job` before the summary (tools/exit_tick.py:13). The wrapper tools/exit_tick_run.py passes no `--runlog` and no `--db` (tools/exit_tick_run.py:12), so a wrapper `--apply` still ends REFUSED, exit 2. The delivery of the job to the lead: NOT CHECKED (no sender is read in this row).
Out: any code change, the facts producer (tools/exit_facts.py), wiring `--db` into the wrapper, any other install doc, the tower.
Rule used: an install doc never says a thing is missing that main has, and never says a thing works that the wrapper does not do.

## Numbered points

| AP1 | the "First PR: dry only" section of docs/exit-tick-install.md is replaced by a section that says: the writer is named, `tools/exit_tick.py --db LEDGER` (row 1968), and the wrapper does not pass it yet, so a wrapper `--apply` is still REFUSED | the old two sentences are gone, the new section names `--db`, `ledger_writer` and the wrapper limit | no layout | no layout | tests | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_names_the_writer_and_the_wrapper_limit |
| AP2 | the doc does not contain "No BUILD_EXIT_CHECKED writer is named yet" or "A later row names the writer" in any case or spacing, while `tools/exit_tick.py` defines `ledger_writer` and takes `--db` (the test reads both files, so a future removal of the writer makes the old sentence true again and the test says so) | 0 hits of the old sentences | no layout | no layout | tests | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_does_not_contradict_the_writer |
| AP3 | the REFUSED words the doc quotes are exactly the `REFUSED_APPLY` text of tools/exit_tick.py | "equal" | no layout | no layout | tests | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_quoted_refused_words_equal_the_tool_constant |
| AP4 | the test fails (red) on main before the doc change: AP2 finds the old sentence in the unchanged doc | "red on main, green after" | no layout | no layout | tests | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_old_sentences_are_detected_by_the_check |
| AP5 | hostile input: a doc or tool file that is missing, a symlink, a folder, not UTF-8 or over 8 MiB gives one NOT CHECKED line from the test helper (a failed assertion with the reason), never a traceback from the helper | 1 line | no layout | no layout | tests | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Helper::test_unreadable_file_is_not_checked |

## Words

None new in code. The doc gets new sentences (the builder writes them from the Facts above; no number or flag is invented): the writer is `tools/exit_tick.py --db LEDGER`; the wrapper passes no `--db` or `--runlog`; the delivery of the job to the lead is NOT CHECKED.

## Source of truth

tools/exit_tick.py (`ledger_writer`, `REFUSED_APPLY`, `--db`, docstring line 13), tools/exit_tick_run.py (docstring line 12), docs/exit-tick-install.md, row 1968 (the writer).
First cited fact: docs/exit-tick-install.md:18 (read on main).

## Guarded

GUARDED: not checked (docs and one test file only; no .github/ file, no CODEOWNERS entry read).

## Open questions

1. NOT CHECKED: whether a later row will wire `--db` into the wrapper; the doc says only what main does today. Owner: the coordinator. Ruling: pending.
2. NOT CHECKED: the delivery of the builder job to the lead (no sender read). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the section is replaced | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_names_the_writer_and_the_wrapper_limit
DoD-2 | AP2: the doc does not contradict the writer | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_does_not_contradict_the_writer
DoD-3 | AP3: the quoted REFUSED words equal the constant | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_quoted_refused_words_equal_the_tool_constant
DoD-4 | AP4: the check detects the old sentences | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_old_sentences_are_detected_by_the_check
DoD-5 | AP5: unreadable files are NOT CHECKED | engine/tests/test_g11_v1_exit_tick_doc_writer.py::Helper::test_unreadable_file_is_not_checked

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (one doc section and one small test file; no code changed)
Risk: none
Test cases:
1. the doc names the writer and the wrapper limit | test: engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_names_the_writer_and_the_wrapper_limit
2. the doc does not contradict the writer | test: engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_doc_does_not_contradict_the_writer
3. the quoted REFUSED words equal the tool constant | test: engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_quoted_refused_words_equal_the_tool_constant
4. the check detects the old sentences | test: engine/tests/test_g11_v1_exit_tick_doc_writer.py::Doc::test_old_sentences_are_detected_by_the_check
5. an unreadable file is NOT CHECKED, not a traceback | test: engine/tests/test_g11_v1_exit_tick_doc_writer.py::Helper::test_unreadable_file_is_not_checked
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
