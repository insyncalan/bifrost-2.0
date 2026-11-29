---
name: read-a-pr-delta
description: Review a pull request by its own change only, run what it claims, and send one READ line on the exact head. Use when asked to read a PR you did not build.
---

# Read a PR delta

1. Fetch the PR by number into a local branch and note the head sha8: `git fetch origin pull/<n>/head:refs/heads/pr<n>`.
2. Read only the PR's own change: `git diff origin/main...pr<n>` (three dots, from the merge base). When a re-read follows a fix, diff the old head against the new head, not the whole PR again.
3. List the files. Check the guarded list with `git show origin/main:.github/CODEOWNERS`. A guarded file needs a second read and the owner review.
4. Check every claim in the PR body against the code: grep for the old names, count callers, open the test and ask what makes it red.
5. Run the PR's own tests and the tests next to what it touches, on that head, and the whole suite when the change is shared code. Test runs go through the load gate (`bash ~/wo/loadgate.sh -p 70 -- ...` in the clark repo). A command that errored or did not run is NOT CHECKED, never "ok".
6. Try to break it: one hostile input or one temporary mutation on a copy (restore the file after). A test that passes while the code is broken is a finding.
7. Send exactly one line on the exact head: `READ <PR> <sha8> APPROVE|CHANGES <one line>`. Under it, list what you ran and what you did not (NOT CHECKED). Never read your own PR as the second read.
