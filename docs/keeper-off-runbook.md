# W9-4 Keeper off: runbook (docs only; status: draft, written 28-11). NOT CHECKED = not read by the author.
Plan: W9-4 "Keeper off", order W9-1 drift check, W9-2 shadow, W9-3 cutover, W9-4. Done line: "shadow clean for the days the owner sets; cutover --apply count equals the rows".
Design: "Dum-E replaces Keeper as soon as possible; Keeper is removed"; the Collector "takes over Keeper's polling"; the switch from Keeper runs in shadow first.

Gates before Keeper is switched off (each a measured fact, written with the command and the time):
1. SHADOW STREAK: shadow.status (#430) shows a streak >= N days, N = 7 (the human, 27-11 work package J2). The W9-1 drift check (#422) only runs daily with `not_checked` empty; it is an input, not the gate. A day with a non-empty not_checked, or an unexplained difference, RESTARTS the count. An explained difference needs its reason listed BEFORE the run, else it counts as unexplained.
2. CLOCK START: the 7 days start at the first CLEAN shadow run after the live feed runs (NOT CHECKED: no feed commit was found when this was written) and after the tag event of #434. START = ______ (Dubai); blank is correct until that run happens, then it is written here with the command and the time.
3. DRILLS: the 4 drills (release_cut, force_push, revert, hand_merge) are seen INSIDE the 7 days; a STAGED drill is marked STAGED and counts (ruled 18:15).
4. CUTOVER (W9-3, #423): `python3 -m bifrost.cutover rows.json --ts N [--expect N] [--db ledger.sqlite [--apply]]`. `--ts` is required; `--apply` needs `--db`; a run without `--apply` is the dry run; an `--expect` mismatch exits 2 and nothing is written; a second `--apply` is REFUSED (exit 2, "already has events"). N = the number of rows in rows.json, which is the file WITHOUT the 7 old-merged rows (ruled 28-11 11:00: they stay at stage 0). The check is the dry run against the real file; the live `--apply` is a hand step, once.
5. ROLLBACK (the Head's ruling): BEFORE removal save the Keeper cron line to a file under the tower's `~/wo/state/` and write its md5 next to it; rollback = put that line back (the Head does it). Path and md5 = ______ (filled at removal).
6. COLLECTOR COVERAGE (the reviewer): the list of Keeper poll jobs vs the Collector's events is the reviewer's gate 4, not the author's.

Blockers before the switch-off (gates 7 to 10; the Head, 28-11 19:34, from the reviewer's gate 4 list). KEEPER stays ON until all four are on main:
7. W9-4a: `daily_cut.py` (one of the six reused files) must not read `keeper-snap-cut.json` (it refuses to cut when that file is older than 15 minutes; daily_cut.py lines 38-43 at the time of writing): move its reads to the Collector / Dum-E data, tests first, and the release cut must still work with Keeper off.
8. W9-4b: the poller (Collector covers every Keeper poll job): owner Cap.
9. W9-4c: issue intake: owner Cap.
10. W9-4d is NOT a Bifrost PR: `ledger_verify.py` is tower code (`~/wo`, not a git repo). Its invariants I18 (reads `_keeper_prs`) and I21 (reads `_keeper_meta`, last_ok older than 600 s) are RETIRED on the tower by the Head at switch-off. Step: retire I18 and I21 in the tower's `ledger_verify.py`, run it, and write here that it ran without them (NOT CHECKED until then).

Who decides: the Head for the switch-off timing once gates 1 to 5 are written green. Tokens/secrets Keeper holds, if any, are the human's: NOT CHECKED which secrets Keeper uses.
N = 7 (the human, 27-11 work package J2, the 7-clean-day clock; ruled again by the Head 28-11 18:15).
