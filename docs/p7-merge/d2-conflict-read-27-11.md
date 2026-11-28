# P7 D2: what "the conflict read" must prove (27-11-2026)

> Superseded on this point by PR #185 (27-11 22:23 Dubai): D2 in `docs/p7-merge/done.json` is now passes true, flipped by the checker on the item's own rule (the CHECKS_FAILED fix, #76) with 3 LIMITS named in its checked text: the live conflict read is one PR (not a queue run), the QUEUE_AGAIN executor is called by nothing, the pass-back is recorded only by the real runs. The line below, `D2 stays passes:false`, was true when written (17:58, before #76 and the tick) and is kept as history.

Base: origin/p7-d2-adapter (adapter gh_dume.py is NOT on main; #92 tick step 4c IS on main, 2e01772).

## What done.json D2 asks
"what": a red combined run moves the ticket to Rework (MERGE_FAILED), a pass moves it back to the queue.
"reason" item (2): "a conflict gives no dequeue event: it reaches the engine only as MERGE_CONFLICT from the PR's mergeable state (collector), live read NOT CHECKED".
conflict_run (clark#2516, read 15:57 Dubai): DIRTY/CONFLICTING, label queue, no queued label, no draft, no dequeue comment.

## The chain, one fact per link
1. Read: pr.get detail has mergeable bool|None and mergeable_state; gh_dume.DumeGh.pr (gh_dume.py:43) drops mergeable_state and keeps mergeable.
2. collector.dume_pr_item (collector.py:291): mergeable False and state dirty-or-absent -> "dirty"; None, contradiction or a malformed detail -> "unknown" (no fact).
3. Collector._pr (collector.py:116): open + dirty + not merged + label queue -> one MERGE_CONFLICT per PR+head (source id pr:N:conflict:HEAD).
4. merge_path.engine_events (merge_path.py:83): MERGE_CONFLICT -> MERGE_FAILED reason conflict -> Rework (test_p7_merge test_2: 4R).
5. No order: tick.queue_again_orders (tick.py:118) orders only MERGE_INTERRUPTED of a ticket in stage 4 and not 4R (the Rework row is stage 4, sub_state rework: fixed in this branch; before it a leftover interruption still gave QUEUE_AGAIN).

## Already on main and tested (names)
tests.test_p7_slice3 test_1..3 (dirty -> MERGE_CONFLICT -> MERGE_FAILED), test_p9b_live_reads S4Mergeable test_1 (unknown gives no fact, then dirty one), test_p9a_hourly_kinds (conflict only from Ready to Merge), test_p7_merge test_2.

## New here (tests.test_p7_d2_conflict, 9 tests)
Dum-E detail shape -> fact; mergeable None never a conflict; closed/merged PR none; malformed none; conflict + dequeue of one head both reach the engine; ticket in 4R gets no order and no executor call.

## NOT CHECKED
- Live: nothing here read GitHub. Whether the real pr.get detail of #2516 says mergeable false (shape taken from the adapter tests' fixture PRD, reported not run live).
- Nothing yet CALLS dume_pr_item: the hourly live read still uses REST (live_reads.mergeable_items, mergeable_state). Wiring the Dum-E read into a clock step is not done.
- A conflict and a dequeue in the batch: engine_events emits both MERGE_FAILED and MERGE_INTERRUPTED; the ledger order decides the stage; whether the engine accepts MERGE_INTERRUPTED after MERGE_FAILED is NOT CHECKED.
- Whether Mergify posts a refusal for a conflicting PR later: NOT CHECKED.
- D2 stays passes:false (done.json not edited).
