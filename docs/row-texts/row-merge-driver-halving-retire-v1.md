**Bug (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N9): `engine/bifrost/merge_driver.py` (`drive_halving`, and `drive_merge`, `drive_merge_failed`) has no caller outside its own test; the row marks the module unused and pins that with tests, and does NOT wire it into `queue_tick`.**

## Scope in and out

In: engine/bifrost/merge_driver.py (the module docstring only: a first line that says it is unused and why), new tests engine/tests/test_g11_v1_n9_merge_driver_retired.py.
Facts (read on main c92ea03f, 03-12-2026):
- `drive_halving(prs, combined, facts_of, live=False, write=None)` (merge_driver.py:163) feeds Mergify's halving model `merge_path.run_queue` with real combined results and builds MERGED or MERGE_FAILED ledger envelopes. `grep -rn "drive_halving\|drive_merge\b\|drive_merge_failed\|merge_driver" --include=*.py .` finds callers only in engine/tests/test_c8_merge_driver.py; tools/merge_failed_tick.py:11 states "No halving: this tool does not import merge_driver" and engine/tests/test_g11_merge_failed_tick.py:124-135 pins it. The module docstring itself says "there is no live caller yet" (merge_driver.py:1).
- Mergify does the batching and the halving on GitHub: .mergify.yml has `queue_rules: - name: main, batch_size: 5, batch_max_wait_time: 10 min, merge_conditions: check-success = engine, merge_method: squash` and a `pull_request_rules` entry queuing PRs with `label = queue`. `merge_path.py` says "Mergify does this on GitHub; this module is the engine-side model the fixture test holds Mergify's events to" (merge_path.py:3-4); its other users are tests and rework_feed/release_cut_tick docstrings only.
- `tools/queue_tick.py` only ADDS the `queue` label (docstring :3-8: "never writes the KV, never writes a ledger event and never removes a label"); it holds no merge, no combined run and no ledger write, and calls `send` only for pr.get, commit.checks, issue.comments.list and issue.label.add. `engine/bifrost/queue_label.py` is the pure label rule (`should_label`, "never removes one").
- The merge outcome already reaches the KV by two other callers: the MERGE_FAILED path is tools/merge_failed_tick.py (stage 4 -> 4R with rework_job), the merge path is tools/drift_daily.py (`merge_event.drive_merge_events`, drift_daily.py:9); neither uses this module.
Decision (the safer one), with the reason: RETIRE, do not wire. Wiring `drive_halving` into queue_tick would make the tick compute a second, engine-side halving next to the real Mergify one, from `combined(group)` runs that Mergify does not expose (the shape `{status, conclusion, run_id}` of a combined run is NOT CHECKED against a real run, merge_driver.py:19), and would let a guessed split write MERGED or MERGE_FAILED envelopes that can disagree with what GitHub merged. queue_tick is the one live writer of a label and must stay read-then-label only; a halving writer inside it widens a live tick. Retiring changes no behaviour.
Out: deleting the module or its tests (the tests stay green: test_c8_merge_driver.py is not touched), `merge_path.py`, `.mergify.yml` (guarded, no edit), queue_tick.py, the collector. Removing the dead code is a later row after the owner agrees (Open question 1).
Rule used: code with no live caller is marked unused and pinned, not wired by guess; the label tick stays read-then-label.
Switch: nothing is switched; no code path changes.

## Numbered points

| AP1 | the first line of the module docstring of engine/bifrost/merge_driver.py is `UNUSED (row NEW-N9): no tool calls this module; Mergify does the batching and the halving, tools/queue_tick.py only labels, tools/merge_failed_tick.py takes MERGE_FAILED.` and the rest of the docstring is byte-identical to main (the LIMIT line about the halving having no done set stays) | 1 line added | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_docstring_starts_with_the_unused_line_and_keeps_the_rest |
| AP2 | pin: no `.py` file under tools/ and engine/bifrost/ imports `merge_driver` or names `drive_halving`, `drive_merge` or `drive_merge_failed` (AST walk of imports, names and attributes), so a later import fails this test and needs this row's text to be changed | 0 importers | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_no_tool_or_engine_module_imports_the_merge_driver |
| AP3 | pin: tools/queue_tick.py and tools/queue_tick_run.py do not import `merge_driver` or `merge_path`, and queue_tick's `send` calls are only `pr.get`, `commit.checks`, `issue.comments.list`, `issue.label.add` (the op names found as string constants) | 4 ops | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_queue_tick_stays_read_then_label_only |
| AP4 | pin: `.mergify.yml` still has a `queue_rules` entry with `batch_size` and the `label = queue` rule (read as text, no yaml library), the stated reason that the halving is Mergify's | "both present" | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_mergify_config_still_does_the_batching |
| AP5 | the existing tests of engine/tests/test_c8_merge_driver.py and engine/tests/test_w6_0_batching.py pass unchanged (the row edits no code, only a docstring line), loaded in the new test file with `unittest.defaultTestLoader.loadTestsFromName` and run, 0 failures and 0 errors | 0 failures | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_the_old_driver_and_batching_tests_still_pass |
| AP6 | the default stays safe: `drive_halving`, `drive_merge` and `drive_merge_failed` keep `live` default False and raise `DriverError` for live without a writer (signature and refusal unchanged) | "unchanged" | no layout | no layout | tests | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_live_defaults_and_refusals_are_unchanged |

## Words

One new printed word, in the module docstring only: `UNUSED (row NEW-N9): no tool calls this module; Mergify does the batching and the halving, tools/queue_tick.py only labels, tools/merge_failed_tick.py takes MERGE_FAILED.` Nothing is printed at run time.

## Source of truth

engine/bifrost/merge_driver.py (docstring, drive_halving), engine/bifrost/merge_path.py (run_queue, the docstring "Mergify does this on GitHub"), .mergify.yml, tools/queue_tick.py (docstring, candidates, decide), engine/bifrost/queue_label.py, tools/merge_failed_tick.py (line 11), engine/tests/test_g11_merge_failed_tick.py (:124-135), engine/tests/test_c8_merge_driver.py, engine/tests/test_w6_0_batching.py, docs/plan-v2.0.md (W6-0).
First cited fact: merge_driver.py:163 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). `.mergify.yml` is read only by a test, never edited (the plan notes the clark copy is owner-guarded). Nothing under .github/.

## Open questions

1. Wire or retire: both are valid. Wire = queue_tick (or a new tick) calls `drive_halving` and writes MERGED and MERGE_FAILED envelopes; it needs the real shape of Mergify's combined run (NOT CHECKED) and a ledger write path for the Mergify and Engine roles that decide.py does not name (merge_driver.py docstring "NOT CHECKED, no rule found"). Retire (this row's default) keeps queue_tick read-then-label and changes nothing live. Needs the owner to confirm; deleting the module is a later row. Owner: the coordinator. Ruling: pending.
2. Whether `drive_merge` (queues a ticket by writing MERGE_QUEUED and then the label) is wanted: it is also without a caller and duplicates queue_tick. Marked unused in the same docstring; not wired either. Owner: the coordinator. Ruling: pending.
3. The Mergify app, plan tier and the check name `engine` in the running repo: NOT CHECKED (no GitHub access from the QA box). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the unused line and nothing else in the docstring | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_docstring_starts_with_the_unused_line_and_keeps_the_rest
DoD-2 | AP2: no importer or caller | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_no_tool_or_engine_module_imports_the_merge_driver
DoD-3 | AP3: queue_tick stays read-then-label | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_queue_tick_stays_read_then_label_only
DoD-4 | AP4: Mergify config still batches | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_mergify_config_still_does_the_batching
DoD-5 | AP5: the old tests pass | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_the_old_driver_and_batching_tests_still_pass
DoD-6 | AP6: live defaults and refusals unchanged | engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_live_defaults_and_refusals_are_unchanged

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (one docstring line and one test file)
Risk: data
Test cases:
1. the docstring starts with the unused line and keeps the rest | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_docstring_starts_with_the_unused_line_and_keeps_the_rest
2. no tool or engine module imports the merge driver | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_no_tool_or_engine_module_imports_the_merge_driver
3. queue_tick stays read-then-label only | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_queue_tick_stays_read_then_label_only
4. the Mergify config still does the batching | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Pin::test_mergify_config_still_does_the_batching
5. the old driver and batching tests still pass | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_the_old_driver_and_batching_tests_still_pass
6. live defaults and refusals are unchanged | test: engine/tests/test_g11_v1_n9_merge_driver_retired.py::Marked::test_live_defaults_and_refusals_are_unchanged
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
