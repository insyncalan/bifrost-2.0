---
name: read-a-guarded-pr
description: Read a pull request that touches a guarded file by running its own tests and the manifest check on its exact head, then send one READ line. Use when a PR lists a path from CODEOWNERS and needs a read before the owner's review.
---

# Read a guarded PR

This adds to read-a-pr-delta; do those steps too. Guarded means a path listed in `git show origin/main:.github/CODEOWNERS` (workflows, the scan, the publishing and signing tools, the launcher and updater files and the tests that hold them).

1. Get the head without GraphQL: `gh api repos/<owner>/<repo>/pulls/<n> --jq '{head:.head.sha,draft:.draft,state:.state}'` and the files with `.../pulls/<n>/files`. Note the full head sha; the READ line uses its first 8.
2. Fetch it: `git fetch origin pull/<n>/head:pr<n>`, and read the diff from the REST diff (`-H 'Accept: application/vnd.github.diff'`) or `git diff origin/main...pr<n>`.
3. Make a worktree of the head (never your working branch) and run in it: every test file the PR adds or edits, the tests next to them, and `python3 dev/tools/core_select.py --check` (it takes about two minutes: run it in the background and read its real exit code, `echo exit=$?`, not the exit of a pipe).
4. For a workflow or gate change: run the gate script for real if a test does (the "Tests passed" job), and check the cases: failure, cancelled and skipped must each fail where the job is required.
5. Break it once on a copy (add `|| true`, reverse an order, drop a condition) and see a test go red; restore. A test that stays green is a finding.
6. Count the guard: how many reads this path needs (a guarded PR needs the second read and the owner review; you are never your own second read).
7. Send one line on the exact head: `READ <PR> <sha8> APPROVE|CHANGES <one line>`, then list what ran with counts and what did not (NOT CHECKED). A command that errored is NOT CHECKED. Tell the one thing the next reader must not skip.
