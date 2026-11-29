---
name: merge-one-pr-exact-head
description: Merge exactly one pull request on exactly the head that was read and tested. Use for the merge step only; the builder of a PR does not merge it unless RULES 8 allows.
---

# Merge one PR on the exact head

Merging is the COMMANDS word `merge <PR> <sha8>`: "Merge on that exact head if the gates pass" (COMMANDS Part 2); reply `DONE <id> PR<n> merged <sha8>` or `BLOCKED <id> <gate>`.

0. Which repo: dume serves the clark repo only (`dume --help`: default repo `code`, reads come from the ledger). For a clark PR use the dume steps below. For a bifrost-2.0 PR the head is read with `git fetch origin pull/<n>/head` and `git rev-parse` on the fetched ref, and the merge is the head's (Jarvis): `gh pr ready <n>`, then `gh pr merge <n> --squash --match-head-commit <FULL40SHA>` (Jarvis, 29-11 08:24). `dume pr merge` is for the head or Wanda only (dume allow list).
1. Read the live head: clark PR through dume, `dume pr diff <n>` prints the head sha and files; bifrost-2.0 PR as in step 0. It must equal the sha8 in the order and in the read. A moved head voids the read (RULES 6).
2. A read line exists for that exact head: `READ <PR> <sha8> APPROVE <one line>` (POLICY "read line"), from a reader who is not the builder (RULES 9). One APPROVE is enough on a guarded path; the guarded list is `git show origin/main:.github/CODEOWNERS` (RULES 5).
3. RULES 8 conditions for a merge: Tests passed = SUCCESS, merge state CLEAN, the APPROVE names the exact head, no CODEOWNERS path unless the read says merge. A head that is only a merge of main or only tests is accepted on the earlier read (RULES 20).
4. Merge on that head (clark): `dume pr merge <n> --sha <FULL40SHA>` (`dume --help`; the sha pins the head, as `--match-head-commit` does in RULES 8). Add `--method` only if the order names one.
5. After the merge say the result in one line to the head (`wo.py reply <WO-id> "..."`) and name any follow-up that is owed.

Refuse with `BLOCKED <id> <gate>` naming the first failed step.
