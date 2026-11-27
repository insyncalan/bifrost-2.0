**P7-03 (Bifrost 2.0 plan, P7): pin that scan.yml runs on every pull request event (the draft PR included), on a push to main only, and is not a Mergify condition. Test only, no config edit. Tech Debt, release: none.**

Requested by Cap 28-11 01:03 Dubai (WO relay to Jarvis). Row filed by Jarvis 28-11 01:05 Dubai so the PR has a clark row id. Code base: origin/main ee525fb5b. Test read in the scratch worktree of branch cap-p703-clark e9eae348 (file tests/test_scan_once_p7_03.py).

## Scope
In: one new file `tests/test_scan_once_p7_03.py` (branch cap-p703-clark e9eae348 on ee525fb5b; bundle `docs/p11-cutover/clark-p703-clark.bundle` and `.patch` on the bifrost-2.0 branch scan-added-bundle).
Out: any edit of `.github/` (guarded), any change of `.mergify.yml`, Mac non-blocking on the draft: NOT covered, out of scope (the PR body says so).
NOT pinned by any test in the file: that scan.yml has no `merge_group` trigger. Today scan.yml has 0 merge_group lines (grep), but no test asserts it. NOT CHECKED: whether the draft PRs on mergify/merge-queue/* fire the pull_request event.

## Numbered points
| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | scan.yml triggers on pull_request with no branches or types filter (no draft filter: every push to a PR, the draft PR on mergify/merge-queue/* included if it fires the event, starts one run; NOT literally one run per PR) | 0 filter lines under `pull_request:` (no branches, no types) | no layout | no layout | `.github/workflows/scan.yml:25` | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_scan_runs_on_the_draft_pull_request_event_with_no_branch_filter (NEW) |
| AP2 | scan.yml triggers on push to main only, so the queue branch gets no push scan | 1 branch under `push:`, `main` only (`branches: [main]`) | no layout | no layout | `.github/workflows/scan.yml:26`, `.github/workflows/scan.yml:27` | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_a_push_scans_main_only_so_the_queue_branch_is_scanned_once_not_twice (NEW) |
| AP3 | one job named Scan and one concurrency group per pull request number | 1 line `name: Scan` at job indent; group `scan-${{ github.event.pull_request.number \|\| github.sha }}` | no layout | no layout | `.github/workflows/scan.yml:40`, `.github/workflows/scan.yml:35`, `.github/workflows/scan.yml:36` | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_one_scan_job_named_scan_with_one_concurrency_group_per_pull_request (NEW) |
| AP4 | Scan is not a Mergify queue or merge condition | 0 uncommented lines of the form `check-success\|neutral\|skipped = Scan` in `.mergify.yml` (queue_conditions list: Tests passed, bifrost-closes-guard, bifrost-point-map, bifrost-test-exists) | no layout | no layout | `.mergify.yml:5` to `.mergify.yml:12` (queue_conditions), `.mergify.yml:13` to `.mergify.yml:17` (merge_conditions) | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_scan_is_advisory_in_the_queue_not_a_queue_or_merge_condition (NEW) |
| AP5 | tests.yml does not run the scan a second time | 0 uncommented lines matching `ci_scan` or `workflows/scan.yml` in tests.yml | no layout | no layout | `.github/workflows/tests.yml` (whole file; its triggers are at `.github/workflows/tests.yml:58` pull_request and `.github/workflows/tests.yml:62` merge_group) | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_tests_workflow_does_not_run_the_scan_a_second_time (NEW) |

## Words

No visible string is written or changed by this row.

## Source of truth

- `.github/workflows/scan.yml:25` (pull_request), `:26` (push), `:27` (branches: [main]), `:32` to `:36` (concurrency group and cancel-in-progress), `:40` (job name Scan); measured with grep -n in the scratch worktree of e9eae348.
- `.mergify.yml:5` to `:12` (queue_conditions), `:13` to `:17` (merge_conditions): no Scan entry.
- `.github/workflows/tests.yml:58` (pull_request), `:62` (merge_group); no scan call.
- Cap's report 28-11 01:03 Dubai: 62 tests OK, 7 of 7 mutants killed (not re-run here).

## Guarded / ask

Guarded: no for the new test file (a test under tests/ not listed in CODEOWNERS: NOT CHECKED against the live file). `.github/` and `.mergify.yml` are guarded and are NOT edited by this row.

## Rulings
Product Manager ruling 28-11 01:04:
Q1 Scan advisory: YES. The test pins Scan ABSENT from `.mergify.yml` (0 hits on main, AP4); it claims nothing about GitHub branch rules.
Q2 "once": YES, worded exactly: one scan.yml, triggers pull_request and push on main, NO merge_group. It is NOT literally one run per PR (one run per push to the PR). Whether mergify/merge-queue/* draft PRs fire pull_request: NOT CHECKED. The absence of merge_group in scan.yml is a fact today but NOT pinned by a test.

## Open questions
none

## Definition of done
DoD-1 | AP1: the test passes on ee525fb5b | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_scan_runs_on_the_draft_pull_request_event_with_no_branch_filter
DoD-2 | AP2: the test passes on ee525fb5b | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_a_push_scans_main_only_so_the_queue_branch_is_scanned_once_not_twice
DoD-3 | AP3: the test passes on ee525fb5b | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_one_scan_job_named_scan_with_one_concurrency_group_per_pull_request
DoD-4 | AP4: the test passes on ee525fb5b | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_scan_is_advisory_in_the_queue_not_a_queue_or_merge_condition
DoD-5 | AP5: the test passes on ee525fb5b | tests/test_scan_once_p7_03.py::ScanOnceAndAdvisory::test_tests_workflow_does_not_run_the_scan_a_second_time

## Review
(no stamp yet)
