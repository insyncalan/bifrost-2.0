# Bifrost 2.0 remaining-work backlog (27-11, main 7aa51d8)

Source: docs/implementation-plan.md, every docs/*/done.json, docs/p11-cutover/steps.md, docs/p9b-*.md, open PRs. Read-only on GitHub; nothing run. Done.json items with passes false are NOT proof of missing code: many have a test already and wait for a checker tick (CHK). Items that need a command with no test (none:) are real work.
Tags: S under 1h, M 1-3h, L longer. CHK = builder never ticks; a non-builder runs the command alone and ticks (docs-only PR, passes true + checked). ALAN = needs Alan. PAR = independent, run in parallel.

## Counts: items false per done.json (125 total)
p0-repo 5/9 | p1-ledger 0 | p1-wire 0 | p10-entry-owner 0 | p10-views 4/11 | p11-cutover(steps-done) 2/7 | p11-live-steps 34/34 | p12-preci 2/9 | p2-state 8/15 | p3-clock 0 | p3-sweep-seeded-checks 4/4 | p3-sweep-seeded-followup 4/4 | p3-sweep 0 | p4-lint 1/8 | p5-build 0 | p5-wire 0 | p6-checks 0 | p6-qa 0 | p6-wire 0 | p7-merge 9/17 | p8-gh-null 8/8 | p8-ledger-export-shape 0 | p8-ledger-export 0 | p8-release 1/10 | p9a-collector 5/5 | p9a-hourly-kinds 0 | p9a-merge-facts-wire 0 | p9a-merged-facts 0 | p9a-replay-ledger 1/1 | p9b-drift 2/4 | p9b-seed-in-work 0 | plan-boxes-no-test 3/3 | plan-boxes-p1-p3-p5-p6 26/26 | plan-boxes-p11 5/5 | plan-boxes-p9a 1/1
Per lead by builder: Cap 25, Stark 78, Parker 15, Wanda 6, Jarvis 1 (+ ops steps below that have no done.json item).
Checker rule per plan: Cap items checked by Parker; Stark P1/P3/P6/P11 by Wanda, P5 by Cap; Parker items by Stark; Wanda items by Cap; P9b reader Jarvis.

## Open PRs (8)
- #188 Stark: ticks P11 S7 (checker, docs + builder test accepts tick). CI engine running. Blocks: CI green, then merge. Unblocks p11-cutover S7.
- #187 Stark: ticks P11-02, P11-A4c (checker). CI green, mergeable. Blocks: only merge.
- #151 Parker: P10 D5 side-by-side compares rows both files hold. Stacked on #103. CI running. Blocks: #103 must merge first.
- #140 Cap: P7-06b MERGE_FAILED carries pr_files/head_sha, REWORK_FIX_RECORDED. Stacked on #136. CI green. Blocks: #136 merges first.
- #136 Cap: P7-06 tick submits recorded rework fix. CI running. Blocks: CI, then reader (Parker).
- #103 Parker: P10 D2/D4/D5/D8 four runnable commands. CONFLICTING, no checks. Blocks: rebase on main, CI; #151 waits on it.
- #8 Draft (P11 cutover import + D4 old importer deleted, 3105 lines). CI green, clean. Blocks: ALAN unhold (PR 8 draft until cutover decided). Needed by cutover steps A2/B4.
- #3 Jarvis: done-test runners P0/P1/P4/P9a/P12. MERGEABLE, no checks, no review. Blocks: a reader and CI.

## CAP (25 items; P0, P2, P7, P9b, P9a replay) 
Chain: P7-05 needs P2; P9b-04 needs shadow days. Most are tests that exist: run the command, hand to Parker to tick.
1. #136 then #140: P7-06 / P7-06b, get CI green, Parker reads, merge. M. PAR with 2-9.
2. P2-02, P2-03, P2-04 (decide.mjs call, batch, no node left): fix or hand to CHK. S each. PAR. CHK (Parker)
3. P2-06, P2-07, P2-08, P2-09, P2-10 (refusal log, OUTSIDE_PIPELINE, HEAD_CHANGED voids, work-state, pickup gate): S each, PAR. CHK (Parker)
4. P7-05 (MERGE_FAILED to Rework), P7-12 (conflict to Rework): S each. PAR. CHK (Parker)
5. P7-02, P7-04 (queue label order, tested sha): S each. PAR. CHK (Parker)
6. P7-07, P7-08, P7-09 (feature-change cmd, 24h rework alert, over-5 alert): S each. PAR. CHK (Parker)
7. P7-01, P7-03 (Mergify queue rule, combined run; commands run in ~/dev.env/clark checkout): M each. ALAN if the Mergify config (guarded, P7-10) must change. CHK (Parker)
8. P0-01, P0-02, P0-05, P0-06 (repo files, gitignore, smoke.sh load read, archive asserts): S each. PAR. CHK (Parker)
9. P0-03 (Bifrost CI workflow grep): S. Workflow files are guarded: ALAN if edit needed. CHK (Parker)
10. P9a-05 (replay twice identical ledger) and P9a-05b (second pass adds no rejected row): M. PAR. CHK (Wanda or Parker)
11. P9b-04: 7 clean days on real drift log, run `clean_days_check.py`. L (calendar). Blocked: tower hourly job not installed (Jarvis item J1, ALAN token), shadow_compare not wired in hourly.main (M, Cap can build, PAR), shadow inbox replay into stages (L, Cap). CHK (Jarvis)
12. Checker queue (Cap ticks others): P5 items (P5-02..09, P5-10, P5-11) from Stark; P4-05 and P9a-02/03/04/06/07 from Wanda. S each, PAR across 15+ agents.
13. Plan item P2-18 (drop worker.mjs, core.mjs, 8 gate rulesets, one PR): L, no done.json item. PAR.

## STARK (78 items; P1, P3, P5, P6, P11)
Biggest queue, nearly all existing tests to run and hand to Wanda/Cap to tick. All PAR.
1. #187 merge, #188 CI then merge: S.
2. P11 live-steps S1-S34 (cutover_day b3-copy, b5-check, rollback-put-back; `unittest tests.test_p11_cutover_day[_fixes] -k ...`): 34 items, S each, run as 2 batches of 17 in parallel. CHK (Wanda ticks).
3. P1-02..P1-09, P1-11 (migration 0008, event fields, compare-and-append, outbox/inbox, backup+checksum, self-check, 15 min alert, old log code deleted, whole suite): 9 items, S-M each. CHK (Wanda).
4. P3-02..P3-05 (sweep.json, envelopes, held line, retro feed): 4 items S. CHK (Wanda). Plus p3-sweep-seeded-checks S1-S4 and followup F1-F4: 8 items S. CHK (Wanda).
5. P5-02..P5-09 (entry checks, branch order, pre-CI verify, 2h measures, +2/+4 stops, 8h stop, 3 round limit, exit check): 8 items S-M. P5-10, P5-11 (no CI at exit; fixture stream): 2 items. CHK (Cap).
6. P6-02, P6-03, P6-04, P6-07, P6-08 (risk, parallel starts, read rule, CI result lines, Mac never blocks): 5 items S. P6-05 (delta read): S. CHK (Wanda).
7. P11 plan-boxes P11-02, P11-07, P11-A4a, A4b, A4c (rebuild, selfcheck, verify-backup): 5 items; P11-02 and A4c ticked by #187 once merged. S. CHK (Wanda).
8. P11 steps-done S6 (7 clean days on the real drift and run lines): blocked on P9b-04 and the real shadow box files. Wait. S once data exists. CHK (Wanda).
9. P11 steps-done S7: ticked by #188 once merged.
10. Checker queue (Stark ticks Parker): P10 D5-D8, P12 D6b/D7b, P8 G1-G8, P8 D8: S each when Parker is done.
11. P1-10 Decide Dum-E keeps NATS or reads SQLite outbox (Wanda decides, one line to Alan): S, not in done.json.

## PARKER (15 items; P12, P10, P8)
1. #103 rebase (CONFLICTING) and CI, then #151: M. Unblocks P10 D5.
2. P8-gh-null G1-G8 (`unittest tests.test_p8_gh_null -k test_gN`): 8 items S, PAR. CHK (Stark)
3. P12 D6b: nightly commits refreshed shard_times.txt (none: no job does it; workflow file is guarded, ALAN go for the edit). M. CHK (Stark)
4. P12 D7b: file Tech Debt - Priority ticket on the board for a quarantined test (tool writes data only; needs a board writer, Jarvis or Dum-E). M. ALAN only if a token is needed.
5. P10 D5 (real release.json compare), D6 (owner/pr/release from real ledger: collector carries title/body/labels only, so build the fields into TICKET_CREATED, M-L), D7 (board_status from mirror record: no mirror executor, L), D8 (something runs views_build.py on the tower: tower job, Jarvis installs). D5/D8 need the tower, not a build box.
6. P8 D8: real cut through Dum-E on the live tower (release.publish not in dume_queue.OPS, no real request sent). L. Needs release rehearsal with non-v tag (never publishes); ALAN not required by the 27-11 ruling, live publish is Jarvis. CHK (Stark; builder never ticks)
7. Checker queue (Parker ticks Cap): P0, P2, P7 items (22 in all). S each, PAR.

## WANDA (6 items; P4, P9a collector)
1. P9a-02, P9a-03, P9a-04, P9a-06, P9a-07 (collector events, catch-up, keys, revert link, force-push): 5 items S, PAR. CHK (Cap)
2. P4-05 hash lock: S. CHK (Cap)
3. Checker queue (Wanda ticks Stark): P1, P3, P6, P11 (about 70 items, S each; run in parallel batches).
4. P8-11 one release procedure written, three retired: M, not in done.json.
5. P9b live: coordinate seed (install 2b) and gap decisions 5, 9, 11 from the P9b plan (issue-to-row owner, RELEASE_PUBLISHED event, consumers of snapshots): M each, PAR.

## JARVIS (1 item plus ops)
1. P9b-05 Keeper cron removed after 7 clean days, one line to Alan: S, last; no test (none:). Needs P9b-04 first.
2. J1 ALAN FIRST: read-only fine-grained token (clark, clark-plan, Projects read) for the shadow box (p9b-hourly-install step 1). Nothing in P9b live or P11 S6 runs before it. Then S: install 2-4 (clone, dry run, hourly cron), 2b seed from old ledger. PAR with nothing; critical path to the 7 days.
3. Cutover day B2, B3, B6 (stop writers/Keeper cron, copy ledger + backup with checksum, update tower dashboards and pipeline view): LIVE, after P9b. Each S-M. B7 ALAN signs (P11-08).
4. PR 8 unhold and import (P11-06): ALAN unhold; then builder runs `cutover --apply` on the word of Wanda.
5. #3 review and merge: S. PAR.
6. P10 D8 tower job that runs views_build.py: M. PAR with Parker D5.
7. Reader/checker of P9b: tick P9b-04 after clean_days_check.

## ALAN items
- Read-only token for the shadow box (J1).
- PR 8 unhold; sign cutover record (P11-08); guarded workflow/Mergify files (P0-03 edits, P12-18 and D6b, P7-10).

## Critical path
J1 token -> install hourly job -> wire shadow_compare + inbox replay -> 7 clean days (P9b-04) -> P11 S6 -> Keeper cron off, PR 8 unhold, cutover day, Alan signs. Everything else (about 110 items) is run-and-tick work that can finish tonight in parallel.
