---
name: read-pr-delta
description: Re-read a PR after new commits by reading only the delta between the read head and the new head. Use for re-reads.
---
1. Get the read head sha (from the last READ line) and the new head sha (`gh api repos/<owner>/<repo>/pulls/<n> --jq .head.sha`).
2. Fetch both: `git fetch origin pull/<n>/head` (an old head is not always fetchable by sha after a force-push; keep the old ref you fetched at the first read). Diff only the new commits: `git log <read-head>..<new-head>` and `git diff <read-head>..<new-head>`. If the new commit only merges main, the two-dot diff shows main's changes: use `git diff origin/main...<new-head>` and compare it with the same diff at the read head. A merge-only change keeps the earlier APPROVE (RULES 20); say so.
3. Check authors and committers of every new commit: `git log --format='%an <%ae> | %cn <%ce>' <read-head>..<new-head>` must show only the house identity (Rule 40). Check names with grep (files, functions, branch and commit names against house rules). Check CI on the new head: the engine check-run is success on that exact sha.
4. Run the tests on the new head, from `engine/` with the load gate: `PYTHONPATH=../src:../dev/tools:../vendor:.:.. bash ~/wo/loadgate.sh -p 70 -w 600 -- python3 run_tests.py` (`engine/xstate/node_modules` must exist: link or `npm ci`).
5. Confirm the new test fails without the fix: revert the fix lines only, run that test, restore. This is ONE check of the new test, not a mutation sweep (no mutants, no zombie tables).
6. Give the verdict in one line: `READ <PR> <sha8> APPROVE|CHANGES <facts: file:line, test counts>`. A failed command is "not checked".
