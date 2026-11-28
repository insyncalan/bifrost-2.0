# W9-4 Keeper off: runbook (docs only; status: draft, written 28-11). NOT CHECKED = not read by the author.
Plan: W9-4 "Keeper off", order W9-1 drift check, W9-2 shadow, W9-3 cutover, W9-4. Done line: "shadow clean for the days the owner sets; cutover --apply count equals the rows".
Design: "Dum-E replaces Keeper as soon as possible; Keeper is removed"; the Collector "takes over Keeper's polling"; the switch from Keeper runs in shadow first.

GO-LIVE ORDER (the human, 28-11 ~23:5x, relayed by the Head: "Keeper off at migration, no 7-day wait"). Gates 1 to 3 below (7 clean days, the clock start, the 4 drills) are NO LONGER gates: the shadow still runs each day and its result is written down, but a diff or a short streak does not hold the switch-off. Gates 4 to 10 stand. Steps, in this order, each written here with its command, exit code and Dubai time when done (blank = not done):
 A. Blockers on main: W9-4a (gate 7), W9-4b (gate 8), W9-4c (gate 9). Check: `git log origin/main --oneline` shows the three merges. DONE = ______
 B. Keeper's cron line saved to a file under `~/wo/state/` with its md5 beside it (gate 5), BEFORE anything is changed. Path and md5 = ______
 C. The live feed is running for both repos (feed_events, insyncalan/clark-plan and insyncalan/clark, each with its own state, lock and run-log files) and its last run exited 0: `tail` of each run-log. Seen = ______
 D. Cutover dry run against the real rows.json (no `--apply`), `--expect` = the number of rows: exit 0 and the count printed equals the rows (gate 4). Seen = ______
 E. Keeper's poll and write jobs STOPPED (its cron line removed; the Head). Time = ______. From here only the engine writes the board; Keeper's last write time is noted = ______
 F. Cutover `--apply`, once (a hand step, the Head): exit 0, created count = rows. Seen = ______ . A second `--apply` is refused by design.
 G. Tower `ledger_verify.py`: I18 and I21 retired, then run; it must finish without them (gate 10). Seen = ______
 H. First checks, in this order: the W9-1 drift check with `not_checked` empty; one `shadow_daily` run (informational now); a hand-made test ticket moved one stage and seen in the engine ledger. Seen = ______
 I. ROLLBACK (the Head): put the saved Keeper cron line back (step B), stop the engine's board writes, and note that cutover events stay in the ledger (they are not removed). Between E and F is the only window where neither side writes: keep it to minutes.
NOT CHECKED: that the engine's board writer (not the shadow's would-be writes) is wired and allowed to write after E; the author did not find it. Name its row and owner before E.

Gates before Keeper is switched off (each a measured fact, written with the command and the time):
1. (SUPERSEDED by the go-live order above: not a gate any more) SHADOW STREAK: shadow.status (#430) shows a streak >= N days, N = 7 (the human, 27-11 work package J2). The W9-1 drift check (#422) only runs daily with `not_checked` empty; it is an input, not the gate. A day with a non-empty not_checked, or an unexplained difference, RESTARTS the count. An explained difference needs its reason listed BEFORE the run, else it counts as unexplained.
2. (SUPERSEDED, see above) CLOCK START: the 7 days start at the first CLEAN shadow run after the live feed runs (NOT CHECKED: no feed commit was found when this was written) and after the tag event of #434. START = ______ (Dubai); blank is correct until that run happens, then it is written here with the command and the time.
3. (SUPERSEDED, see above) DRILLS: the 4 drills (release_cut, force_push, revert, hand_merge) are seen INSIDE the 7 days; a STAGED drill is marked STAGED and counts (ruled 18:15).
4. CUTOVER (W9-3, #423): `python3 -m bifrost.cutover rows.json --ts N [--expect N] [--db ledger.sqlite [--apply]]`. `--ts` is required; `--apply` needs `--db`; a run without `--apply` is the dry run; an `--expect` mismatch exits 2 and nothing is written; a second `--apply` is REFUSED (exit 2, "already has events"). N = the number of rows in rows.json = ALL Active Sprint rows INCLUDING the 7 old-merged ones: the cutover creates every row at Backlog (stage 0) and flags the 7 with `old_merged` (ruled 28-11 11:00: they stay at stage 0). Exit codes: 0 ok; 2 = nothing written (bad list, an `--expect` mismatch, a bad ledger); 1 = after a write some rows were refused or the created count is not `--expect`. The check is the dry run against the real file; the live `--apply` is a hand step, once.
5. ROLLBACK (the Head's ruling): BEFORE removal save the Keeper cron line to a file under the tower's `~/wo/state/` and write its md5 next to it; rollback = put that line back (the Head does it). Path and md5 = ______ (filled at removal).
6. COLLECTOR COVERAGE (the reviewer's own check, not this doc's gate 4): the list of Keeper poll jobs vs the Collector's events is the reviewer's, not the author's. The product lead's rulings of 28-11 19:35 for that list: issue body edits and the ISSUEBODY refresh are IN; closing an issue is a hand act (recorded); label events are OUT; the review decision and `mergeable_state` are OUT.

Blockers before the switch-off (gates 7 to 10; the Head, 28-11 19:34, from the reviewer's coverage list). KEEPER stays ON until all four are on main:
7. W9-4a: `daily_cut.py` (one of the six reused files) must not read `keeper-snap-cut.json` (it refuses to cut when that file is older than 15 minutes; daily_cut.py lines 38-43 at the time of writing): move its reads to the Collector / Dum-E data, tests first, and the release cut must still work with Keeper off.
8. W9-4b: the poller (Collector covers every Keeper poll job): owner Cap.
9. W9-4c: issue intake: owner Cap.
10. W9-4d is NOT a Bifrost PR: `ledger_verify.py` is tower code (`~/wo`, not a git repo). Its invariants I18 (reads `_keeper_prs`) and I21 (reads `_keeper_meta`, last_ok older than 600 s) are RETIRED on the tower by the Head at switch-off. Step: retire I18 and I21 in the tower's `ledger_verify.py`, run it, and write here that it ran without them (NOT CHECKED until then).

Who decides: the Head for the switch-off timing once all gates and blockers (1 to 10) are written green. Tokens/secrets Keeper holds, if any, are the human's: NOT CHECKED which secrets Keeper uses.
N = 7 (the human, 27-11 work package J2, the 7-clean-day clock; ruled again by the Head 28-11 18:15).
