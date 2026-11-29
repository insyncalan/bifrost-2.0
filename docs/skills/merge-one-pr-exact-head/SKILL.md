---
name: merge-one-pr-exact-head
description: Merge exactly one pull request on exactly the head that was read and tested. Use for the merge step only; the builder of a PR never merges it.
---

# Merge one PR on the exact head

Only the head merges (COMMANDS word `merge <PR> <sha8>`). The builder never merges their own PR.

1. Read the live head: `gh api repos/<owner>/<repo>/pulls/<n> --jq .head.sha`. It must equal the sha8 in the order and in the read. A newer head voids every earlier read.
2. A read line exists for that exact head: `READ <PR> <sha8> APPROVE <one line>`, from someone who did not build it. A file on the guarded list (`.github/CODEOWNERS` on main) needs the owner review as well.
3. The required checks are green on that head: `gh api repos/<owner>/<repo>/commits/<sha>/check-runs --jq '[.check_runs[]|.name+":"+(.conclusion//.status)]'`. A run still in progress is not green.
4. The PR is not a draft and has no conflict (`mergeable_state` is not `dirty`). A merge freeze set by the head for test ids or the manifest is respected.
5. Merge once, squash, on that sha. Use the REST call, not GraphQL, when GraphQL is limited.
6. After the merge: read the new main sha, say it in one line, and tell the builder whether a follow-up is owed (for example a regenerated manifest after new tests).

Refuse with `BLOCKED <id> <gate>` naming the first failed step. Never merge on a title, on "it was green before", or on a head that moved.
