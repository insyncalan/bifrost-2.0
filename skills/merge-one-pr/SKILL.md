---
name: merge-one-pr
description: Merge one PR safely on its exact head sha. Use when a PR has a read-APPROVE and green engine check.
---
Run this only when the merge queue is not the way for this PR. When the repo's merge queue (label queue, the W6-0 config) is live, labelling the PR is the merge; a direct `gh pr merge` skips the queue and is allowed only when the tower lead says so for that PR.
1. Confirm the PR head sha with the REST API, not `gh pr view`: `gh api repos/<owner>/<repo>/pulls/<n> --jq .head.sha`.
2. Confirm the engine check-run is success on that exact sha (not a nearby one): `gh api repos/<owner>/<repo>/commits/<sha>/check-runs --jq '.check_runs[] | [.name,.conclusion]'`. If the checks API answers 403 for this token, report "not checked" and stop; do not guess from the PR page.
3. Confirm a read-APPROVE exists for that head sha: the READ line `READ <PR> <sha8> APPROVE` in the tower's reads log or the PR comments; the sha8 must be the first 8 characters of the head from step 1. No line for that sha = stop.
3. (continued) If the head moved since the READ line: the APPROVE stands only when every new commit is a merge of main (RULES 20, merge-only: `git diff origin/main...<head>` is unchanged by the merge); any other new commit needs a new READ on the new head.
3. (continued) Run the scan on the change: `python3 tools/ci_scan.py --repo <clone> --base origin/main --head <sha>` (exit 0 clean; 1 refused or 2 could not scan = stop; it is the small port, the CI scan is the full one).
4. If the PR is a draft: `gh pr ready <n>`.
5. Merge: `gh pr merge <n> --squash --match-head-commit <sha>`. Whether strict up-to-date is OFF is checked, not assumed: `gh api repos/<owner>/<repo>/branches/main/protection` (a 404 "not protected" means no rule); a BEHIND PR then needs no merge-main.
6. Report the merge sha and the main engine state. If a call errored, write "not checked", never "no change".
