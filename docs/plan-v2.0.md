# Bifrost 2.0 Implementation Plan v2.0

**Status: APPROVED by Alan 28-11-2026; supersedes v1 (implementation-plan-v1-27-11.md, 212 items P0-P12), which is kept for history.** Built to "Bifrost 2.0 Framework Design v2.0.md" (this folder); the design wins where this plan differs.

**Legend.** Every plan row is exactly one line: `- [ ] W<package>-<n> text`. IDs are stable and unique. A row is ticked `[x]` only when its package's Done command has run and its output is recorded on a head sha. Nothing is ticked in this file at approval: every row is `- [ ]`. No done or passes counts are stated here; where a count is unknown it reads "not measured".

## Rules for every row
- TEST RULE: one functional test per done-list box, plus the destructive and regression cases that matter for that row (a bad input, a kill mid-write, a bug already seen). No pin tables, no mutant, survivor or zombie tests. QA is not cut. A row's done line is one command and its output on a head sha.
- A row either deletes old code or adds new code. A row never keeps old code alive "for later".
- Reuse ONLY six files: engine/bifrost/db.py, engine/bifrost/replay.py, engine/bifrost/envelope.py, engine/tower/done_check.py, engine/tower/daily_cut.py, engine/release/check_release_assets.py. Everything else is rewritten small or dropped; old files named in a package are read-only references, not reused.
- Size is a practical guide, not a hard ceiling: engine about 2,000 lines; tests target about 1,500 to 1,800 lines (estimate). Today (measured 28-11 16:33 on main 188d2828): engine/bifrost 8,916 lines in 48 files; engine/xstate 1,994 lines in 8 files; engine/tests 69,810 lines in 471 files.
- QA runs on the dedicated QA Server under Hawkeye (QA Lead), for building Bifrost and for operating it. Server details: not measured here.
- Readers and builders are not re-assigned in this plan; people are owned elsewhere.

## W1 Delete the old machine (size M, critical path)
Goal: one engine in the repo. Today ledger.py line 55 builds XEngine, which starts worker.mjs, so the ledger must move onto the decide.mjs path FIRST, and only then is the old machine deleted. Features the old machine kept alive (circuit breaker, LOOP_RESOLVED, void rows, close reasons, fold tolerance, stall chase, snapshot fields, return grace) are not in the v2.0 design and get no rows.
Rows:
- [ ] W1-0 Move the ledger onto the decide.mjs path (xengine.py and ledger.py line 55 call `node decide.mjs`, not worker.mjs); this row comes before every delete row.
- [ ] W1-1 Delete worker.mjs, core.mjs, rulesets/, rulesets.py, scheduler.py and the gate/parts tests that use them, in ONE PR, after `grep -rn "rulesets\|scheduler\|core.mjs\|worker.mjs" engine` shows no kept file imports them.
- [ ] W1-2 Delete the code for old engine log versions (old P1-09).
- [ ] W1-3 Keep the 7 pins already ruled for the cutover steps (old P11-06/07); add nothing new.
Done: `cd engine && python3 run_tests.py` exits 0 and the grep above prints nothing. Regression: the rebuild of 10,000 events equals the live table (exists).
Order: W1-0, then W1-1, W1-2, W1-3.

## W2 Engine on the one transition list (size S, critical path)
Goal: one transition table drives the engine, and one 4-hour sweep rule per stage. New code inside the size guide; xstate/transitions.mjs (72 lines) and sweep.py with sweep.json are read-only references. engine/rules/transitions.json is not in the tree on main 352a8fe8 (only qa.json and sweep.json), so it is created here.
Rows:
- [ ] W2-1 Create rules/transitions.json (generate.mjs reads it) equal to the trimmed transition list (27 rows; the 26-11 design list had 40); remove BUILD_REASSIGNED, QA_CHECK_RERUN, RISK_RAISED, READY_ASSESSMENT_RESULT as required, REWORK_QUEUE_OVER_LIMIT, the Released-done-check-failed and Reverted-after-release states, and the second-stop rule.
- [ ] W2-2 sweep.json: one 4 h rule per stage (about 8 rows; 17 rung rows today).
Done: `node engine/xstate/routes.mjs` exits 0 and one test per list row, generated from the file, passes.
Order: W2-1, W2-2.

## W3 Ledger and Dum-E hands (size M, critical path)
Goal: one writer to the ledger, and the collector produces every event the list needs. ledger.py (576 lines), collector.py (368), dume.py (715) and the gateway rules are read-only references.
Rows:
- [ ] W3-1 Compare-and-append, the event id rule, outbox/inbox replay and the 15 minute alert: confirm with one run each (all have done.json items); no new tests.
- [ ] W3-2 (collector.py on main already produces them, Stark 17:23; only malformed-item handling was missing; names kept: CI_RESULT, TAG_CREATED) Collector producers for the events the list needs: TICKET_CREATED, READY_FOR_QA, CI result, MERGED, PR_REVERTED, HEAD_CHANGED, tag (the collector makes only TICKET_CREATED, MERGE_CONFLICT, HEAD_CHANGED and PR_REVERTED today).
- [ ] W3-3 Drop the checksum after every write and the hourly self-check; recompute once a day.
Done: a recorded GitHub fixture stream goes in and the ledger state equals the expected states (functional); the same stream twice changes nothing (regression).
Order: W3-1, W3-2, W3-3.

## W4 Ready check (size S, beside the critical path)
Goal: the Ready lint holds the 5 to 10 case rule. lint.py (section hash and lock, 303 lines) and ticket_lint.py (468, tower) are read-only references.
Rows:
- [ ] W4-1 Decided 28-11: the test-case count rule is 5 to 10 (Alan 28-11; was 10 to 15), each case names its test.
- [ ] W4-2 The Ready assessment is optional; the lint stays.
Done: the lint accepts a 5-case and a 10-case ticket and refuses 4 and 11 (functional, regression).
Order: W4-1, W4-2.

## W5 Build and QA (size L, critical path)
Goal: pre-CI and QA decide one PR, with progress measured as named tests passing. build.py (363), qa.py (441), qa_checks.py, qa_map.py, rowcheck.py and the pre_ci.py work are read-only references. Old P12 (pre-CI) belongs inside this package.
Rows:
- [ ] W5-1 Decided 28-11: build progress = named tests passing only; stop at 4 h with no movement; no reassign and no 8-hour hard stop.
- [ ] W5-2 Exit check: a script checks that the named tests are in the diff (no run on the base sha).
- [ ] W5-3 QA: drop RISK_RAISED and the Mac row from the QA checks; Mac stays a release-stage note.
- [ ] W5-4 Finish the P6 items still false by name from docs/p6-qa/done.json (mapper, wiring script, results reader); count not measured.
- [ ] W5-5 QA runs on the dedicated QA Server under Hawkeye (build and operate); server details not measured here.
- [ ] W5-6 A Bifrost copy of the test-honesty script that reads engine/tests/*.py (the clark script reads tests/*.py, so it passes vacuously on Bifrost PRs; found by QA on #396); one test that a deleted test is caught (added 28-11 17:2x, Wanda).
Done: pre-CI and QA decide one fixture PR (one pass, one QA_FAILED regression), and the fixture PR's QA runs on the QA Server with one command (command: not measured here, written when W5-5 is built).
Order: W5-1, W5-2, W5-3, W5-4, W5-6, W5-5.

## W6 Merge and Rework (size S, critical path)
Goal: merge through Mergify with batching of disjoint PRs, and a Rework lane with the trimmed rules. merge_path.py (127), rework.py (80), queue_again.py (82) and feature_change_cmd.py (75) are read-only references.
Rows:
- [ ] W6-0 Mergify batching (decided 28-11): the queue batches ready PRs into one combined Mergify CI run and merges each PR on that run's green; a red batch is split so the failing PR goes to Rework and the rest still merge. Fixture: 3 PRs, one red, gives 2 MERGED events and 1 MERGE_FAILED (functional); a batch of 1 behaves as a single PR (regression). NOT CHECKED: the Mergify app on bifrost-2.0, the plan tier, the engine check name and the exact config keys (.mergify.yml is in the clark repo, guarded).
- [ ] W6-1 Drop the queue-over-5 escalation, the 24 h decision timer and the fix-diff-only read; finish the open items by name from docs/p7-merge/done.json (count not measured).
Done: a conflict goes to Rework and back to the queue (functional); a feature change holds (regression).
Order: W6-0, W6-1.

## W7 Release (size M, critical path)
Goal: the release check by `git merge-base --is-ancestor`, with no extra release states. The six reused files include done_check.py, daily_cut.py and check_release_assets.py; the cut_*.py files are read-only references.
Rows:
- [ ] W7-1 Finish the open release items by name from docs/p8-release/done.json (count not measured).
- [ ] W7-2 The rehearsal row stays only as already ruled 27-11.
- [ ] W7-3 No extra release states: a row whose merge done-check failed stays Released with a listed note and a P0 fix ticket; a revert of a Released row makes a new Backlog ticket, no new state.
Done: the `git merge-base --is-ancestor` check on a fixture tag: an in-tag row is Released, a not-in-tag row stays Merged.
Order: W7-1, W7-2, W7-3.

## W8 Board and panel (size S, beside the critical path)
Goal: the ticket panel is the event list of the ticket. readapi.py (621), views_build (401), views_check (155), views_sidebyside (79) and facts_build (88) are read-only references.
Rows:
- [ ] W8-1 Panel = the event list of the ticket (event, head, result, time); do not rebuild the old sections; finish the open P10 items only if they are on that list.
Done: views_check on the new ledger prints no difference (exists).
Order: W8-1.

## W9 Switch (size S plus shadow, critical path)
Goal: Dum-E replaces Keeper. drift.py (155), drift_job.py (119), cutover.py (119), cutover_day.py and the cutover steps are read-only references.
Rows:
- [ ] W9-1 Daily drift check (board against ledger), not hourly.
- [ ] W9-2 Keeper shadow run (the one allowed shadow) until clean.
- [ ] W9-3 Cutover: Active Sprint rows become TICKET_CREATED at Backlog (the 7 old-merged rows stay at stage 0, ruled 28-11 ~11:00).
- [ ] W9-4 Keeper off.
Done: shadow clean for the days the owner sets; `cutover --apply` count equals the rows.
Order: W9-1, W9-2, W9-3, W9-4.

## Order (critical path)
W1, W2, W3, W5, W6, W7, W9, with W4 and W8 beside them.

## Not decided yet
- The disposition of the 88 open PRs and of the old 212 rows (frozen; no mapping table wanted).
- (decided) Alan 28-11: the 2,000 engine lines do NOT include the three tower and release files (done_check, daily_cut, check_release_assets); the 2,000 is a practical guide.
- (decided) Claude Ship: OUT (Alan 28-11). Not used.
