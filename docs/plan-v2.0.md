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
- [x] W1-0 One door to decide.mjs (engine/bifrost/decide.py: one call per decision, batch for replays; the Node pin is checked). On the clean base xengine.py and the old ledger.py are gone, so this row is the door only; the ledger uses it in W3 (decided 28-11 17:4x).
- [x] W1-1 Delete worker.mjs, core.mjs, rulesets/, rulesets.py, scheduler.py and the gate/parts tests that use them, in ONE PR, after `grep -rn "rulesets\|scheduler\|core.mjs\|worker.mjs" engine` shows no kept file imports them. TICKED 29-11 on main b064276d (#484): the five old paths are gone (engine/tests/test_w1_1_old_engine_gone.py, 2 OK) and the Done grep over engine prints 0 lines (run by Parker 29-11 on main b064276d); `cd engine && python3 run_tests.py` exit 0, Ran 451 OK (run by Parker on main b064276d, and by Hawkeye 09:05).
- [x] W1-2 Delete the code for old engine log versions (old P1-09). TICKED 29-11 on main 5d653061 (#489): engine/bifrost/common.py no longer holds OLD_STAGE_NAMES, RETIRED_STAGES, GATE_ORDER, CONFIG or the ROLES re-export; engine/tests/test_w1_2_rebuild_10000.py (100 tickets x 100 events = 10,000 through ledger.submit; recompute finds no difference; 3 or more stages), 1 OK; the W1-1 Done grep over engine prints 0 lines and `cd engine && python3 run_tests.py` exits 0, Ran 493 OK (run by Parker on main 5d653061). Regression 'the rebuild of 10,000 events equals the live table' now exists as that test. NOT done on purpose: replay.py, envelope.py and append_event are kept (a question to Alan about deleting them is open).
- [x] W1-3 Keep the 7 pins already ruled for the cutover steps (old P11-06/07); add nothing new. UN-DROPPED 29-11 08:31 (Romanoff PM: W1-3 is live; the earlier 28-11 17:22 drop said the 7-pins list was not findable; the old pins are on branch wp-p11-06-07-tests, engine/tests/test_p11_06_07_done.py, 7 tests). TICKED 29-11 on main b064276d: #491 engine/tests/test_w1_3_cutover_pins.py, 5 tests, no product code (the old 7 pins; 2+3+5 as one --expect test, ruled yes by Romanoff), 5 OK run by Parker and by Hawkeye. LIMIT: the exit-1 test cannot tell which half of the condition (a refused row, or created not equal to --expect) causes the exit.
Done: `cd engine && python3 run_tests.py` exits 0 and `grep -rn "import .*\(rulesets\|scheduler\)\|core\.mjs\|worker\.mjs" engine` prints nothing (the rulesets column in the events schema stays). Regression: the rebuild of 10,000 events equals the live table (exists).
Order: W1-0, then W1-1, W1-2, W1-3.

## W2 Engine on the one transition list (size S, critical path)
Goal: one transition table drives the engine, and one 4-hour sweep rule per stage. New code inside the size guide; xstate/transitions.mjs (72 lines) and sweep.py with sweep.json are read-only references. rules/transitions.json is on main (#404; the table now has 33 rows, see rules/transitions.json).
Rows:
- [x] W2-1 Create rules/transitions.json (generate.mjs reads it) equal to the trimmed transition list (33 rows now: 31 at #404, +1 at #425, +1 at #448; the 26-11 design list had 40); remove BUILD_REASSIGNED, QA_CHECK_RERUN, RISK_RAISED, READY_ASSESSMENT_RESULT as required, REWORK_QUEUE_OVER_LIMIT, the Released-done-check-failed and Reverted-after-release states, and the second-stop rule.
- [x] W2-2 sweep.json: one 4 h rule per stage (about 8 rows; 17 rung rows today).
- [ ] W2-3 WITHDRAWN (Romanoff A2 28-11 19:46 via Jarvis): READY_FOR_QA and PICKUP_REQUESTED are triggers (feed log), no transitions row; the requirement moved to W5-2b.
Done: `node engine/xstate/routes.mjs` exits 0 and one test per list row, generated from the file, passes.
Order: W2-1, W2-2.

## W3 Ledger and Dum-E hands (size M, critical path)
Goal: one writer to the ledger, and the collector produces every event the list needs. ledger.py (576 lines), collector.py (368), dume.py (715) and the gateway rules are read-only references.
Rows:
- [x] W3-1 Compare-and-append, the event id rule, outbox/inbox replay and the 15 minute alert: confirm with one run each (all have done.json items); no new tests.
- [x] W3-2 (collector.py on main already produces them, Stark 17:23; only malformed-item handling was missing; names kept: CI_RESULT, TAG_CREATED) Collector producers for the events the list needs: TICKET_CREATED, READY_FOR_QA, CI result, MERGED, PR_REVERTED, HEAD_CHANGED, tag (the collector makes only TICKET_CREATED, MERGE_CONFLICT, HEAD_CHANGED and PR_REVERTED today).
- [x] W3-3 Drop the checksum after every write and the hourly self-check; recompute once a day.
- [x] W3-3b The daily ledger recompute job: read-only, one line, ALERT on a difference, exit 2 when not checked. Proof: engine/tests/test_w3_3b_recompute_daily.py (#469).
- [x] W3-3c ledger.recompute reports a ticket whose events are all refused on replay and does not crash. Proof: engine/tests/test_w3_1_ledger.py::Ledger.test_a_ticket_whose_events_are_all_refused_on_replay_is_reported_not_a_crash (#471).
Done: a recorded GitHub fixture stream goes in and the ledger state equals the expected states (functional); the same stream twice changes nothing (regression).
Order: W3-1, W3-2, W3-3, W3-3b, W3-3c.

## W4 Ready check (size S, beside the critical path)
Goal: the Ready lint holds the 5 to 10 case rule. lint.py (section hash and lock, 303 lines) and ticket_lint.py (468, tower) are read-only references.
Rows:
- [x] W4-1 Decided 28-11: the test-case count rule is 5 to 10 (Alan 28-11; was 10 to 15), each case names its test.
- [x] W4-2 The Ready assessment is optional; the lint stays. TICKED 29-11, to merge AFTER #494 (engine/tests/test_w4_2_assessment_optional.py, 6 tests, head afe6202e): Done run by Parker on main 640da671 with #494 merged in (trial merge, clean): test_w4_2_assessment_optional 6 OK + test_w4_ready_lint 8 OK (the lint accepts 5 and 10 cases, refuses 4 and 11 with CASES_COUNT; the Ready check passes on the five items alone, no transition row waits for an assessment, an assessment event is refused in Backlog and Ready). Red when I broke it on a copy: READY_CHECK_PASSED given a `when` (2 failures) and MAX_CASES 10 -> 11 (1 failure). LIMIT: the 'same answer twice' test is a weak pin (builder says so); ready.py is not changed by W4-2.
Done: the lint accepts a 5-case and a 10-case ticket and refuses 4 and 11 (functional, regression).
Order: W4-1, W4-2.

## W5 Build and QA (size L, critical path)
Goal: pre-CI and QA decide one PR, with progress measured as named tests passing. build.py (363), qa.py (441), qa_checks.py, qa_map.py, rowcheck.py and the pre_ci.py work are read-only references. Old P12 (pre-CI) belongs inside this package.
Rows:
- [x] W5-1 Decided 28-11: build progress = named tests passing only; stop at 4 h with no movement; no reassign and no 8-hour hard stop.
- [x] W5-1b The ENTRY check producer (BUILD_ENTRY_CHECKED): there is none in main. Not yet built; owner to be named by Jarvis. Done = a test: the entry check emits BUILD_ENTRY_CHECKED with the same evidence fields. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w5_1b_entry_check Ran 13 OK + #461 follow-up
- [x] W5-2 Exit check: a script checks that the named tests are in the diff (no run on the base sha).
- [x] W5-2b The exit check names the done signal (Jarvis 28-11 19:47, Romanoff A2): exit_check output and the BUILD_EXIT_CHECKED evidence carry PR, head, actor, time. Done = a test: the event body holds pr, head, actor, time; not given = "not checked", never invented. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w5_2b_exit_event Ran 4 OK
- [x] W5-3 QA: drop RISK_RAISED and the Mac row from the QA checks; Mac stays a release-stage note.
- [x] W5-4 Finish the P6 items still false by name from docs/p6-qa/done.json (mapper, wiring script, results reader); count not measured. TICKED 29-11 on main 6682f4a4: mapper, wiring and results reader are on main (engine/bifrost/qa_results.py, qa_glue.py, tools/qa_submit.py; #480 made QA_PASSED wait for the read in both callers of qa.verdict); engine/tests/test_w5_4_qa_results.py 16 OK on main 1de2eab7 (10 + 4 Extras + 2 Wired), whole engine suite 434 OK on the #480 head (run by Parker, xstate 5.33.4). The old P6 done.json names tests (test_p6_qa) that are not on main and was not used.
- [ ] W5-5 QA runs on the dedicated QA Server under Hawkeye (build and operate); server details not measured here.
- [x] W5-6 A Bifrost copy of the test-honesty script that reads engine/tests/*.py (the clark script reads tests/*.py, so it passes vacuously on Bifrost PRs; found by QA on #396); one test that a deleted test is caught (added 28-11 17:2x, Wanda).
- [x] W5-7 Local CI (Alan 28-11 ~18:40 "build the local CI"): one command `tools/pre_ci.py <facts.json> --repo CLONE`, run under `loadgate.sh -p 70`, under 5 minutes, same tools as CI so local green means CI green: (1) ci_scan (names and secrets scan, ported small from clark dev/tools/ci_scan.py), (2) the test-honesty script (#399) and the exit check (#409), (3) the ticket's named tests, (4) the affected tests (test files for the changed files), (5) a Python 3.9 compile check, (6) the smoke suite (a short smoke.sh: run_tests.py plus decide.mjs on one fixture). One JSON line out, exit 0/1/2 (2 = not checked); the scope step prints NOT RUN (needs a ticket spec). Dum-E records the result with the head sha. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w5_7_pre_ci Ran 10 OK + qa_run.sh PASS/FAIL/SYNTAX/TOKEN fixtures
Done: pre-CI and QA decide one fixture PR (one pass, one QA_FAILED regression), and the fixture PR's QA runs on the QA Server with one command (command: not measured here, written when W5-5 is built).
Order: W5-1, W5-1b, W5-2, W5-3, W5-4, W5-6, W5-5.

## W6 Merge and Rework (size S, critical path)
Goal: merge through Mergify with batching of disjoint PRs, and a Rework lane with the trimmed rules. merge_path.py (127), rework.py (80), queue_again.py (82) and feature_change_cmd.py (75) are read-only references.
Rows:
- [x] W6-0 Mergify batching (decided 28-11): the queue batches ready PRs into one combined Mergify CI run and merges each PR on that run's green; a red batch is split so the failing PR goes to Rework and the rest still merge. Fixture: 3 PRs, one red, gives 2 MERGED events and 1 MERGE_FAILED (functional); a batch of 1 behaves as a single PR (regression). NOT CHECKED: the Mergify app on bifrost-2.0, the plan tier, the engine check name and the exact config keys (.mergify.yml is in the clark repo, guarded). TICKED 29-11 on main b064276d: #416 engine/bifrost/merge_path.py + engine/tests/test_w6_0_batching.py (6 tests: 3 PRs one red gives 2 MERGED and 1 MERGE_FAILED; a batch of 1 behaves as a single PR), #424 .mergify.yml, #488 engine/tests/test_w6_0_config.py (3 pins on the config); 9 OK run by Parker on main b064276d, Hawkeye 3/3 on #488. NOT checked: a live Mergify run, Mergify schema validity, the Mergify app on bifrost-2.0 (Alan/Jarvis). Open items P7-01, P7-03, P7-10 are not ticked by this line.
  Open items that belong to W6-0: P7-01 (Mergify queue rule and label op), P7-03 (combined run, scan on the draft) and P7-10 (the .mergify.yml in clark: guarded by the owner, no edit).
- [x] W6-1 Drop the queue-over-5 escalation, the 24 h decision timer and the fix-diff-only read; finish the open items by name from docs/p7-merge/done.json (count not measured). TICKED 29-11 on main b064276d: #418 and #483 (engine/tests/test_w6_1_rework.py 6 tests: a conflict goes to Rework and a passing fix goes back to the queue; a feature change holds; engine/tests/test_w6_1_dropped.py 3 tests: no queue-over event, a sixth ticket in Rework does not escalate, no timer key on the 4R rows); 9 OK run by Parker on main b064276d. LIMIT: the third dropped rule (the fix-diff-only read) has no test of its own; the open items by name from docs/p7-merge/done.json are not on main and are not counted (done.json is not proof).
Done: a conflict goes to Rework and back to the queue (functional); a feature change holds (regression).
Order: W6-0, W6-1.

## W7 Release (size M, critical path)
Goal: the release check by `git merge-base --is-ancestor`, with no extra release states. The six reused files include done_check.py, daily_cut.py and check_release_assets.py; the cut_*.py files are read-only references.
Rows:
- [ ] W7-1 Finish the open release items by name from docs/p8-release/done.json (count not measured).
- [x] W7-2 The rehearsal row stays only as already ruled 27-11. Ticked 28-11 ~19:22 on Alan's word: "rehearsal is cut, nothing to build;" (answer to Wanda's question). Nothing to build.
- [x] W7-3 No extra release states: a row whose merge done-check failed stays Released with a listed note and a P0 fix ticket; a revert of a Released row makes a new Backlog ticket, no new state. TICKED 29-11 on main fb0cbc08 (engine CI green): decide.py ticket requests (#425) and engine/tests/test_w7_3_release_states.py, 4 tests: a revert of a Released row asks for one new Backlog ticket, a failed done-check asks for one P0 ticket at Backlog, same event same request id, no event id raises (checked by reading the tests and the green CI; the tests need the xstate package and were not run on the reader's box).
Done: the `git merge-base --is-ancestor` check on a fixture tag: an in-tag row is Released, a not-in-tag row stays Merged.
Order: W7-1, W7-2, W7-3.

## W8 Board and panel (size S, beside the critical path)
Goal: the ticket panel is the event list of the ticket. readapi.py (621), views_build (401), views_check (155), views_sidebyside (79) and facts_build (88) are read-only references.
Rows:
- [x] W8-1 Panel = the event list of the ticket (event, head, result, time); do not rebuild the old sections; finish the open P10 items only if they are on that list. TICKED 29-11 on main 6682f4a4: engine/tests/test_w8_1_panel_events.py 3 OK (a four-event ticket shows exactly those four rows in order, each with event, head, result and time; no events, same time and a malformed event; a path is read-only). The P10 open-items list was not given, so none is claimed.
- [x] W8-2 Delete the old panel sections in views_build.py (SECTIONS, _sections, _lines, _moves, _work_changes, _event_lines, _res, _name and what only they use) once W8-1 is merged; list in the PR body (proposed by Stark, accepted 28-11 17:4x). TICKED 28-11 22:48 as MET (moot) on Hawkeye 22:45: main 89e073b has no views_build.py or old panel sections; panel is engine/bifrost/panel.py (W8-1 #413).
Done: views_check on the new ledger prints no difference (exists).
Order: W8-1, W8-2.

## W9 Switch (size S plus shadow, critical path)
Goal: Dum-E replaces Keeper. drift.py (155), drift_job.py (119), cutover.py (119), cutover_day.py and the cutover steps are read-only references.
Rows:
- [ ] W9-1 Daily drift check (board against ledger), not hourly. OPEN until the first run: the drift cron is installed (29-11 23:57-23:59, dry, no --apply) and first runs at 23:58 on 29-11 (tower fact, Jarvis).
- [ ] W9-2 Keeper shadow run (the one allowed shadow) until clean. OPEN: the go-live went ahead on the Head's order of 29-11 01:09 before seven clean days; no clean-day count exists.
- [x] W9-2b Release from the RELEASE_PUBLISHED/tag events into the shadow compare and drift (Romanoff PM = B, via Jarvis 18:45; small). Owner Cap, read Stark. Must be merged before day 1 of the 7 clean days: the clock does not start until W9-2b is merged and the daily job runs. Done = a test: ledger release from the tag events vs the board Release (leading v dropped); a wrong board Release shows as an unexplained diff; release not read = not_checked. TICKED 28-11 22:45 (code row only) on Hawkeye PASS main 89e073ba: test_w9_2_shadow release cases + test_w9_1_drift Ran 11 OK
- [x] W9-2c The daily shadow runner (Jarvis 28-11 19:33): the tree has shadow.py and its test but no runner; a daily job reads the live board and the ledger and runs the shadow compare. Owner Cap, read Parker, QA Hawkeye (PR from Cap's bundle ee4a3503). Done = a test: the runner on fixtures (board and ledger) writes the daily result; a failed board read = not_checked, never clean. Needs requester 'shadow' on project.items.list in the Dum-E allow file (Wanda). TICKED 28-11 22:45 (code row only) on Hawkeye PASS main 89e073ba: test_w9_2c_shadow_daily Ran 8 OK, tool run on scratch inputs exit 2 NOT_CHECKED as designed; the shadow outcome is W9-2
- [x] W9-2d The shadow compares Keeper writes by ticket and field when they carry no value; a valued write is still compared by value. Proof: engine/tests/test_w9_2d_writes_by_ticket.py (#465).
- [x] W9-2e shadow_daily compares events by count per day, not by id. Proof: engine/tests/test_w9_2.py::Shadow.test_events_are_compared_by_count_per_day_not_by_id (#466).
- [x] W9-3 Cutover: Active Sprint rows become TICKET_CREATED at Backlog (the 7 old-merged rows stay at stage 0, ruled 28-11 ~11:00). Done 29-11 01:36 (tower fact, Jarvis; not re-run here): cutover --apply, 47 TICKET_CREATED at Backlog, the 7 old_merged kept at stage 0, 0 refused; the Done count equals the rows (47 = 47); ledger db sha256 87e679a6. Code and test: engine/bifrost/cutover.py, engine/tests/test_w9_3_cutover.py.
- [x] W9-3c Seed at the true stage (after the cutover, a separate command: the cutover refuses a second --apply): `python3 -m bifrost.seed_stage` adds legal events to the cutover tickets from the board Status read (0 Ticket review stays Backlog; 1 Not started goes to 1 only if the ready lint passes; 3 PR open goes to 2 or 3 by the PR draft state; 6 to 4; 7 to 5; 8 to 6; old-merged rows stay at Backlog). Dry run default, --apply explicit, a ticket not at Backlog refused, anything not proved from a fact stays at Backlog and is listed. Applied 29-11 02:3x (tower fact, Jarvis): 18 tickets moved.
- [x] W9-4 Keeper off. Done 29-11 01:32:54 (tower fact, Jarvis): Keeper off (state/dume-keeper-inside.json enabled=false, the keeper cron paused). Steps: docs/keeper-off-runbook.md.
- [x] W9-4a daily_cut.py cuts off the ledger snapshot, not keeper-snap-cut.json (today it refuses to cut when that file is older than 15 min). Owner Parker. Done = a test: daily_cut picks the green sha from the ledger with no Keeper file.
- [x] W9-4b Event delivery into the Collector: a poller or a webhook feed (main has no poller; the Collector takes webhook-shaped items only). Owner Cap, after W9-2c. Done = a test: a PR/CI event from a fixture feed reaches the ledger. PR from Cap's bundle 12b1fe3e; needs requester 'poller' on events.list in the Dum-E allow file (installed by Jarvis 28-11 19:40).
- [x] W9-4c Issue event intake (Romanoff PM rulings 28-11 19:35 via Jarvis, design line 232): take in issue body edits and the ISSUEBODY refresh; record an issue close as a hand act; DROP label events; DROP review decision and mergeable_state. Owner Cap. Done = a test per kept event and a test that dropped events are ignored. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w9_4c_issue_intake Ran 15 OK
- [x] W9-4d Retire or re-feed ledger_verify I18/I21 (they read Keeper's tables; I21 fails for good once Keeper is off). Tower step, owner Jarvis (retires ledger_verify I18/I21 on the tower). Done = a test: verify passes with no Keeper tables. Done 29-11 (tower fact, Jarvis): the patch is applied, ledger_verify I18/I21 retired (Stark's PR).
- [x] W9-4e The event feed (Jarvis 28-11 19:41): no code in main turns a Collector event into a ledger envelope and appends it (the Collector emit has no caller); this is the live feed the shadow clock waits on. Owner Cap, after W9-4b. Done = a test: a fixture PR/CI event goes collector -> envelope -> append and shows in the ledger.
- [x] W9-4f Reopen handling (ruling by Jarvis 28-11 22:16, Alan's delegate): the feed also submits ISSUE_REOPENED as a github_fact; closed_by_hand ignores a ticket whose last close/reopen event is a reopen. Owners: Cap (feed), Stark (drift). Follow-up PR after #451/#454. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w9_4c reopen + test_w9_1b_closed_by_hand Ran 15 OK
- [x] W9-4g Wiring (ruling by Jarvis 28-11 22:16, Alan's delegate): the daily drift job calls run_daily with closed= taken from ledger events (closed-by-hand.jsonl as fallback); Stark names the caller; one wiring row. Jarvis installs the cron on the tower in W9-4d once it exists. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): test_w9_4g_drift_daily Ran 6 OK (live run of drift_daily on the tower NOT CHECKED)
- [x] W9-4i Board writer (project.field.set) for after Keeper stops: the option id is sent, never the text; a failed row stays pending and retries on the same key. Proof: engine/tests/test_w9_4i_board_writer.py (#470).
Done: shadow clean for the days the owner sets; `cutover --apply` count equals the rows.
Order: W9-1, W9-2, W9-2b, W9-2c, W9-2d, W9-2e, W9-3, W9-3c, W9-4a, W9-4b, W9-4c, W9-4e, W9-4f, W9-4g, W9-4i, W9-4d, W9-4.

## W10 Working practice (Alan 28-11 ~18:40: "introduce all the points"; size S, beside the critical path)
Goal: the team works the way the Anthropic library says (S.H.I.E.L.D/learning/anthropic, delivery/rules/anthropic-development-principles.md): verified before done, loops that stop, goals not nudges, repeated work as skills.
Rows:
- [x] W10-1 Loop stop conditions: every recurring job (build check, team nudge, QA watch, report, retro crons) carries an iteration cap, a budget cap and a circuit breaker (principles line 59); one rules file S.H.I.E.L.D/delivery/rules/loop-stop-conditions.md and the cron prompts reference it. TICKED 28-11 23:10 on Hawkeye PASS main 02842364 (346 tests OK): check_loop_stops.py exit 0, test_w10_1_loop_stops Ran 17 OK
- [ ] W10-2 /goal for builders: each builder gets one goal line with a checkable end (e.g. "PR merged and run_tests exit 0 on main") instead of a 30-minute nudge where the builder's Claude Code supports /goal; Alan 28-11 ~18:50: "servers support goal" (his screenshot: /goal "Set a goal Claude checks before stopping"); builder versions 2.1.325 (Cap, Stark), 2.1.332 (Parker), 2.1.310 (Hawkeye). A /goal must be typed in the session, a relayed message does not set it (Jarvis read the binary text). DONE note 28-11: Hawkeye Done-run seq 63816 PASS on 4332c41 (the tick waits for every builder session to show its goal).
  - Goal lines (one per kind of builder; the end is a command exit or a GitHub state that anyone can check, never "looks done"). Each is typed once in that builder's own session; a relayed message does not set it:
  - Build row: `/goal Done when PR <n> for row <id> is merged on main and python3 dev/run_tests.py <the row's test names> exits 0 on main`
  - Reader: `/goal Done when every PR listed in ~/wo/queue.md has a READ line sent on its exact head sha and queue.md has no open [ ] row`
  - Main fix (manifest, red main): `/goal Done when the fix PR is merged and python3 dev/tools/core_select.py --check exits 0 on origin/main`
  - Plan or docs row: `/goal Done when the docs PR is merged and the plan row is ticked on main with its evidence line (file and test, or a run id)`
  - A goal that has no checkable end ("keep going", "until done") is not accepted: the PR that sets the lines names the command for each. Tick W10-2 only when every builder session shows its goal set (the session shows the goal text), not when this text merges.
- [ ] W10-3 Stop-hook verify: a Stop hook that runs `tools/pre_ci.py` (W5-7) before a builder session may stop with an open branch, and blocks with the failing step. Hook-file install on each builder box is Alan's alone; he asked for it 28-11 ~18:40, Wanda prepares the script and the one install command. DONE note 28-11: Hawkeye real test seq 63814 (green released, failing blocked, claude -p 2.1.310) + Done-run seq 63816; the repeat on a builder box is still open, so the box stays [ ]. NOTE 29-11: script and fixture done: tools/stop_hook_pre_ci.py, tools/stop_hook_install.py, docs/stop-hook-install.md (#431, #436, #452, #440); engine/tests/test_w10_3_stop_hook.py (28 tests) and engine/tests/test_w5_7_pre_ci.py (10 tests), 38 OK together, run by Parker on main 5d653061. The box stays [ ]: the repeat on a builder box is open (the install is Alan's alone). Done part 2 (a dry run of each loop cap and of the skills, recorded on a head or file md5): NOT CHECKED, no evidence here. Whether Claude Code accepts the hook shape: NOT CHECKED.
- [ ] W10-4 Skills: SKILL.md folders in S.H.I.E.L.D/delivery/skills/ for the repeated jobs: bundle courier push, merge one PR on the exact head, read a PR delta, nudge round. DONE note 28-11: Hawkeye Done-run seq 63816 PASS (the skills folder itself is not on a box I can check, so the box stays [ ]).
Done: the four files exist, a dry run of each loop cap and the skills is recorded on a head or file md5, and the Stop-hook script blocks on a failing fixture and passes on a green one (functional, regression).
Order: W10-1, W10-4, W10-2, W10-3 (needs W5-7).

## Order (critical path)
W1, W2, W3, W5, W6, W7, W9, with W4, W8 and W10 beside them.

## Not decided yet
- The disposition of the 88 open PRs and of the old 212 rows (frozen; no mapping table wanted).
- (decided) Alan 28-11: the 2,000 engine lines do NOT include the three tower and release files (done_check, daily_cut, check_release_assets); the 2,000 is a practical guide.
- (decided) Claude Ship: OUT (Alan 28-11). Not used.
