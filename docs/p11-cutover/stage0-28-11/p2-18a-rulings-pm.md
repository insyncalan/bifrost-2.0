# P2-18a rulings asked of the Product Manager (one per item; read on main 77ceb79, 28-11)

R7 Replay tolerance `fold=True` (T1 S6, rows 7)
 Old: `ledger.py:418-421` `_apply` calls `engine.decide(..., fold=True)` ("a door check added after it was accepted does not stop it"); `xengine.py:126-128` passes `fold`; `core.mjs:1283` skips new-door checks when `rs.fold`.
 New: `dume.py:457-468` `rebuild` recomputes from the log; no tolerance (NOT CHECKED: what `_recomputed` does on a refused event).
 If yes: an old log always replays after a rule change; a wrong old event stays in. If no: a rule change that refuses a logged event makes rebuild raise, the Human must fix the rule or the log.
 Recommended: yes. One-line reason: the log is the record of what was accepted; a rule change must not make the ticket table unbuildable.

R8a Circuit breaker (T1 S1 `circuit_breaker`)
 Old: `scheduler.py:650-662` `trip`: n different rows refused or escalated within `window_h` -> SWEEP_PAUSED, nothing sent until SWEEP_RESUMED (`core.mjs:1282-1289`). On main it is OFF: `engine/rulesets/BUILDER.json:114` `"circuit_breaker": null`, numbers not ruled.
 If yes: the new sweep needs a pause event and a resume by Head or Human, and the numbers n and window_h. If no: no fleet pause; a bad sweep is stopped by hand.
 Recommended: no (retire). Reason: it was never switched on, and its numbers were never set.

R8b Cut-stuck alert after 6 h (`cut_alert_after_h`)
 Old: `scheduler.py:408-409`: a cut started and not done after 6 h (held time off) -> CUT_ALERT once; value 6 in `BUILDER.json:80` and `core.mjs:23`. New: no cut clock in `sweep.json` (Merged rungs only check done-check and "left out of a cut"; NOT CHECKED whether `daily_cut.py` alerts).
 If yes: a stuck cut tells the Head and the Human after 6 h. If no: a stuck cut is seen only by the next Merged rung.
 Recommended: yes. Reason: a cut that hangs blocks every release and nothing else would say so.

R8c `waiting_on` and `stalled` work-states (T1 S6)
 Old: `core.mjs:300-309` `workStateOf`: held, waiting_on, done_pending_check, stalled, active, queued; `scheduler.py:113-125` writes STALLED and CHASE; a waiting row gets no clock.
 New: work is only active, hold, escalated (`transitions.mjs:36`). Row 10 covers the chase by sweep rungs; the states themselves are this ruling.
 If yes: a row can be marked waiting on a named thing and the sweep leaves it alone; stalled shows on the board. If no: only hold stops the clock; no stalled label.
 Recommended: yes for `waiting_on`, no for `stalled` and `done_pending_check`. Reason: waiting is a Human fact the sweep cannot know; the other two are computed from the clock and the stage.

R8d Rules version stored per event (`.versions`)
 Old: `ledger.py:276` stores `engine.versions` (`xengine.py:46,139`) in the `events.rulesets` column (`db.py:80-87` verified), and `ledger.py:308,364-366` refolds a row "frozen by an older version".
 New: none; `migrations/0008_ledger_gateway.sql` has no version column (grep in the mapping), `transitions.json` has no version key.
 If yes: each event says which rules decided it; a rules file needs a version key and a migration. If no: the log carries no rules history; with R7 yes a replay uses today's rules.
 Recommended: yes, a version key on `transitions.json` and `sweep.json`, stored per event. Reason: it is cheap now and lets a wrong decision be traced to the rules of that day.
