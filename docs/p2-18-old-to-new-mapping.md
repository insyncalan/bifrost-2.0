# P2-18: old engine to new engine, mapping table

Docs only. No code was changed. Base: origin/main 77ceb79. Split (c): P2-18a adds what is missing, additively, on the new engine; P2-18b deletes the old engine and never merges before 18a. Rule for both: do not drop behaviour.

Sources read: `docs/Bifrost 2.0 Framework Design.md` (386 lines, whole file; cited as "Design L<n>" with the file's own line numbers), `rules/transitions.json` (612 lines, rows T01-T37), `engine/rules/sweep.json`, `engine/rules/qa.json`, `engine/xstate/{decide,transitions,routes,diagram}.mjs`, `engine/bifrost/{decider,engine_gate,dume,sweep,build,qa,ready,ready_wiring,rework,merge_path,roles,common}.py`, and the old side (`core.mjs`, `machine.mjs`, `generate.mjs`, `worker.mjs`, `xengine.py`, `scheduler.py`, `readapi.py`, `rulesets.py`, `lint.py`, `ledger.py`, `importer.py`, `cli.py`, `diagram.py`, the 8 gate files).

Status words: HAVE = the new side does the same thing. PARTIAL = the new side does part of it, or does it differently (Note says how). GAP = no new home; Note says the old behaviour so 18a can add it. RETIRED = the Design removes or replaces the behaviour (the Design line is cited); 18a adds nothing unless a ruling says otherwise. RETIRED is a fourth word beyond the three asked for, used so design-removed items do not inflate GAP. Anything not read to the end is marked NOT CHECKED.

Role words: the new ledger roles are listed at `engine/bifrost/roles.py:20`; this file uses role words only ("owner", "delegate", "specialist", "merge specialist").

Line numbers of `rules/transitions.json` are the line of the row's `"id"`. `sweep.json` rungs are lines 23-39 (stage 0: 23-25, stage 2: 26-30, stage 3: 31-34, stage 4: 35-37, stage 5: 38-39).

## Table 1: old item to new home

### 1. Timers

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| Hourly rungs (the hours as code) | `scheduler.py:337-411` `due()` | hard-coded hours per stage: STUCK_CHECK, STUCK_ALERT, DEEP_DIVE, STAGE_RETURN, UNASSIGNED_ALERT | `engine/rules/sweep.json:22-39`, `sweep.py:169-246` `_one_ticket`, Design L14, L350 | HAVE | One rules file, one row per stage per rung. Rung hours differ from the old numbers by design (Build 0/2/4/every 2 from 6/8; QA 0/1/2/4; RTM 0/2/4; Merged 0/every 1 from 1; Backlog 0/2/4). |
| `stage_hours["2"]` = [2,5,6] | `BUILDER.json` stage_hours; `scheduler.py:29-34,348-377`; `core.mjs:566-630` `stopVerdict`, `:755` | Building: review at 2 h and 5 h, stop and return to Ready to build at 6 h, only after two zero-movement logs | `sweep.json:26-30`; `sweep.py:47-57` `_movement`, `:235-237` first/second stop; `rules/transitions.json:156` T10, `:175` T11; Design L106-112 | PARTIAL | New stop is at +4 (two no-movement windows) and a hard stop at 8 h (`sweep.json:30`). Old exemptions: held row (HAVE: held row gets no rung, `sweep.py:183-190`), waiting_on, pinned and stuck, PR open, no builder, imported-no-builder: GAP (no such state in `transitions.json:2-13`; Design L288 has only active/hold/escalated). |
| `stage_hours["3"]` = [0,2,4] | `BUILDER.json`; `scheduler.py:337-380` | PR open: Hour 0 / +2 / +4 stuck check, alert, super alert | `sweep.json:31-34`; Design L164-169 | HAVE | New QA rungs are 0/1/2/4: start, start-missing, rerun once, escalate. |
| `stage_hours["6"]` = [4,8,12] | `BUILDER.json`; `scheduler.py:349-372` | Merged: check every 4 h, alert 8 h, super alert 12 h | `sweep.json:38-39`; Design L242 | PARTIAL | New Merged rungs only check the done-check (hour 0) and "left out of a cut" (every hour from 1, once). No 4/8/12 stuck levels. |
| `stage_hours` validator | `rulesets.py:179-183` | stage 2-7, three non-decreasing whole hours | none (`sweep.py:94-131` `_checked` validates rungs: `hour` whole or `{every,from}`, `stop` in first/hard_8h, one row per stage and hour) | PARTIAL | `_checked` covers the new file. Old rule "stage 0 and 1 take no hours" is replaced by Design L68 (stage 1 has no rungs). |
| `stall_after_h` = {"2": 2} | `BUILDER.json`; `scheduler.py:36-40,113-127` `stalled_and_chase`; `core.mjs:535-549` `quietFor`/`needQuiet`, `:526-534` `noteEvidence` | stage 2: 2 h with no evidence writes STALLED and chases; hold time is taken off | `sweep.json:27` (Build hour 2, verify `movement`, fail -> BUILD_REASSIGNED) -> `transitions.json:123` T08 | PARTIAL | Replaces "no output in 2 h" by "no rise in passing named tests and no new commit" (Design L104, L108). Work-state `stalled` and the CHASE event have no home (see work-state row). |
| `return_again_after_h` = 24 | `BUILDER.json`; `scheduler.py:167-169,189-224` (`again`), `:371`; `core.mjs:586` | a row sent back once is not sent back by itself again within 24 h; before that it is for the delegate | `sweep.py:235-237` (a second BUILD_STOPPED of the ticket becomes `stop: second`) -> `transitions.json:175` T11 (to 0); Design L109 | PARTIAL | New rule has no time window: any second stop goes to Backlog. Old 24 h grace is gone. |
| `circuit_breaker` (null = OFF in the shipped file) | `BUILDER.json` `circuit_breaker`; `scheduler.py:621-690` (`file_breaker`, `breaker_rows`, `trip`); `core.mjs:1280-1290` SWEEP_PAUSED / SWEEP_RESUMED; `ledger.py:312-316` (EVIDENCE_READ refused while paused); `rulesets.py:127-136` | n rows refused or escalated within window_h pause the whole sweep until the head or owner resumes | none. Design has no breaker (grep: no hit) | GAP | Shipped value is null (OFF), so dropping it changes no live behaviour today; still a ruling is needed. Old behaviour: pause all sweeps after n refusals in window_h, only SWEEP_RESUMED by delegate/owner resumes. Ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): no, stays OFF; deleting it is the owner's plan item 6, to be asked of the owner by the Head, not built here. |
| `timers.stage0_assign_after_h` = 4 | `BUILDER.json` timers; `scheduler.py:382-384` | stage 0, not waiting, 4 h unassigned -> UNASSIGNED_ALERT | `sweep.json:25` (Backlog +4, escalate to the specialist), only for Active Sprint tickets (`sweep.py:190`: `active_sprint`); Design L56-61 | PARTIAL | Trigger differs: not-moved at +4 rather than not-assigned. |
| `timers.check_every_h` = 4 | `scheduler.py:401` `check_step` | stages 3-6: STUCK_CHECK every 4 h | `sweep.json:31-39` | PARTIAL | Per-stage rungs replace the generic every-4 h check. |
| `timers.alert_after_h` 8, `super_alert_after_h` 12 | `scheduler.py:395-400`; `core.mjs` flag `stuck_level` | stages 3-6: STUCK_ALERT at 8 h, super at 12 h | `sweep.json:28,34,37` (escalate at +4) | PARTIAL | Two levels (8, 12) and the `stuck_level` flag are gone; one escalation at +4. |
| `timers.balance_every_h` = 4 | `scheduler.py:385-386` BALANCE_COUNT | stage 1: count of the Ready queue every 4 h | none; Design L68 ("Nothing happens here ... No hourly rungs"), `sweep.py:4` (stage 1 gets nothing) | RETIRED | Design L68. |
| `timers.stage1_escalate_after_h` = 4 | `scheduler.py:387-389`; `core.mjs:1167` READY_ESCALATED | stage 1 quiet 4 h -> escalate | none | RETIRED | Design L66-68: stage 1 waits for the pickup, no chasing. |
| `timers.deep_dive_every_h` = 6 | `scheduler.py:389-393` DEEP_DIVE | stage 2 deep-dive line every 6 h | `sweep.json:27-30` (measure every 2 h from hour 2) | PARTIAL | Replaced by the movement measure; no DEEP_DIVE line. |
| `timers.release_builder_after_idle_h` = 2 | `core.mjs:23`, `common.py:16-17` only | no reader found by grep in `scheduler.py` or `core.mjs` handlers | none | RETIRED | No code reads it (grep of both files). NOT CHECKED in tests. |
| `timers.cut_alert_after_h` = 6 | `scheduler.py:408-411,480-492` `cut_alert`; `core.mjs:1178` (CUT_STARTED / CUT_DONE flags) | a cut started and not done after 6 h (hold time off) -> CUT_ALERT | `sweep.json:39` (rung `not_left_out_of_a_cut`, `sweep.py:74-82` `_cut`); cut script `engine/tower/daily_cut.py` (NOT CHECKED) | GAP | New rung watches rows left out of a cut, not a stuck cut. Old behaviour: alert once per cut after 6 h not done. Ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): yes, alert only, never stops a cut. |
| `HOLD_LINE_AFTER_H` = 72 | `core.mjs:490`, `scheduler.py:313-330` `daily_lines` | one line a day for a hold older than 72 h, and for a pin | `sweep.py:183-190` (`HELD_LINE`, "held N days", one a day from day 1); Design L349 | HAVE | Threshold 72 h becomes 1 day by design. Pin line: GAP (no pin state, see Section 7). |
| `timers` validator | `rulesets.py:184-188` | only known clock names, whole hours from 1 | `sweep.py:94-131` | PARTIAL | Different file, own validator. |

### 2. Loop caps

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| `loop_cap(stage)` | `scheduler.py:581-584` | reads the cap of the loop of a stage from the 8 gate files, used by the escalation report line (`:586-592`) | none as a function. Build cap: `build.py:25` `ROUNDS = 3`, `:286-293` `round_limit` -> BUILD_ROUND_LIMIT_HIT -> `transitions.json:138` T09; Design L101, L313 | PARTIAL | Only the Build cap exists. It is a constant in `build.py`, not a row in a rules file (Design L14, L350 want a file). |
| Build round limit 3 | Design L101 | 3 failed rounds in Build -> escalate | `build.py:26` `ROUND_KINDS = (BUILD_EXIT_CHECKED, PRE_CI_RECORDED)` | PARTIAL | A QA fail counts as one build round (Design L159; `transitions.json:260` T16 effect `round: 1`), but `QA_FAILED` is not in `ROUND_KINDS` (NOT CHECKED whether another module counts it). |
| LINT loop: cap 2, counts REVIEW_CHANGES, escalate to the specialist | `LINT.json` loop; `core.mjs:276-298` `countLoop` | two corrections of the ticket -> specialist decides | `transitions.json:32` T02 (no counter); `sweep.json:25` (Backlog +4 escalates to the specialist) | PARTIAL | Time-based escalation replaces the count. |
| CI_SCAN loop: cap 2, counts CHASE, escalate to the head | `CI_SCAN.json` loop | no build output after two chases -> head moves the ticket back to Ready | `sweep.json:27-28` (+2 reassign, +4 stop) -> `transitions.json:123,156` | PARTIAL | Time-based; CHASE event gone. |
| PT_MAP_CI loop: cap 3, counts CHECK_RED, same cause | `PT_MAP_CI.json` loop (`same: cause`, `keep_until: 4`) | three red runs on the same cause -> the lead names the cause | `transitions.json:260` T16 (QA_FAILED -> Build); `build.py:286` | PARTIAL | No per-cause count, no keep_until. A red check is one build round (if counted, see above). |
| READ loop: cap 2, counts READ_CHANGES, escalate to the specialist | `READ.json` loop (`keep_until: 5`) | two CHANGES rounds -> specialist decides | read is one blocking QA check (`qa.json:45-51` `blocking`), fail -> T16 | GAP | No count of read rounds. Old behaviour: second CHANGES read escalates to the specialist and holds. |
| MERGE_ARGOS loop: cap 2, counts MERGE_REFUSED and NEW_COMMIT | `MERGE_ARGOS.json` loop | merge refused twice -> head diagnoses | `transitions.json:317` T20 (MERGE_FAILED -> 4R); `rework.py:53-69` `alerts` (queue over 5, decision over 24 h) ; Design L199-200 | GAP | No per-ticket cap on merge failures. Old: second refusal escalates. |
| DONE loop: cap 1, counts SHARD_FAILED, `holds: false` | `DONE.json` loop | shard failure files a P0 row, does not hold | `transitions.json:524` T33 (MAC_CHECK_FAILED -> tech debt ticket); Design L152, L298 | HAVE | Same, by the Mac rule. |
| TAG and BUILDER loops: cap null | `TAG.json`, `BUILDER.json` loop | recorded, never escalated | none needed | RETIRED | BUILDER's counts BALANCE_COUNT (retired above); TAG housekeeping has no cap. |
| Loop machinery: escalated state, `resolved_by`, LOOP_RESOLVED, `keep_until`, blocked_by sentence | `core.mjs:259-298,300-340`; `rulesets.py:72-112` `validate_loop` | an escalation holds the row (blocked_by text) until a named role signs LOOP_RESOLVED | `transitions.json:138` T09, `:223` T14 set `work: escalated`; no row clears it | GAP | After `work: escalated` the only rows that set `work: active` are T24, T25 (from hold) and T36 (hold released): `transitions.json:371,393,574`. Old behaviour: LOOP_RESOLVED by the allowed roles clears the escalation. |
| `rulesets.validate_loop` rules (cap whole from 1 or null, escalate_to a role, counts known) | `rulesets.py:72-112` | refuse a bad loop block | `rowcheck.py` `check_transitions` (a `to` that is no state and not `=` refused), `check_sweep` (empty `gather`, `act`, `verify` refused), `check_qa` (cap of at least 1) | PARTIAL | The old loop rules `stage`, `counts`, `same`, `escalate_to`, `resolved_by`, `holds`, `keep_until` have no key in the new files, so they are RETIRED with this line (nothing left to validate). Only `sweep.py:94-131` and `rowcheck.py` validate; the strict one-line reader of `transitions.json` is still the GAP of Section 4. |

### 3. Void rules

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| `void_for(rs, event)` and the voided_by lists | `rulesets.py:248-253`; `lint.py:10,235-247` (`_ruleset`, `_event`); `core.mjs:409-444` `applyVoid`, `:348-395` `finish`, `:18` `VOID_CLEARS` | an event on a gate's voided_by list moves the ticket to the line's `to_stage`, clears that gate's evidence, notifies roles, sets blocked_by text | rows: `transitions.json:60` T04, `:223` T14, `:288` T18; Design L308, L318, L322, L345 | PARTIAL | New side is one explicit row per void, not a table of lines per gate. Per-line coverage is in Table 2. `notify` roles and `blocked_by` text have no home. |
| Head-changed voiding (NEW_COMMIT, HEAD_MOVED, READER_FIX_PUSHED) | `core.mjs:347` `PUSHED`, `:397` `ABOUT_ONE_HEAD`; gate files PT_MAP_CI, READ, MERGE_ARGOS, CI_SCAN | a moved head voids checks and read of the old head; stage falls back | `transitions.json:288` T18 (3, 4, 4R: same state, `void_results`, `rerun_checks`); `transitions.mjs:67` (read effect); `qa.py:114-135` `results` (results per head, newest run wins); Design L322, L345 | HAVE | Old fall-back stage (2, 3 or 4 depending on gate) becomes "same state, results void". |
| Merge of main does not void | `MERGE_OF_MAIN_PURE` (not_voided_by in CI_SCAN, PT_MAP_CI, READ, MERGE_ARGOS); `core.mjs:397` | a pure merge of main keeps the read (delta read) | `transitions.mjs:67` (`only_merge_of_main` -> read `none`, else `delta_on_new_commits`); `qa.py:155-166` `is_merge_of_main`; `qa.py:124-130`; Design L345 | HAVE | |
| IDENTICAL_PATCH (new head, same diff, not voided) | `PT_MAP_CI.json`, `READ.json` not_voided_by | a new head with the same diff keeps results | none; Design L345 names only merge of main | GAP | Old: identical diff keeps checks and read. |
| BODY_EDITED void, stages 0-4 | `LINT.json`, `BUILDER.json`, `CI_SCAN.json`, `PT_MAP_CI.json`, `READ.json` (to stage 0) | any edit of points, words or DoD returns the ticket to 0 | `transitions.json:60` T04 (stage 1 -> 0), `:223` T14 (stages 2, 3, 4, 4R: escalate, no reset); `ready.py:90-97`; `ready_wiring.py:30-41`; Design L43-44 | HAVE | Design L44 replaces "return to 0" by "escalate, no reset" in stages 2-4. |
| BODY_EDITED / SCOPE_CHANGE on Merged and Released | `DONE.json`, `TAG.json` (`to_stage: stays`, text "done-check void: ... at <time>"); `common.py:58-68` `done_void`, `void_text` | a body or scope change after merge is flagged, the row does not move | none: `transitions.json` has no row from stages 5, 6 for a body change | GAP | Old behaviour: flag `done_void` shown on every report line of the row. |
| SCOPE_CHANGE (to 0) | `LINT.json`, `READ.json` | a scope change returns the ticket to stage 0 | none; Design has a scope script (L148) which is a different check | GAP | |
| PR_CLOSED_UNMERGED (to 2) | `CI_SCAN.json`, `PT_MAP_CI.json`, `READ.json`, `MERGE_ARGOS.json` | PR closed without merge returns the ticket to Building | none: `collector.py:145` handles `closed` only when merged | GAP | Old: ticket back to Building, coverage removed. |
| PR_REVERTED | `DONE.json` (to 4); `core.mjs:461` `LATE_ON_CLOSED` | merged PR reverted -> reopen | `transitions.json:460` T29 (Merged -> Build, fresh branch, clears scan, checks, approval), `:538` T34 (Released -> Reverted); Design L244, L332, L337 | HAVE | |
| DRIFT_DETECTED (to 2) | `DONE.json` | drift detector reopens a wrong merge | `drift.py:67-133` (board vs ledger; GitHub facts the ledger never took in); Design L276 | GAP | `drift.py` compares and orders board fixes; no engine row reopens a ticket. |
| REQUIRED_CHECK_RED / SKIPPED, MERGEABLE_NOT_CLEAN | `PT_MAP_CI.json`, `MERGE_ARGOS.json` | red or skipped required check, or unclean merge state, voids and sends back | `transitions.json:260` T16 (QA_FAILED), `:317` T20 (MERGE_FAILED); `qa.py:168-190` `verdict` | PARTIAL | Rolled into two events; no per-check text. |
| Part rows: PARTS_SET, PART_COUNT_CHANGED, PART_FOLLOWUP_MISSING, PART_PR_CLOSED_UNMERGED, PARTIAL | `MERGE_ARGOS.json`, `DONE.json`, `core.mjs:168-221` | rows split into part x of y | none | RETIRED | Design L36 ("no parts inside one ticket"). |
| Point-map and stamp voids: POINTS_VERSION_CHANGED, POINT_MAP_CHANGED, POINTS_EDITED, NEWER_STAMP_OTHER_HASH, POINT_MARKED_PROPOSAL | `core.mjs:396` `POINTS_CHANGED`; gate files | the old points and stamp model | none | RETIRED | Design L30-46 (five items, hash lock), L99-100 (named tests). |
| TEST_RENAMED_OR_REMOVED | `CI_SCAN.json` | a named test renamed or removed voids | `qa.py:20` `ALWAYS` (test_honesty blocks every ticket), `qa.json:45-51`; Design L147 | PARTIAL | The script is not in this repo (`qa.py:9`: run by others); only its result line is read. |
| Tag voids: TAG_CHECK_MISS, WRONG_TAG, ISSUE_REOPENED, RELEASE_PULLED_BACK_TO_PRERELEASE | `TAG.json`; `core.mjs:461` | a wrong or retracted tag keeps the row at Released and lists it | `transitions.json:480` T30 (RELEASE_CHECK_FAILED), `:597` T37 (hand tag); Design L234 | PARTIAL | ISSUE_REOPENED and "pulled back to pre-release" have no row. |

### 4. stage_to, GATE_REACHED, gate_files_why, load_reached

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| `stage_to` of each gate file | 8 gate files; `core.mjs:11-12` | the stage a gate reaches on approval | the `to` of each row: `transitions.json:46` (0 -> 1), `:107` (1 -> 2), `:209` (2 -> 3), `:276` (3 -> 4), `:416` (4 -> 5), `:494`, `:508` (5 -> 6); state names `:2-13` | HAVE | The stage line differs: old 0-7 (eight stages), new 0-6 plus 4R and REV (Design L5, L288). |
| `GATE_REACHED` | `readapi.py:174` (read at import), `core.mjs:13` | map gate -> stage reached; used by `readapi` ticket and gates views | `transitions.json` rows; `engine_gate.py:41-46` `columns` (state -> stage, sub_state, work_state); `tower/views_build.py` `state_key` (stage + sub_state -> state key) | HAVE | |
| `load_reached(folder)` | `readapi.py:166-171` | reads `stage_to` of the 8 files strictly | `transitions.mjs:8` `loadRules` (plain JSON.parse); `rowcheck.py` `check_reached` (one line per state no chain of rows reaches from `none`; it does not read `when` or `ctx`, `routes.mjs` stays the exact check) | PARTIAL | Reachability is checked; still no strict reading, see next row. |
| `gate_files_why(folder)` strict reader | `readapi.py:91-163`; `generate.mjs` `gateFilesWhy` | refuse a bad file with one line: not JSON, bad type, unknown key, duplicate gate, depth over 100, non-UTF-8 name | none for `rules/transitions.json`; `routes.mjs:15-23` checks reachability and dead ends only | GAP | Old: one-line refusal per cause, same words in both readers. New: no key or type check on rows (`transitions.mjs:19-21` reads `when`, `ctx`, `effect` as given). NOT CHECKED: a test that validates the rows' shape. |
| `rulesets.KEYS`, `unknown_keys`, `validate` | `rulesets.py:30-37,115-124,139-245`; `rulesets/schema.json` (244 lines) | list of keys something reads; a typo is never ignored | none | GAP | Same GAP. 18a: a row validator for `rules/transitions.json` (keys id, from, event, when, ctx, to, effect, design; `to` a known state or "="). |
| Stage names | `common.py:9`, `core.mjs:6` | 0 Backlog ... 7 Released | `transitions.json:2-13` `states` | HAVE | |

### 5. Signer roles and signed_by

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| `signed_by_roles` per gate | 8 gate files; `rulesets.py:159-161`; `lint.py:11,264` (`check_signer`); `roles.py:10-16` | only the listed roles may approve a gate | none per row. `engine_gate.py` passes `actor = env["role"]` into the event; guards on actor: `transitions.json:371` T24, `:393` T25 (owner or specialist); pickup: `decider.py:61` | GAP | Old: gate approval refused unless the signer's role is on the file's list. New: any ledger role can send any move (e.g. QA_PASSED). 18a: add an `actor` condition to the rows that need one (the rows already support `when: {actor: [...]}`, `transitions.mjs:19-21`). |
| `EVENT_SIGNERS` (who may send each event kind) | `core.mjs:445-458` (about 70 kinds); `xengine.py:50` `.signers` | per-kind allowed roles, checked in `decide` | none | GAP | Same. Only consumer of `.signers` outside tests: none found in `bifrost/*.py` (grep). |
| Role vocabulary | `roles.py:2` (FDE, Product Manager, Head, Human, CI, Scheduler, specialist) | roles never names | `roles.py:20` `LEDGER_ROLES`, `dume.py:52-94` `problems` (role must be in the list), Design L286 (actor from the login, IR-1) | HAVE | Map by meaning: Head -> delegate, Human -> owner, Scheduler -> Sweep, CI -> CI, FDE and Product Manager -> Builder, Reader or none (Design L26). |
| Pickup by owner or relayed by the delegate | Design L72; old BUILDER gate signed by the head | only the owner, or the delegate quoting the owner, triggers a pickup | `decider.py:61` `pickup_event`, `cli.py:227-251` | PARTIAL | `PICKUP_REQUESTED` has no row in `transitions.json` (decider refuses it: `tests/test_p2_pickup_06_08.py:3-4`, "OPEN QUESTION"). Rows T05-T07 start at BUILD_ENTRY_CHECKED. |
| Hold and resume signers | `core.mjs:445-458` (HOLD, RESUME, SET_HOLD, CLEAR_HOLD: head, owner) | only head or owner holds or clears | `transitions.json:553` T35, `:574` T36 (no actor condition) | PARTIAL | Rows exist; the signer limit does not. |
| Who decides after FEATURE_CHANGE_NEEDED | Design L199 | specialist or owner | `transitions.json:371,393` (`actor: [specialist, owner]`) | HAVE | |
| Command planners: `correct`, `unpin`, `own`, `release`, `setpr`, `dispose`, `verdict`, `sizereason` | `cli.py:29,96-206` (`plan`), `:260-350` `main` (`engine.decide(stored, role, ev, now)` at `:305`) | the old operator commands, each makes an old event and asks the old machine | none (`cli.py:227` `pickup` and `:208` `report` are the new-side commands) | GAP | Old: operator commands for owner, release, PR link, disposal, verdict, size reason, pin. NOT CHECKED whether any script or tower job still calls them. |

### 6. snapshot, derive, .blank, .versions, .config

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| Engine object and calls | `xengine.py:30-150`; `worker.mjs:1-26`; ops decide, derive, info, reload, resume | a persistent Node worker per process, one JSON line per request, restart and fork handling | `decide.mjs:1-21` (one call per decision, batch mode), `decider.py:30-54` `_call`, `decide`, `decide_batch`; Design L284 | HAVE | Design L284: a script per decision, no daemon. |
| `XEngine.decide(state, signed_by, event, ts, fold=False)` | `xengine.py:126-131`; callers `ledger.py:158,320,330,350,421`, `cli.py:305` | new snapshot or Rejected | `decider.decide(state, event)` `decider.py:47`; `engine_gate.decide(state, env)` `engine_gate.py:48`; `transitions.mjs:53-71` | HAVE | New call takes no `ts` and no `signed_by` (the actor is in the event). |
| `fold=True` (replay tolerance) | `xengine.py:128`; `ledger.py:418-421` `_apply` | an old log replays even if a door check was added after the event | `decide_batch` `decider.py:52`; `engine_gate.py` docstring ("raise when a rule change refuses an event the log holds") | GAP | Old: replay lets an already-accepted event through. New: rebuild raises. 18a: decide whether replay must tolerate (NOT CHECKED against `dume.py:457-471` `rebuild`). Ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): yes, rebuild replays an already-accepted event after a rule change. |
| Stored snapshot | `xengine.py:131`; `core.mjs:31-47` `newContext` (a context of about 60 fields) | XState persisted snapshot per ticket | `transitions.mjs:23` `BLANK`, `:52-70` (state = `{state, work, done_check_failed}`); `engine_gate.py:41-46`; `dume.py:162-169` `_row`; Design L284-288 | PARTIAL | Fields the old context held (pr, builder, merged, tag, body_hash, loops, flags, held, waiting_on, pinned, evidence times, build_logs) are not in the new state. They live in event bodies and per-module reads (`qa.py:114` `results`, `merged.py:69` `rows`, `sweep.py:169`). |
| `derive(state) -> (stage, blocked_by)` | `xengine.py:133-135`; `core.mjs:94-166` `deriveChain`, `:227-247` `derive`; `ledger.py:26` (blocked_by column); `importer.py:389` | stage computed from evidence; the sentence for what the row waits for | stage = the row's `to`: `transitions.mjs:65`; reasons: `build.py:64-125` `entry_check` (`failing`), `qa.py:168-190` `verdict` (`checks`), `tower/views_build.py` (gates section) | PARTIAL | New stage is moved by events only (Design L261, L286); no computed stage and no single blocked_by text. |
| `.blank` | `xengine.py:52`; `ledger.py:494` (rebuild of a frozen row) | a blank context | `transitions.mjs:23` `BLANK` | HAVE | |
| `.versions` | `xengine.py:46`; `ledger.py:276`, `db.py:80` (events.rulesets column) | version of each gate file stored with every event | none: `migrations/0008_ledger_gateway.sql` has no rules or version column (grep); `transitions.json` has no version key (`:1-18`) | GAP | Old: each event records the rule versions it was decided under, and a row "frozen by an older version" (`ledger.py:308`) is rebuilt. Design L370 deletes "old engine log versions"; whether new events need a rules version is not stated. Needs a ruling. Ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): yes, rules version per event. |
| `.config` | `xengine.py:49`; `generate.mjs:185-205` | required_checks, required_at_merge, size_band, timers, stage_hours, stall, return_again, breaker, loops | `engine/rules/qa.json` (size `:3-6`, blocking, ci_checks), `engine/rules/sweep.json` | PARTIAL | `required_checks` was 5 names plus Scan; `qa.json` `ci_checks.ci.names` is `["Tests passed"]` (the other four were point-map checks, retired). `size_band` 400/800 becomes S 399, M 800 (`qa.json:3-6`). |
| `.signers`, `.kinds`, `.generic`, `.handlers` | `xengine.py:47-51`; `worker.mjs:21` | info about the machine for tests | `engine_gate.py:32-38` `moves()` (event kinds the list decides) | RETIRED | No consumer in `bifrost/*.py` except `xengine.py` itself (grep); NOT CHECKED in tests. |
| Ledger on the old engine | `ledger.py:15-27` `row_for`, `:50-56` `default_engine`, `:300-360` `submit`, `:363` `current`, `:424` `_fold`, `:494`, `:514` `rebuild` | one transaction writes event and ticket row; replay | `dume.py:340` `Gateway.append` (compare-and-append, idempotent by event id), `:438` `self_check`, `:457` `rebuild`; Design L259-268 | HAVE | `ledger.py` rules that are not in `dume.py`: closed and reopened rows, late reverts landing after a reopen (`:323-355`), amendments refused while closed (`:153-162`), `Conflict` on a seen-seq (`:303`). Whether Dum-E covers these is NOT CHECKED; Design L264 (outside activity always recorded) covers late facts. |
| Close, reopen, dispose, pin, owner, release | `core.mjs:15,27` `CLOSE_KINDS`/`KINDS`; `:445-458` CLOSE, REOPEN, DISPOSED, PIN, UNPIN, OWNER_SET, RELEASE_SET; `:318-337` `settleClosed` | a ticket is closed as superseded, duplicate, not planned, shipped; pinned; given an owner and a release | `dume.py:137-160` `fold` (release carried in an event body; `HOLD_SET`, `HOLD_RELEASED`, `ESCALATED`); `build.py:64-125` (owner claim) | GAP | `transitions.json:2-13` has no closed state and no close row. Old: closed row has no clock, late facts wait until reopen. |
| Work-states | `core.mjs:300-340` `WORK_STATES` (queued, active, waiting_on, hold, stalled, done_pending_check); `common.py:27-42` | six work-states, stalled written by the scheduler | `transitions.mjs:23`, `:36` (`work`: active, hold, escalated); Design L288 | PARTIAL | Design L288 lists active, hold, escalated. `waiting_on` (SET_WAITING_ON, CLEAR_WAITING_ON), `stalled`, `done_pending_check` have no home. Ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): `waiting_on` yes; `stalled` and `done_pending_check` stay as on main, nothing new built. |
| Import of the old ledger | `importer.py:193,330,381` (`XEngine()` in import, verify, drops); `cli.py:281` | import old rows, check the replay, list the stage a row drops to | `seed.py` (SEEDED_FROM_OLD_LEDGER, `dume.py:137-160`); Design L362 ("All items ... start as Backlog ... No old-stage mapping is needed") | RETIRED | Design L362 and `tower/views_build.py` header. |

### 7. Diagram

| Old item | Old file:line | What it does | New home file:line | Status | Note |
|---|---|---|---|---|---|
| Stage diagram | `diagram.py:6` imports `rulesets`; `:9-27` `mermaid()`; output `diagrams/stages.mmd` | Mermaid from the 8 gate files: one arrow per gate (`stage_from` -> `stage_to`, label "gate (roles)"), dashed lines for every `voided_by` entry | `xstate/diagram.mjs:1-14`; output `diagrams/stages-xstate.mmd` (existing in repo) | HAVE | New one draws every row of `transitions.json` with its `when` condition and the final states. |
| Signer labels on arrows | `diagram.py:18-19` | "gate (FDE/Product Manager)" | none (rows have no signer, see Section 5) | GAP | Follows the signer GAP. |
| Diagram freshness check | `smoke.sh:58` (stages.mmd), `:59` (stages-xstate.mmd); `.github/workflows/bifrost-ci.yml:28-29` runs `smoke.sh`; `engine/tests/test_diagram_1_8.py` | both files regenerated and diffed in CI | `smoke.sh:59` and `engine/tests/test_routes_diagram_x6_x9.py` | HAVE | 18b removes line 58 and the old file together. |

## Table 2: the 8 gate rulesets, key by key

Each key of each file in `engine/rulesets/` and its new home. Row ids T## are in `rules/transitions.json`.

### LINT (stage 0 -> 1)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 0 / 1 | T03 `transitions.json:46` | HAVE |
| `approves` | ticket body by hash (points, words, DoD: `lint.py:27`) | five-item section hash: `ready.py:56-97`, `lint.py:185` `ready_hash`; T03 `effect.lock` | PARTIAL (hashed content changed by Design L31) |
| `recorded_as` | ticket_hash, stamp, signer_role, ts | `ready.py:100-119` `assessment_result` (hash, verdict, items, model, time) | PARTIAL (no stamp) |
| `signed_by_roles` | FDE, Product Manager | none; Design L26 (no lead or PM signs) | RETIRED |
| `voided_by` BODY_EDITED | to 0 | T04 `transitions.json:60` via `ready_wiring.py:30-41` | HAVE |
| `voided_by` SCOPE_CHANGE | to 0 | none | GAP |
| `voided_by` POINT_MARKED_PROPOSAL | to 0 | none | RETIRED (Design L36) |
| `voided_by` NEWER_STAMP_OTHER_HASH | to 0 | none | RETIRED (hash lock, Design L42) |
| `voided_by` READY_CHECK_WITHDRAWN | to 0 | none | GAP |
| `not_voided_by` HEADER_EDITED | header edit never voids | `ready.py:90-97` `five_items_changed` (hash of one section) | HAVE |
| `loop` | cap 2, REVIEW_CHANGES, specialist | `sweep.json:25` (+4 escalate) | PARTIAL |

### BUILDER (stage 1 -> 2)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 1 / 2 | T05-T07 `transitions.json:72,92,107` | HAVE |
| `approves` | builder assigned by the head naming the FDE and hash; lint ready and stamp current rechecked | `build.py:64-125` `entry_check` (six checks; `hash_match` `:24`); T07 | PARTIAL (six entry checks of Design L73-79; PICKUP_REQUESTED has no row) |
| `recorded_as` | builder_role_holder, points_hash, signer_role, ts | `build.py:126-142` `entry_envelopes` (owner claim, BRANCH_CREATED) | PARTIAL |
| `signed_by_roles` | head | `decider.py:61` `pickup_event` | PARTIAL |
| `voided_by` POINTS_EDITED | to 0 | T04 (body change in stage 1) | HAVE |
| `voided_by` BODY_EDITED | to 0 | T04 `:60`, T14 `:223` | HAVE |
| `voided_by` BUILDER_RELEASED | to 1 | T10 `:156` (BUILD_STOPPED first, or 8 h) | PARTIAL (release by hand has no row) |
| `not_voided_by` AMENDMENT_APPROVED | approved amendment re-stamps | none; Design L44 (change in stage 2+ escalates) | RETIRED |
| `entry_refusals` SIGNER_NOT_HEAD | refuse assignment not signed by the head | `decider.py:61` | PARTIAL |
| `entry_refusals` STAMP_NOT_CURRENT | refuse if stamp not current | `build.py:24` `hash_match` -> reason `stale` -> T06 `:92` | HAVE |
| `timers` (9 names) | see Table 1, Section 1 | `sweep.json` | PARTIAL / RETIRED per name |
| `loop` | cap null, BALANCE_COUNT | none | RETIRED |
| `stage_hours` | 2: [2,5,6]; 3: [0,2,4]; 6: [4,8,12] | `sweep.json:26-34,38-39` | PARTIAL |
| `return_again_after_h` | 24 | `sweep.py:235-237`, T11 | PARTIAL |
| `circuit_breaker` | null (off) | none | GAP |
| `stall_after_h` | {"2": 2} | `sweep.json:27`, T08 | PARTIAL |

### CI_SCAN (stage 2 -> 3)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 2 / 3 | T13 `transitions.json:209` | HAVE |
| `approves` | green scan on the head, signed point map, named tests present and red on main | `build.py:225-279` `exit_check` (done signal, named tests in the change, tests-first proof, pre-CI green on the head, scan clean; Design L119-125) | HAVE |
| `recorded_as` | head_sha, ci_scan_run, point_map_hash, red_on_main_run | `build.py:280-285` `exit_envelope`; `build.py:213-224` `pre_ci_record` | PARTIAL (no point map) |
| `signed_by_roles` | FDE, CI | none | GAP (Section 5) |
| `voided_by` PR_CLOSED_UNMERGED | to 2 | none | GAP |
| `voided_by` POINTS_VERSION_CHANGED | to 0 | none | RETIRED (Design L30-46) |
| `voided_by` NEW_COMMIT | to 2 | T18 `:288` (3, 4, 4R); in stage 2 a new head is the build itself | HAVE |
| `voided_by` POINT_MAP_CHANGED | to 2 | none | RETIRED |
| `voided_by` TEST_RENAMED_OR_REMOVED | to 2 | `qa.py:20` test_honesty (result line only) | PARTIAL |
| `voided_by` BODY_EDITED | to 0 | T14 `:223` | HAVE |
| `not_voided_by` NEW_HEAD_SCAN_GREEN_MAP_SAME, MERGE_OF_MAIN_PURE | keep | `transitions.mjs:67`, `qa.py:155-166` | HAVE (MERGE_OF_MAIN_PURE) / RETIRED (map) |
| `not_voided_by` NAMED_TEST_FLAKY | a flaky named test does not void | Design L150 (flake twice = quarantine, Tech Debt - Priority); no code found | GAP |
| `loop` | cap 2, CHASE, head | `sweep.json:27-28` | PARTIAL |

### PT_MAP_CI (stage 3 -> 4)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 3 / 4 | T17 `transitions.json:276` | HAVE |
| `approves` | point-map, Tests passed, closes-guard, test-exists, nocards green on the head; PR inside size band | `qa.py:168-190` `verdict` (every blocking result on one head) | PARTIAL (point-map checks retired; size band becomes computed size and risk, `qa.py:45-60`) |
| `recorded_as` | head_sha, checks, size_band | `qa.py:168-190` (QA_PASSED carries `checks` by run id, `tech_debt`) | HAVE |
| `signed_by_roles` | CI, FDE | none | GAP (Section 5) |
| `required_checks` | Tests passed, bifrost-point-map, bifrost-closes-guard, bifrost-test-exists, nocards | `qa.json` `ci_checks.ci.names` = ["Tests passed"] | PARTIAL (four names dropped with the point map; NOT CHECKED whether `nocards` stays a required check) |
| `size_band` | 400 normal, 800 split | `qa.json:3-6` (S 399, M 800) | HAVE (no longer blocks: Design L36, L100) |
| `voided_by` PR_CLOSED_UNMERGED | to 2 | none | GAP |
| `voided_by` NEW_COMMIT | to 3 | T18 | HAVE |
| `voided_by` REQUIRED_CHECK_SKIPPED, REQUIRED_CHECK_RED | to 3 | T16 `:260` | PARTIAL |
| `voided_by` BODY_EDITED, POINTS_VERSION_CHANGED | to 0 | T14 / none | HAVE / RETIRED |
| `not_voided_by` MERGE_OF_MAIN_PURE | keep | `qa.py:155-166` | HAVE |
| `not_voided_by` IDENTICAL_PATCH | keep | none | GAP |
| `entry_refusals` SIZE_BAND_EXCEEDED | over 800 refused | none | RETIRED (Design L36: PR size is not a hard limit) |
| `loop` | cap 3, CHECK_RED, same cause, keep_until 4 | `build.py:25,286` | PARTIAL |

### READ (stage 4 -> 5)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 4 / 5 | read is a QA check inside stage 3 (Design L149); no own stage | PARTIAL |
| `approves` | READ APPROVE on the exact head by a non-builder | `qa.py:114-135` `results` (read result per head, delta read carried on merge of main); `qa.py:74-97` `entry` (read required by risk and size) | HAVE |
| `recorded_as` | head_sha, reader_role_holder, points | `qa.py:70-73` `_env` (head, check, result, run id) | PARTIAL (no reader name; no points) |
| `signed_by_roles` | FDE, Product Manager | none | GAP |
| `voided_by` NEW_COMMIT, HEAD_MOVED | to 4 | T18 | HAVE |
| `voided_by` READER_FIX_PUSHED | to 4, delta read | Design L345 (delta read on new commits), `transitions.mjs:67` | HAVE |
| `voided_by` PR_CLOSED_UNMERGED | to 2 | none | GAP |
| `voided_by` READ_CHANGES | to 4 | read fail -> T16 | HAVE |
| `voided_by` POINT_MAP_CHANGED | to 2 | none | RETIRED |
| `voided_by` SCOPE_CHANGE | to 0 | none | GAP |
| `voided_by` BODY_EDITED | to 0 | T14 | HAVE |
| `not_voided_by` IDENTICAL_PATCH | keep | none | GAP |
| `not_voided_by` MERGE_OF_MAIN_WITH_DELTA_READ, MERGE_OF_MAIN_PURE | keep | `transitions.mjs:67`, `qa.py:155` | HAVE |
| `not_voided_by` BY_EYE_POINT_PENDING | by-eye pending does not void | Design L151 (by-eye is its own blocking check, when UI) | HAVE |
| `entry_refusals` READER_IS_AUTHOR | reader is the author or builder | Design L149 (fresh reader that never saw the build); no check in `qa.py` | GAP |
| `loop` | cap 2, READ_CHANGES, specialist, keep_until 5 | none | GAP |

### MERGE_ARGOS (stage 5 -> 6)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 5 / 6 | T26 `transitions.json:416` (4 -> 5), T27 `:428` (hand merge) | HAVE (renumbered) |
| `approves` | required checks plus Scan on the head, mergeable clean, read APPROVE; merge by the head with `--match-head-commit` | `merge_path.py:64-108` `engine_events`, `:109-124` queue and requeue orders, `queue_label.py`; Design L187-192 (Mergify combined run) | HAVE |
| `recorded_as` | head_sha, merged_pr, merge_commit_sha, checks, part fields | `merged.py:35-66` `envelope` (merge sha, files, tree, head, queue, merged_by) | HAVE (part fields retired) |
| `signed_by_roles` | head | none (Mergify and the collector are sources, Design L260) | RETIRED |
| `voided_by` NEW_COMMIT | to 4 | T18 | HAVE |
| `voided_by` REQUIRED_CHECK_RED, REQUIRED_CHECK_SKIPPED, MERGEABLE_NOT_CLEAN | to 4 | T20 `:317` MERGE_FAILED -> Rework | PARTIAL |
| `voided_by` PART_PR_CLOSED_UNMERGED, PART_COUNT_CHANGED, PART_FOLLOWUP_MISSING | to 5 | none | RETIRED (Design L36) |
| `voided_by` PR_CLOSED_UNMERGED | to 2 | none | GAP |
| `not_voided_by` PART_MERGED_OTHERS_PENDING, NEW_HEAD_OTHER_PART | part rows | none | RETIRED |
| `not_voided_by` ARGOS_ADVISORY_RED | Argos advisory | Design L373 (Argos cut) | RETIRED |
| `not_voided_by` MERGE_OF_MAIN_PURE | keep | `transitions.mjs:67` | HAVE |
| `not_voided_by` MACOS_SHARD_FAILED_OR_NOT_RUN | Mac never blocks | `qa.json:52-58` `never_blocks.mac`; `qa.py:168-190` `tech_debt`; T33 `:524` | HAVE |
| `loop` | cap 2, MERGE_REFUSED and NEW_COMMIT, head | `rework.py:53-69` (queue over 5; decision over 24 h) | GAP (per-ticket cap) |

### DONE (stage 6 -> 7)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 6 / 7 | T28 `transitions.json:444` (done-check at merge), T31 `:494` (Released) | PARTIAL (the done-check moves no stage in the new line; Design L227) |
| `approves` | done-check by the product manager naming the merged head, per-point evidence | `engine/tower/done_check.py` (run at merge, `--ref`; NOT CHECKED); T28 `effect.done_check_failed` | PARTIAL |
| `recorded_as` | merged_pr, head_sha, merge_commit_sha, done_check_head8, per_point_evidence | `merged.py:35-66`; `transitions.json:444` | PARTIAL |
| `signed_by_roles` | Product Manager | none; Design L227 (the script runs, nobody signs) | RETIRED |
| `voided_by` PR_REVERTED | to 4 | T29 `:460` | HAVE |
| `voided_by` DRIFT_DETECTED | to 2 | `drift.py:67-133` (no engine row) | GAP |
| `voided_by` DONE_APPROVAL_WITHDRAWN | to 6 | none | RETIRED (no sign-off, Design L227) |
| `voided_by` BODY_EDITED, SCOPE_CHANGE | stays, flag `done_void` | none | GAP |
| `entry_refusals` DONE_CHECK_NAMES_OTHER_HEAD | done-check on another head | Design L227 (check against the merge commit, `--ref`) | PARTIAL |
| `entry_refusals` PARTIAL_ROW_RAISED | part rows | none | RETIRED |
| `loop` | cap 1, SHARD_FAILED, `holds: false` | T33 `:524` | HAVE |

### TAG (stage 7, `stage_from` = `stage_to` = 7)

| Key | Old value | New home | Status |
|---|---|---|---|
| `stage_from`/`stage_to` | 7 / 7 | T31 `:494`, T32 `:508` (Merged -> Released) | HAVE |
| `approves` | tag matches exact release version (rc, beta, alpha never count), issue closed, tag-tree check of each point | Design L234 (`git merge-base --is-ancestor <merge_sha> <tag>`); the cut script `engine/tower/daily_cut.py` (NOT CHECKED); `core.mjs:16` `EXACT_TAG` has no new twin | PARTIAL |
| `recorded_as` | tag, release, tag_tree_check | `collector.py:233` RELEASE_PUBLISHED line (tag, sha); `github_lines.py:10`: RELEASE_PUBLISHED names no ticket, so it is no ledger event there | PARTIAL |
| `signed_by_roles` | Head, Product Manager | none | RETIRED (Design L233: one script) |
| `voided_by` TAG_CHECK_MISS, WRONG_TAG | to 7 | T30 `:480` RELEASE_CHECK_FAILED (stays Merged, listed) | PARTIAL |
| `voided_by` ISSUE_REOPENED, RELEASE_PULLED_BACK_TO_PRERELEASE | to 7 | none | GAP |
| `voided_by` BODY_EDITED, SCOPE_CHANGE | stays, flag `done_void` | none | GAP |
| `not_voided_by` BY_EYE_POINT_UNCHECKED | by-eye never blocks the label | Design L151 | HAVE |
| `not_voided_by` RELEASE_RETARGETED | a retargeted open row keeps tag and src | none | GAP |
| `loop` | cap null | none needed | RETIRED |

## Order for 18a (smallest additive steps)

Each step adds a row, a field or a small function. Nothing existing is edited except where stated. All depend on the transition list staying one file.

1. A row validator for `rules/transitions.json` and `engine/rules/sweep.json`/`qa.json` (strict keys and types, one-line refusal), plus its test. Home of old `gate_files_why`, `KEYS`, `validate` (Table 1 Section 4).
2. An `actor` condition on the rows that need a signer, using the existing `when: {actor: [...]}` (`transitions.mjs:19-21`); the list comes from the old `EVENT_SIGNERS` and the gate files' `signed_by_roles`, mapped to the ledger roles. No `PICKUP_REQUESTED` row: the pickup move is BUILD_ENTRY_CHECKED (plan P2-10, ruling 27-11 19:54; `tests/test_p2_pickup_06_08.py:3-4,44`).
3. A row that clears `work: escalated` (the old LOOP_RESOLVED; roles from `rulesets.py:25` `LOOP_RESOLVERS`).
4. Count QA fails as a Build round (`build.py:26` `ROUND_KINDS` plus `QA_FAILED`), and move the cap 3 and the other caps (READ 2, merge refusals 2) into the sweep or qa rules file.
5. Rows for events the old gates voided and the new list lacks: PR closed unmerged, scope change, body change on Merged and Released (flag `done_void`), identical patch, issue reopened, release pulled back.
6. A close row and a closed state (superseded, duplicate, not planned, shipped) with late facts waiting (Table 1 Section 6, close row).
7. Replay tolerance (`fold`): ruled yes (Product Manager ruling 28-11 05:49, R-list WO-M27488): `rebuild` lets an accepted event through after a rule change.
8. Optional items, ruled (Product Manager ruling 28-11 05:49, R-list WO-M27488): circuit breaker no (stays OFF; deleting it is the owner's plan item 6), cut-stuck alert (6 h) yes (alert only, never stops a cut), `waiting_on` yes, `stalled` and `done_pending_check` stay as on main (nothing new), rules version stored with each event yes.
9. Port or retire the operator commands `correct, unpin, own, release, setpr, dispose, verdict, sizereason` (`cli.py:29`).

Then `views_build.py` and `cli.py` must stop importing the old modules (Section below) before 18b.

## What 18b deletes only after 18a

Files that are old-engine only (imports counted by grep of `engine/bifrost/*.py`, `engine/tower/*.py`, `engine/tools/*.py`; tests excluded):

- `engine/xstate/core.mjs` (1411 lines), `machine.mjs` (207), `generate.mjs` (220), `worker.mjs` (26), `engine/xstate/README.md` (describes the old build).
- `engine/bifrost/xengine.py`. Its callers (`cli.py:25,281,305`, `importer.py:193,330,381`, `ledger.py:54`) go first.
- `engine/bifrost/scheduler.py` (imported only by `readapi.py`), `engine/bifrost/lint.py` (imported by `ready.py` and `ready_wiring.py`: keep `ready_hash`, `five_items_text`, `sections`, `heading_key` etc. by moving them; delete `stamp_status`, `classify_edit`, `evaluate_gate`, `_ruleset`), `engine/bifrost/rulesets.py`, `engine/bifrost/diagram.py` (and `engine/diagrams/stages.mmd`, `smoke.sh:58`), `engine/bifrost/importer.py` (imported by none in `bifrost`, NOT CHECKED in `tools/`).
- `engine/rulesets/` (8 gate files and `schema.json`), `engine/archive/rulesets-24-11`.
- Parts of files that stay: `readapi.py` holds both old code (`gate_files_why`, `GATE_REACHED`, `ticket`, `tickets`, `gates`, `stuck`, `report`, `route`, `make_server`, ...) and live code that `tower/views_build.py:32,92-94` calls (`open_readonly`, `ledger_states`, `ledger_events`, `in_memory` is used by `cli.py:280`); `ledger.py` is imported by `sweep.py`'s caller chain only through `cli.py`, `scheduler.py`, `importer.py`, `readapi.py` (check each before deleting); `common.py` keeps `view`, `Rejected` and shared names (`engine/tests/test_p2_18a_view_home.py`); `roles.py` keeps `LEDGER_ROLES` (`dume.py`, `sweep.py`) and loses the old `ROLES`, `check_signer` only after `rulesets.py` and `lint.py` are gone.
- Tests: 175 of 366 files under `engine/tests/` mention the old engine (grep of `xengine|rulesets|worker.mjs|core.mjs|scheduler|bifrost.lint|bifrost.diagram|GATE_REACHED|generate.mjs|machine.mjs`); each is either deleted with its module or ported. NOT CHECKED one by one.
- CI: `smoke.sh` (the old diagram check at `:58`, the engine suite) and `.github/workflows/bifrost-ci.yml:25-28` keep working on the new files; `npm ci` in `engine/xstate` stays (`decide.mjs` needs xstate 5.33.4).

Never delete in 18b: `engine/xstate/{decide,transitions,routes,diagram}.mjs`, `rules/transitions.json`, `engine/bifrost/{decider,engine_gate,dume}.py`, `engine/rules/*.json`.

New-side events with no old counterpart (a reader's check of `rules/transitions.json`: these 12 event kinds and the rows T12, T15, T19, T21, T22 and T23 are not named above because the old engine had no event of that name; nothing old is missing for them): BODY_CHANGED, BODY_CHANGED_IN_FLIGHT, DECISION_RECORDED, HEAD_CHANGED, MERGE_DONE_CHECK_FAILED, MERGE_QUEUED, READY_CHECK_FAILED, READY_CHECK_PASSED, RELEASE_CHECK_PASSED, REWORK_SUBMITTED, RISK_RAISED, TICKET_CREATED.
