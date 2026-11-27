**Tech Debt, non-UI (CI and Python typing). Clear the mypy errors, then make mypy fail the CI audit job on a new error. The ledger owner is empty; the ledger release field is set by the Head, not by this draft. No layout in this row.**

Code read on origin/main d7648cf07 (`git show|grep`, nothing run; mypy was not run, so the count is not re-measured).

## Five items

Size: M
Split: one piece. The order of the work (clear the errors first, then turn the gate on) is a recommendation in Open questions 3, not a part inside this ticket. NOT CHECKED: the real diff size (18 files with errors per the ticket, not measured).
Risk: none
Test cases:
1. mypy on src/clark reports 0 errors | test: tests/test_mypy_clean_1388.py::test_mypy_reports_no_error
2. the mypy command exits with code 0 on src/clark | test: tests/test_mypy_clean_1388.py::test_mypy_exits_zero
3. the mypy line in audit.yml has no always-true fallback | test: tests/test_audit_mypy_gate_1388.py::test_the_mypy_step_can_fail_the_run
4. the mypy step is not under continue-on-error | test: tests/test_audit_mypy_gate_1388.py::test_the_mypy_step_is_not_under_continue_on_error
5. one deliberate type error in a temporary file under src/clark makes the mypy command exit non-zero | test: tests/test_audit_mypy_gate_1388.py::test_one_new_type_error_exits_non_zero
6. mypy stays pinned to an exact version | test: tests/test_audit_workflow_1382.py::AuditWorkflowTests::test_the_four_audit_tools_are_pinned_to_exact_versions
7. the pip-audit, bandit and ruff steps stay report only | test: tests/test_audit_mypy_gate_1388.py::test_the_other_three_audits_stay_report_only
8. the step summary still lists mypy | test: tests/test_audit_mypy_gate_1388.py::test_the_summary_still_lists_mypy
9. every added `# type: ignore` carries a one-line reason | test: tests/test_mypy_clean_1388.py::test_every_type_ignore_has_a_reason
10. putting the always-true fallback back on the mypy line is caught | test: tests/test_audit_mypy_gate_1388.py::test_undoing_the_mypy_gate_is_caught
11. the 1382 report-only test no longer demands report-only for mypy and still demands it for the other three (existing test, must be edited) | test: tests/test_audit_workflow_1382.py::AuditWorkflowTests::test_the_audit_is_report_only_and_uploads_its_output
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).

## Scope in and out

In: (1) bring `mypy src/clark --ignore-missing-imports` to 0 errors; the ticket counts 45 errors in 18 of 130 files on 19-11-2026, first `doctor.py:37` (on main that line is `sqlite3 = None` under `except ImportError`, which fits a type error but was not run; the file count on main d7648cf07 is 157 `.py` files under `src/clark`, so the 130 is out of date); (2) then make the mypy step of the audit workflow fail the run on a new error.
Out: bandit, ruff and pip-audit steps (they stay report only); any behaviour change in a fixed file; a `# type: ignore` sweep as a way to reach 0 is not ordered by the ticket (see Open questions 2).
Facts on main d7648cf07: `.github/workflows/audit.yml:21` names the job "Audit (report only)"; `:24` job-level `continue-on-error: true` (so the failing mypy step must also leave that job-level setting, or run as its own job, for the run to fail: the gate cannot work by removing the fallback alone); `:33` pins mypy==2.4.1; `:40` runs `mypy src/clark --ignore-missing-imports > audit-out/mypy.txt 2>&1` followed by the always-true fallback (a double vertical bar, then true); `:3` says it runs by hand and every Sunday 03:00 Dubai with no push trigger; `:1-2` says it is not a required check and never blocks a pull request. No mypy config file was found (earlier read, NOT CHECKED again on d7648cf07).
Existing test: `tests/test_audit_workflow_1382.py` pins the report-only rule for all four tools (it requires `continue-on-error: true`, and `|| true` or `--exit-zero` on each run line, and has an undo test); this row must change it (cases 7, 10, 11), or it fails.
Mutation sweep: guarded file (`.github/workflows/audit.yml`): one hostile test per AP at most, one killer round: the mutation is putting the always-true fallback back on the mypy step; the test AP2 must fail on it.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The mypy run on `src/clark` reports no error. | `mypy src/clark --ignore-missing-imports` prints 0 errors in 0 of N files (N is the file count at the PR's base) | no layout | no layout | ticket body; `audit.yml:40`, `:33` | NEW (to write): tests/test_mypy_clean_1388.py::test_mypy_reports_no_error (runs the pinned mypy 2.4.1; whether mypy is installed where tests run: NOT CHECKED) |
| AP2 | The mypy step of the audit workflow no longer swallows a failure. | `audit.yml` mypy line has 0 occurrences of the always-true fallback (double vertical bar, then true) and the mypy step is not under `continue-on-error: true` | no layout | no layout | `audit.yml:24`, `:40` | NEW (to write): tests/test_audit_mypy_gate_1388.py::test_the_mypy_step_can_fail_the_run |
| AP3 | A new type error makes the gate fail (the gate is not decoration). | a temporary file with 1 deliberate type error under `src/clark` makes the mypy command exit with a code other than 0 | no layout | no layout | ticket body "make mypy fail on new errors"; `audit.yml:40` | NEW (to write): tests/test_audit_mypy_gate_1388.py::test_one_new_type_error_exits_non_zero |
| AP4 | The PR states the error count re-measured at its base, because the 45 is from 19-11 and the comment on the row says it was not re-measured. | the PR text names 1 count and the sha it was measured at | no layout | no layout | ledger comment 7084214017 | NOT CHECKABLE HERE (a line in the PR text; the non-author stamper reads it) |

## Words

None: this row adds no visible string. No quoted word is added.

## Source of truth

- The ticket body (19-11-2026 audit, asked for by the Human 19-11 20:2x per the ticket text; results in a comms folder not on this box, not read).
- Ledger comment 7084214017 (the review banner, 22-11): the gate needs the exact CI job and the error list re-measured on origin/main.
- `.github/workflows/audit.yml:1-46`, `.github/CODEOWNERS` and `tests/test_audit_workflow_1382.py` on origin/main d7648cf07.
- NOT CHECKED: the error list itself, which of the 18 files are guarded, whether 18 files and about 45 fixes fit in one PR (Rule 4: 5 test files or about 400 lines).

## Guarded / ask

Guarded: yes. `/.github/` is in CODEOWNERS on origin/main d7648cf07 (line 4), so `.github/workflows/audit.yml` needs the Human's review: 2 reads owed (the lint L6 needs both) plus the mutation line in Scope. Whether any of the 18 files with errors is also guarded (`src/clark/__main__.py`, `same_version_heal.py`, `update_helper.py`, `updates.py` are on the list): NOT CHECKED until mypy is run; if one is, the same 2 reads apply.

## Open questions

1. The audit job runs by hand and on Sunday only, with no push or pull request trigger, so a failing mypy step there gates no pull request. Should mypy also run on every pull request (for example in the tests workflow, or the audit workflow gets a pull request trigger)? owner: Human; ruling: open. Recommended: yes, run the mypy step on pull requests, so a new error is caught before merge; the repo cannot say which the Human wants because it changes what blocks a PR. (If yes, test_there_is_no_push_trigger_only_manual_and_schedule in tests/test_audit_workflow_1382.py changes too.) Product Manager 27-11 16:27: YES, mypy runs on every pull request, but the gate is switched on only after the error count is 0 (first PR clears the errors, second PR turns the gate on) so main never goes red; test_there_is_no_push_trigger_only_manual_and_schedule changes with it; .github/ is guarded, so the guarded read applies. The Human part of this question stays open (Questions for the Human).
2. May the fix use `# type: ignore` or a per-file mypy exclusion to reach 0? owner: Product Manager; ruling: answered. Recommended: no blanket ignores; each ignore needs a one-line reason, and the count of ignores is named in the PR. ruling: Product Manager 27-11 16:25: NO blanket ignore and NO per-file mypy exclusion; a per-line `# type: ignore` only with a one-line reason, and the count is named in the PR.
3. If the diff is over 5 test files or about 400 lines, is it split by file group? owner: Head; ruling: open. Recommended: first PR clears the errors, second PR turns the gate on (AP2, AP3), so the gate never goes red on main.

## Definition of done

DoD-1 | AP1: mypy reports 0 errors on src/clark | tests/test_mypy_clean_1388.py::test_mypy_reports_no_error (NEW)
DoD-2 | AP2: the mypy step has no always-true fallback and is not under continue-on-error | tests/test_audit_mypy_gate_1388.py::test_the_mypy_step_can_fail_the_run (NEW)
DoD-3 | AP3: one new type error exits non-zero | tests/test_audit_mypy_gate_1388.py::test_one_new_type_error_exits_non_zero (NEW)
DoD-4 | AP4: the PR names the re-measured count and its sha | NOT CHECKABLE HERE (a line in the PR text, read by the non-author stamper)
DoD-5 | the 1382 report-only test is updated and green | tests/test_audit_workflow_1382.py (EXISTING, edited)

Each test fails when its change is reverted. Tests passed and Scan are green on the merged head. Mutation sweep: guarded file, 1 killer round (the always-true fallback put back).

Signed: AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim, one person name replaced by the role "the Human"):

> mypy src/clark --ignore-missing-imports: 45 errors in 18 of 130 files (first: doctor.py:37). Clear them, then make mypy fail on new errors in the CI audit job.
>
> Source: dependency and code audit 19-11-2026, results in dev.env/comms/audit-tech-19-11/ (PLAN-audit-and-packaging-19-11.md, out/). Asked for by the Human 19-11 20:2x.
