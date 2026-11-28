# S5: the 13 ESCALATED events of the shadow sweep, REAL or SEED-AGE (28-11-2026, written 07:04 Dubai)

Order: WORK-PACKAGE-27-11-1700.md line 37 (S5). Read-only; one output file (this one). Scratch: scratchpad/s5/.

## Definitions (from the code, origin/main 77ceb79 of the bifrost-p5p6 clone)
- `blocking_checks_have_result` (engine/bifrost/sweep.py `_blocking_checks`): pass when every blocking check in state["checks"] has result pass/fail. With no `checks` key it was FALSE (fail) in the code that made the run; since commit d45adc1 a seeded ticket (state has "seed", no "checks") returns None = not checked.
- `left_stage` (`_never`, sweep.py VERIFY): always False. The row is still in the stage at the rung, so it has not left: fails at hour 4 of stage 4 (design: "not merged at +4 -> ESCALATED the Head and the P6 tester").
- Time base: hours = (now - clock) // 3600; clock = newest event of the stage's clock kinds (engine/rules/sweep.json: stage 3 BUILD_EXIT_CHECKED, stage 4 QA_PASSED), else the row's `since`. In the seeded db no such event exists, so clock = since = the old ledger row's own ts (seed.py lines 14-18).
- Escalation line (sweep.py `_one_ticket`): `stage S, hour H: <verify> failed`. Who it goes to is the `escalate` list of the rung in `engine/rules/sweep.json`, not a fixed pair: stage 3 hour 4 (`blocking_checks_have_result`) and stage 4 hour 4 (`left_stage`) go to `["Jarvis", "Wanda"]` (sweep.json:34, :37); stage 0 hour 4 (`left_stage`) goes to `["Wanda"]` only (sweep.json:25); the hour 1 and hour 2 rungs of stage 3 escalate to nobody (`[]`, sweep.json:32-33). Head = the Jarvis literal (LEDGER_ROLES, engine/bifrost/roles.py:20), the only `live` entry (sweep.json:19-21; sweep.py:5 "live, Jarvis only"). Wanda = the Specialist (the `wanda` role, engine/bifrost/roles.py:2; also a LEDGER_ROLES literal). "The P6 tester" appears only in the design text quoted above: it is not a role in `sweep.json` or `sweep.py`. `missed:true` = the rung was made up late.
- SEED-AGE = the failure exists only because of what the seed gave (no checks carried, or a clock not the real entry). REAL = the old ledger shows the ticket really stayed past what the rule asks.

## Run identified
The 119-line file is a sweep of ag/handover/ledger-seed-before-d2-live-27-11.db (535 tickets, seed with old row time, md5 6fd28013), at a now between 27-11 16:33:34 and 17:25:06 Dubai (from tick hour 103 of 1046 and the not-missed hour 4 of 1584). The earlier shadow-sweep note of 27-11 describes a different, older scratch ledger (520 rows, 1 line), not this run. The scratch db and the sweep output file are not committed; the per-ticket rows below are the author's facts from reading them, not something a reader can re-run from this repo.

## Table
Clock = since (Dubai). Old-ledger state read from `ledger.py list --json` 28-11 (ts of the row).

| ticket | stage | rule | class | evidence |
|---|---|---|---|---|
| 1046 | 3 | blocking_checks_have_result, hr 4 | SEED-AGE | sweep.out:7 (missed:true, gathered null); db ticket_state 1046 state has "seed", no "checks"; since 23-11 09:25. Old row now stage 7 (ts 17:39), so it passed its checks later. |
| 1328 | 3 | blocking_checks_have_result, hr 4 | SEED-AGE | out:27; no "checks" key; since 26-11 15:45; old row still stage 3 (follow-up PR open). |
| 1518 | 3 | same | SEED-AGE | out:36; no "checks" key; since 23-11 19:20; old row stage 3. |
| 1534 | 3 | same | SEED-AGE | out:44; no "checks" key; since 26-11 15:38; old row stage 3. |
| 1543 | 3 | same | SEED-AGE | out:52; no "checks" key; since 24-11 14:27; old row stage 3, ts moved 27-11 23:36. |
| 1565 | 3 | same | SEED-AGE | out:60; no "checks" key; since 26-11 04:15; old row stage 3. |
| 1581 | 3 | same | SEED-AGE | out:68; no "checks" key; since 24-11 01:45; old row stage 3. |
| 1594 | 3 | same | SEED-AGE | out:81; no "checks" key; since 24-11 18:30; old row stage 3. |
| 1620 | 3 | same | SEED-AGE | out:89; no "checks" key; since 26-11 15:15; old row now stage 7 (ts 17:39). |
| 1627 | 3 | same | SEED-AGE | out:97; no "checks" key; since 26-11 15:15; old row now stage 7 (ts 17:42). |
| 1584 | 4 | left_stage, hr 4 | REAL | out:74; since 27-11 12:33 = old row ts (stage 6, "Stage 7 partial -> 6"); sweep now 16:33-17:25, so 4 h+ in stage; old row still stage 6 on 28-11. |
| 1666 | 4 | left_stage, hr 4 | REAL | out:108; since 12:33; old row stayed stage 6 until ts 27-11 17:43:49, after the sweep's now (latest 17:25:06). |
| 1678 | 4 | left_stage, hr 4 | REAL | out:118; since 12:34; old row stayed stage 6 until ts 17:42:40, after the sweep's now. |

For the 10 stage-3 rows, age is NOT the cause: even the youngest (1620/1627, since 26-11 15:15) was about 25 h in stage 3 at the sweep. The cause is that the seed carries no checks. Whether the real PRs had check results at that time is CANNOT TELL (no ledger or db in reach holds per-ticket check results; the old ledger rows have only row, stage, release, owner, hold, pr, title, src, ts). So no stage-3 ticket is classed REAL; none is classed as "real checks present" either.

## Summary count
- SEED-AGE: 10 (1046, 1328, 1518, 1534, 1543, 1565, 1581, 1594, 1620, 1627)
- REAL: 3 (1584, 1666, 1678)
- CANNOT TELL: 0 as a class; the real-world check state of the 10 stage-3 tickets is open (see NOT CHECKED)

Control run: the current origin/main sweep (with d45adc1) on a copy of the same db at now 1795783000 (27-11 16:36:40) gives for the 10 stage-3 tickets "not checked" at hours 1, 2, 4 and no ESCALATED; it still gives ESCALATED for 1584, 1666, 1678. This confirms the split from the code.

## Method (5 lines)
1. Read both inputs and sweep.py, rules/sweep.json, seed.py at origin/main; mapped the rule words to the verify functions.
2. Found the run's db by matching ticket 1518's since (1795447257) across db copies: ag/handover/ledger-seed-before-d2-live-27-11.db (read-only, copied to scratch, md5 equal).
3. Read ticket_state/event_log rows of the 13 tickets (only the SEEDED event exists, no checks key) and the live old ledger via list --json.
4. Re-ran the current code on the scratch copy at a now inside the run's window as a control.
5. A stage-3 fail with no checks key = SEED-AGE; a stage-4 left_stage fail = REAL when the old row stayed in the stage 4 h+ past its own ts, which is an upper bound of the real entry.

## NOT CHECKED
- Real check results (CI) of the 10 stage-3 PRs at the time of the sweep: no data source read; no GitHub read made.
- The exact now of the sweep run: only bounded (16:33:34 to 17:25:06 on 27-11) from the output; the command line is not in the files.
- Whether the old row ts is the real stage entry: it is an upper bound (the row was in that stage at that ts); a real QA_PASSED event does not exist in the seeded db.
- Whether the PRs of 1584, 1666, 1678 were already merged on GitHub at sweep time (only the old ledger stage was read).
- The ledger.py list --json read is of 28-11 ~07:0x, after the sweep; later row changes are shown as such.

## Current ledger (added 07:0x Dubai, from the head's read of the live ledger at 07:04)
Tickets 1584, 1666 and 1678 are REAL on the 27-11 seed copy only (stage 4, left_stage). The current ledger has them at stage 6 (Merge ready, issue open), 7 (Merged, issue closed) and 7 (Merged, issue closed). Not a live problem. Source: the head's message of 07:04, not read by me on the ledger.
