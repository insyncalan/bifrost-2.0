# P7 D1/D2: the Mergify probe (design, 27-11 12:1x Dubai)

Goal: record what a real Mergify combined run does, for P7 done items D1 (green PR merged at the tested sha, MERGED with its merge sha) and D2 (red or conflicting queue run -> Rework, a pass -> back to the queue). Nothing here changes Mergify or clark config.

## D1: the green probe (already in flight)
- PR clark#2504 (label queue, head b7837ff3) is queued; Mergify opened the draft PR clark#2505 (head mergify/merge-queue/2980589793, 87bc5cff, "checking #2504 on main 38af894").
- At 12:1x: Tests run 45961955722 on 87bc5cff in progress (shards pending), Scan on that draft FAILED (committer address is not a no-reply one; a ci_scan.py question, not a probe finding), #2504 not merged.
- Record for D1 when it finishes, with these commands (read only): `gh pr view 2504 -R insyncalan/clark --json state,mergedAt,mergeCommit`; `gh pr view 2505 -R insyncalan/clark --json state,headRefOid`; `gh run list -R insyncalan/clark --branch mergify/merge-queue/2980589793 --json databaseId,conclusion,headSha`.
- D1 flips to true only if: 2504 MERGED, the tested sha (2505 head) is on the path of main (tree of the merge commit equals the tree of the tested sha; Mergify's merge method here creates a new commit, so compare trees, not shas), and the Tests passed run id is in the record. If Mergify drops 2504 (Scan red on the draft), D1 stays false and the finding is that the queue cannot pass Scan until the ci_scan question is answered.

## D2: red probe and conflict probe (two throw-away PRs on clark, never merged by hand)
1. Red probe: a PR that adds one test file, tests/test_zz_mergify_probe_red.py, with one assert that fails (assert False), label queue. Expected: Mergify builds a draft, the Tests run is red, the PR leaves the queue, nothing merges. This is the MERGE_FAILED event the engine turns into Rework (fixture-proven by tests/test_p7_merge.py test_2). Record: the draft PR number, the red run id, the PR still open and not merged.
2. Conflict probe: two PRs that both edit the same line of a new file dev/probe/mergify_conflict.txt (a text file no test reads); queue the first, and after it merges queue the second. Expected: the second cannot be built on main, Mergify reports a conflict and drops it. Cost: the first PR merges one probe line into main (a real commit, so this needs Wanda's go; a text file under dev/probe/ is the smallest harm).
3. Pass back to the queue: fix the red probe (delete the assert) and label queue again: it should be queued and merge. Also merges one commit (test file with a passing test or none), same go.
4. Each step records: PR numbers, run ids, what Mergify did, the time, and the Mergify activity-log URL.

## What I do not know
- Whether a draft run for a probe PR will be skipped for a "docs or tests only" change (the Plan job may pick named tests only; the combined run is the full Ubuntu suite).
- Whether Mergify's refusal of Scan on commit-signer@mergify.com also hits every probe: if so, no probe can pass Scan, and only the red probe (which fails earlier anyway) is informative.
