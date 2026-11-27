# P7 D1/D2: the Mergify probe (design, 27-11 12:1x Dubai)

Goal: record what a real Mergify combined run does, for P7 done items D1 (green PR merged at the tested sha, MERGED with its merge sha) and D2 (red or conflicting queue run -> Rework, a pass -> back to the queue). Nothing here changes Mergify or clark config.

## D1: the green probe (already in flight)
- PR clark#2504 (label queue, head b7837ff3) is queued; Mergify opened the draft PR clark#2505 (head mergify/merge-queue/2980589793, 87bc5cff, "checking #2504 on main 38af894").
- At 12:1x: Tests run 45961955722 on 87bc5cff in progress (shards pending), Scan on that draft FAILED (committer address is not a no-reply one; a ci_scan.py question, not a probe finding), #2504 not merged.
- Record for D1 when it finishes, with these commands (read only): `gh pr view 2504 -R insyncalan/clark --json state,mergedAt,mergeCommit`; `gh pr view 2505 -R insyncalan/clark --json state,headRefOid`; `gh run list -R insyncalan/clark --branch mergify/merge-queue/2980589793 --json databaseId,conclusion,headSha`.
- D1 flips to true only if: 2504 MERGED, the tested sha (2505 head) is on the path of main (tree of the merge commit equals the tree of the tested sha; Mergify's merge method here creates a new commit, so compare trees, not shas), and the Tests passed run id is in the record. If Mergify drops 2504 (Scan red on the draft), D1 stays false and the finding is that the queue cannot pass Scan until the ci_scan question is answered.

## D2: red probe and conflict probe (two throw-away PRs on clark, never merged by hand)
0. Env check first (no queue involved): a PR whose test only prints os.environ.get("GITHUB_HEAD_REF") and passes. Read its run log: if the runner does not hand that variable to the tests, the red probe below cannot work and needs another signal (NOT CHECKED today).
1. Red probe: the queue only takes a PR whose own PR run already shows "Tests passed" (queue_conditions in .mergify.yml), so a test that is always red never reaches the queue. The probe is therefore a test that is green on the PR and red only on Mergify's draft: tests/test_zz_mergify_probe_red.py asserts `not os.environ.get("GITHUB_HEAD_REF", "").startswith("mergify/merge-queue/")`. Label queue. Expected: green PR run, queued, Mergify builds a draft whose head branch starts with mergify/merge-queue/, the Tests run is red, the PR leaves the queue, nothing merges. This is the MERGE_FAILED event the engine turns into Rework (fixture-proven by tests/test_p7_merge.py test_2). Record: the draft PR number, the red run id, the PR still open and not merged.
2. Conflict probe: two PRs that both edit the same line of a new file docs/probe/mergify_conflict.txt (a text file no test reads; it must be under docs/: run_tests --changed treats a file in dev/probe/ as able to reach any test and ran all 1742 test files in 3 shards, about an hour each, on 27-11); queue the first, and after it merges queue the second. Expected: the second cannot be built on main, Mergify reports a conflict and drops it. Cost: the first PR merges one probe line into main (a real commit, so this needs the Bifrost lead's go; a text file under docs/probe/ is the smallest harm; the go is the Bifrost lead's).
3. Pass back to the queue: change the probe so the draft run is green too (delete the test file, or drop the startswith assert) and label queue again: it should be queued and merge. This merges one commit into main (the removal leaves main as it was, the history keeps both), same go.
4. Each step records: PR numbers, run ids, what Mergify did, the time, and the payload of the Mergify bot's comment on the PR. The Mergify activity-log page needs a Mergify login that no agent has, so it is not used.

## What is known and what is not (12:1x)
- Known (the live run of the docs-only clark#2504, run 45961955722): the draft runs the FULL Ubuntu matrix, shards 1 to 10, not just named tests.
- Not known: whether the Scan failure on the draft drops the PR. Scan is neither in merge_conditions nor in the needs of "Tests passed", so it should not; not checked until the run ends.
- Not known: whether Mergify's refusal of Scan on its committer address also hits every probe draft; if so the probes that go green cannot be told apart from a Scan problem, and the red probe (which fails on Tests) is the informative one.
- Not known: that the runner passes GITHUB_HEAD_REF to the tests (step 0).

## Result (read 27-11, 15:58 Dubai)
- Where the file lives: docs/handoff/mergify_probe_conflict.txt, not docs/probe/. The first run (#2515 at dc0e1586) failed on test_publish_public (every other file under docs/ must be decided there; docs/handoff is exempt). That red was a real one and is recorded in done.json D2 red_run_2.
- Red (real): #2515 draft #2517: dequeue code CHECKS_FAILED (the red of #2507 was CHECKS_INTERRUPTED). Mergify re-queued #2515 itself after the fix push; it merged 11:52:35Z as d7648cf0, Tests passed on the draft pass.
- Conflict: #2516 (label queue, head 00a3ec39) was not queued: DIRTY/CONFLICTING, no queued label, no draft, no refusal comment (read 15:57 by Jarvis). Not merged. A later refusal comment: NOT CHECKED.
- Cleanup: tests/test_zz_mergify_probe_red.py and the probe file are deleted by a clark PR after this record; #2516 is closed unmerged.
- Finding for the engine: dequeue code CHECKS_FAILED is not read by merge_path today (see D2 reason).
