---
name: build-a-row-to-draft-pr
description: Build one ticket row from the plan issue to an open draft pull request with its own tests, scan and manifest. Use when ordered to build a row (a Tech Debt or delta ticket) in the clark repo.
---

# Build a row to a draft PR

1. Read the ticket and its delta (`gh api repos/<owner>/<plan-repo>/issues/<n> --jq .body`): the numbered points (AP1, AP2 ...) and the test cases with their file and test names are the contract. Re-measure any number in the ticket on the base before you trust it (a count from an old day is not a fact).
2. Cut a worktree off the current main, one branch per row: `git fetch origin main && git worktree add -b row-<id>-<what> <scratch>/w<id> origin/main`. Work only in that worktree.
3. Check the guarded list: `git show origin/main:.github/CODEOWNERS`. A guarded file means the PR goes alone, as a draft, with two reads owed; say so in the PR text.
4. Make the change and the tests the ticket names, with exactly the file and test names it gives. Kill one thing by hand: put the old behaviour back on a copy and see the new test go red, then restore it.
5. Run only the ticket-named tests and their neighbours: `python3 dev/run_tests.py <test_file> ...`. Full suites and full runs go through the load gate (`bash ~/wo/loadgate.sh -p 70 -- <cmd>`) or are left to the QA seat; a test that skipped is NOT CHECKED, never a pass.
6. If a test id was added or renamed, regenerate the manifest with `python3 dev/tools/core_select.py --write` and commit it (`--check` must exit 0; the file holds at most 10,000 ids).
7. Scan BEFORE the push, on the exact range: `python3 dev/tools/ci_scan.py --base origin/main --head HEAD` must print "CI scan: passed". No person names in commit or PR text.
8. Commit (no amend and no force push once a PR exists; add a new commit), push the branch, open the PR as a DRAFT. When GraphQL is limited use `gh api repos/<owner>/<repo>/pulls -f title=... -f head=... -f base=main -F draft=true -f body=...` (see work-while-graphql-is-limited).
9. The PR body: the ticket row, the guarded files, what was measured (number and sha), the tests run with counts, what was NOT CHECKED, and "full suite: QA seat".
10. Reply to the order with the PR number and the head sha: `cd ~/wo && ~/wo-venv/bin/python wo.py reply <WO-id> "<text>"`. Done when the PR is open as a draft, its head sha is sent, and the scan passed on that head.
