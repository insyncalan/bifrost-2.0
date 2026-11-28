# Bifrost 2.0: implementation plan

**Legend (tick list, 27-11).** Every activity is one tick item: `- [ ] ID text`. IDs are unique in this file: `P<phase>-<nn>`, numbered in order inside each phase (`P0-03`, `P12-14`). Items lead with Reused, then New (what is built), then the Done boxes. A Done box keeps its number from the Done list and, where one exists, its id in `docs/<phase>/done.json` (`Done 3 (done.json D3)`). `[x]` only where that done.json item has `passes: true` on main (checked 27-11); all other items, including every Reused and New item, stay `[ ]` until a done.json item or a read covers them. Phases with no done.json item for a Done box (P9a, P9b, P11) are all `[ ]`; P4 has docs/p4-lint/done.json (D1-D3 on main), so its three Done boxes follow it. Slice files (p1-wire, p3-clock, p5-wire, p6-checks, p6-wire, p9a-*, p9b-seed-in-work, p10-entry-owner) are not mapped here.

**Revised 26-11-2026 to match the approved design; team split 26-11 ~23:40 (Alan)** (docs/Bifrost 2.0 Framework Design.md, approved by Alan 26-11; the design wins where this plan differs).
Change summary:
1. Pre-CI (`dev/tools/pre_ci.py`) is the Build verify step and the Build exit gate; CI no longer runs at Build exit. New phase P12 builds pre-CI and reshapes clark CI (named + affected tests per push, full suite once in the Mergify run, newest Python + 3.9 compile check, nightly in its own group, flaky-twice quarantine).
2. XState 5.33.4 runs as a script per decision (`node decide.mjs`, batch mode for replays), no worker; one pinned Node version on every box (new P0 task); Bifrost gets its own CI workflow; code for old engine log versions is deleted.
3. QA: the reader never reruns green tests, paperwork findings are notes, delta read on new commits, no read for a computed merge of main; results carry run id and finish time, newest per head wins; by-eye = fresh agent screenshots at 1400 and 900, no Argos.
4. Release: cuts at 12:00 and 00:00 Dubai only if at least 5 user-visible merges ("cut now" for hotfixes), on the newest sha green in a Mergify run; no Tests on push to main, no second release suite, no rehearsal of the live cutover, no engine shadow run (one exception: the release-cut rehearsal of P8 D8 with a non-v tag `rehearsal-<n>`, never published, ruled 27-11 and relayed by the head 19:41 and 19:55; it writes a real `rehearsal-<n>` ref and a real draft release, only publish is blocked, and the builder ticks no done.json item); signing deferred. P7 owner: Thor and Vision (backup Jarvis).
5. Dum-E collector and drift work (P9a, P9b): hold LIFTED by Alan 26-11 23:44 ("build and fix switch from keeper asap"). Until P9a is wired, P5, P6, P8 and P10 are tested against recorded GitHub fixtures.

26-11-2026 Dubai. Sonnet helper for Wanda. Reuse: docs/reuse-map.md; copied files and origins: docs/copied-files.tsv.
Owner of every approval: Alan. **Team (Alan 26-11 ~23:40): Cap, Stark, Parker and Wanda each build and each read/test; Wanda is in charge.** Each builder has one L (hard), plus M/S phases, about 7 days of build each; each phase is read and done-tested by one other builder (ring: Parker reads Cap, Stark reads Parker, Wanda reads Stark, Cap reads Wanda), so read load is equal too. Wanda also owns her non-build items (P0 Node pin, the release procedure, cutover coordination). **Merge specialist** (DevOps / FDE): Thor and Vision, backup Jarvis; they run the merge path P7 builds and advise on clark CI (P12). Builds go to insyncalan/bifrost-2.0 as one branch and PR per phase (`p<N>-<word>`); the reader passes it, Wanda merges.
Sizes: S = under a day, M = 1-2 days, L = 3-5 days (one builder). **CP** = on the critical path.
Rule for every phase: tests first, failing on the base; a box is done only with the command, its output and the head sha, and Wanda's read and done-test run on that head.

## Phases at a glance
| Phase | Size | Builder | Reader / tester | Needs | Status |
|---|---|---|---|---|---|
| P0 Repo, Bifrost CI, pinned Node (CP) | M | **Cap** (Node pin: Wanda) | Parker | none | **started 26-11 night** |
| P12 Pre-CI and clark CI reshape | L | **Parker** (Thor and Vision advise) | Stark | none (before P5) | **started 26-11 night** |
| P1 Ledger, event store, Dum-E gateway (CP) | L | **Stark** | Jarvis | P0 (tests-first may start before P0 lands) | **started 26-11 night** |
| P4 Ready check lint | M | **Wanda** | Cap | P2 for wiring (lint + fixtures start now) | **started 26-11 night** |
| P2 State engine, decide.mjs (CP) | L | **Cap** | Parker | P1 | open |
| P3 Rules file and hourly sweep (CP) | M | **Stark** | Jarvis | P2 | open |
| P10 Board and panel views unchanged | M | **Parker** | Stark | P2 (P9a for live) | open |
| P5 Build: entry, progress, exit (CP) | L | **Stark** (moved from Wanda 27-11 02:00) | Cap | P3, P12 (P9a for live) | open |
| P6 QA (CP) | M | **Stark** | Jarvis | P5 | open |
| P7 Ready to Merge, Mergify, Rework (CP) | M | **Cap** (role: Thor and Vision, backup Jarvis) | Parker | P6, P12 | open |
| P8 Release automation and release check (CP) | M | **Parker** | Stark | P7 (P9a for live); release-check parts can start after P12 | open |
| P9a Dum-E collector core | M | **Wanda** | Cap | P1, P2 (collector + fixtures start now, wiring after P2) | **hold lifted 26-11 23:44, started** |
| P9b Drift check, Keeper off (shadow first) | M + 7 days shadow | **Cap** (moved from Wanda 27-11 03:10) | Jarvis | P9a, P10 | open, ASAP after P9a |
| P11 Cutover (CP) | S | **Stark** (coordination: Wanda; Keeper cron: Jarvis) | Jarvis | all above | open |

Build load (S 0.5, M 1.5, L 4 days): Cap 7 (P0, P2, P7), Stark 7.5 (P1, P3, P6, P11), Parker 7 (P12, P10, P8), Wanda 3 (P4 done, P9a done, P9b) plus coordination; P5 moved to Stark plus coordination. Alan 23:44: Dum-E hold lifted, "build and fix switch from keeper asap"; go for clark tests.yml (P12), .mergify.yml (P7), release workflow (P8); Node pin 24.22.1 LTS everywhere. Hard/easy mix: one L each; easier phases P0, P10, P4, P11 spread one per builder.

## Critical path and ETA
Critical path: **P0 → P1 → P2 → P3 → P5 → P6 → P7 → P8 → P11**. P12 must finish before P5.
**What waits on the hold:** every stage exit in the design is a GitHub fact taken in by Dum-E's collector (READY_FOR_QA, CI results, MERGED, tags). Until P9a is lifted, P5, P6, P8 and P10 are built and tested against a recorded fixture stream only; none goes live, and P11 cannot start until P9a is done and P9b's 7-day shadow beside Keeper is clean.
**ETA for this team (four builders, 26-11 ~23:40): about 17-18 working days** (range 13-23). The critical path is serial (P0 1.5 + P1 4 + P2 4 + P3 1.5 + P5 4 + P6 1.5 + P7 1.5 + P8 1.5 + P11 0.5 = 20 days of work); the four-way split saves about 1.5 days by starting P1 tests-first beside P0 tonight, and about 1 day because reads now run in parallel on four readers instead of queueing on Wanda. P12, P4, P10 and the P8 release-check parts run off the critical path. The hold must lift by about day 9 for P9a + P9b (3 days work + 7 calendar days shadow) to end before P11; later, P11 moves by the time left.
**Reads:** the reader of a phase reads it and runs its done-contract tests on the PR head; the builder starts the next phase meanwhile and fixes forward. Wanda checks in every 30 minutes that each builder is moving.
## Test volume (Alan 27-11 00:10)
"manage over testing PLEASE... reduce by 60% at least this is html and python not NASA." Per phase: one test per done-list box, plus one per bug a read finds; no matrices, duplicates or repeat loops; target about 40% of what would otherwise be written (about 10-15 tests per phase, not 26-40). Builders run their own phase tests while building and the full engine suite once before the PR; readers run the done list only. Old-gate tests are deleted only when the phase that replaces them lands. Helper agents run on Sonnet or Haiku only.

## Baseline (26-11, copied, nothing changed but paths)
`cd engine && python3 run_tests.py` on macOS, Python 3.14.8, node 26.8.2, xstate 5.33.4 from the lock: see README "Test baseline". Failures are old-plan files not copied and macOS file-name limits; none is in store logic.

## P0 Repo, Bifrost CI, pinned Node (CP) · M · Builder Cap · reader/tester Parker · needs: none
Goal: the repo builds and tests the same way on every machine, with one Node version everywhere.
- [ ] P0-01 Reused: engine/ as copied (OLD master 21c0664), run_tests.py, xstate lock.
New:
- [x] P0-02 .gitignore (node_modules, __pycache__).
- [x] P0-03 **Bifrost's own CI workflow** on Ubuntu (Python 3.x as pinned in the workflow, the pinned Node from .nvmrc, `npm ci --ignore-scripts`, run_tests.py; pinning an exact newest Python version is not done).
- [ ] P0-04 the builder runs the full engine suite once before the PR; Bifrost CI runs it otherwise; no other hand-runs (agents run only named modules via loadgate -p 70). Ruling: the Specialist 28-11 07:05, on the reader's read: plan line 44 wins over the design text.
- [x] P0-05 smoke.sh reads load on Linux and macOS and no longer names CHECKLIST.md.
- [x] P0-06 the 2 archive asserts and test_smoke_14 point at this repo's files.
**New task: choose and pin one Node version** (Wanda chooses, one line to Alan): recorded in `.nvmrc` and package.json `engines`; installed on the Mac, the tower and every lead box, and used by CI.
Done boxes:
- [x] P0-07 Done 1 (done.json D1): CI job on Ubuntu: `python3 run_tests.py` exit 0, 0 failed.
- [x] P0-08 Done 2 (done.json D2): `bash engine/smoke.sh` prints `SMOKE OK`.
- [x] P0-09 Done 3 (done.json D3): the 9 macOS-only failures (non-UTF-8 and over-long file names) pass on Ubuntu or are marked skip-on-darwin with the reason.
- [x] P0-10 Done 4 (done.json D4): `node --version` gives the pinned version on the Mac, the tower, each lead box and in CI (output of each recorded).

## P1 Ledger, event store and the Dum-E gateway (CP) · L · Builder Stark · reader/tester Wanda · needs: P0
Goal: one append-only event ledger, one writer (Dum-E), nothing lost in an outage.
- [ ] P1-01 Reused: db.py, replay.py (as is); migrations, envelope.py, roles.py, ledger.py (changes); TOWER dume_consumer.py, dume_queue.py, dume_client.py, gh_shared.py, dume_watch.py; WIP x-ir2, m-ir8 (set to 10 min), y-ir16 (untested: run their tests first).
New:
- [ ] P1-02 migration 0008 (states 0-6 + Reverted after release, Rework and hold sub-states, event id = source + source id UNIQUE, per-ticket seq, inbox table, new roles).
- [ ] P1-03 event fields of the design (actor from login, Dubai time, result, evidence, OUTSIDE_PIPELINE; check results also carry run id and finish time).
- [ ] P1-04 compare-and-append.
- [ ] P1-05 outbox (engine orders) and inbox (raw GitHub events) replayed in order.
- [ ] P1-06 backup + checksum after each write.
- [ ] P1-07 hourly self-check (recompute and compare).
- [ ] P1-08 queue older than 15 min alerts Wanda.
- [ ] P1-09 **Delete the code for old engine log versions** (legacy hashes, MIGRATED, old envelope shapes): the ledger is rebuilt.
- [ ] P1-10 Decide: Dum-E keeps NATS or reads the SQLite outbox directly (Wanda, one line to Alan).
- [ ] P1-11 Built and tested in this repo.
- [ ] P1-12 live Dum-E is not changed until P11.
Done boxes:
- [x] P1-13 Done 1 (done.json D1): the same event id twice → one row, second answer `duplicate`
- [x] P1-14 Done 2 (done.json D2): the same id with other content → refused, row in `rejected`
- [x] P1-15 Done 3 (done.json D3): append with a stale seq → refused, nothing written
- [x] P1-16 Done 4 (done.json D4): a writer that is not Dum-E → refused (IR-2)
- [x] P1-17 Done 5 (done.json D5): event 11 min in the future → refused
- [x] P1-18 Done 6 (done.json D6): kill during replay → no half event
- [x] P1-19 Done 7 (done.json D7): `rebuild` of 10,000 events equals the live table
- [x] P1-20 Done 8 (done.json D8): outbox item older than 15 min → one alert line
- [x] P1-21 Done 9 (done.json D9): no reference to an old log version left (grep in the test)
- [x] P1-22 Done 10 (done.json D10): CI green.

## P2 State engine: the transition list, decide.mjs (CP) · L · Builder Cap · reader/tester Parker · needs: P1
Goal: every arrow of the design, and nothing else, decided by XState 5.33.4 run as a script per decision.
- [x] P2-01 Reused (all exist): machine.mjs, generate.mjs, xengine.py, routes.mjs, diagram.mjs, common.py, cli.py (changes). Added: decide.mjs (replaces worker.mjs). The old files worker.mjs, core.mjs, rulesets/*.json (8 gate files) and the gate and parts tests are kept while they have users; dropping them is a later row (P2-18).
New:
- [ ] P2-02 **`decide.mjs`**: Python calls `node decide.mjs` with the stored state and the event on stdin, gets back the next state or a refusal.
- [ ] P2-03 a batch mode takes many events in one call for replays.
- [ ] P2-04 no long-lived process.
- [ ] P2-05 rules/transitions.json (one row per line of the design's transition list, incl.: PR_REVERTED on Merged → 2 Build with the original build lead on a fresh branch from main; DECISION_RECORDED "other route" → 0 Backlog as a new ticket by Wanda or Alan; Reverted after release + new ticket).
- [ ] P2-06 unlisted engine move refused and logged.
- [x] P2-07 GitHub fact recorded with OUTSIDE_PIPELINE.
- [x] P2-08 HEAD_CHANGED voids that head's results, with CI rerun on every new head, a delta read only on the new commits, and no new read when the engine computes the head is only a merge of main.
- [ ] P2-09 work-state active/hold/escalated.
- [ ] P2-10 cli `pickup`: argument gate only (owner event with no relay, or a logged relay quoting the owner; a row id and a stage 0 to 6). The move itself is BUILD_ENTRY_CHECKED (T05 to T07), not a PICKUP_REQUESTED row (ruling 27-11 19:54).
Done boxes:
- [x] P2-11 Done 1 (done.json D1): one test per transition row, generated from the file: count = rows
- [x] P2-12 Done 2 (done.json D2): `node engine/xstate/routes.mjs` → every state reachable, the only end states are 6 Released and Reverted after release
- [x] P2-13 Done 3 (done.json D3): a move not in the file → `rejected` row, state unchanged
- [x] P2-14 Done 4 (done.json D4): hand merge in stage 2 → 5 Merged with OUTSIDE_PIPELINE
- [x] P2-15 Done 5 (done.json D5): diagram regenerated and equal to the checked-in file
- [x] P2-16 Done 6 (done.json D6): a batch of N events gives the same states as N single calls, and no node process is left running after a call
- [x] P2-17 Done 7 (done.json D7): xengine refuses to run on a Node version other than the pinned one.
- [ ] P2-18 drop worker.mjs, core.mjs, the 8 gate rulesets and the gate and parts tests together with rulesets.py and engine_gate.py users, one PR, readers
P2-18a rows (additive on the new engine, nothing deleted; mapping: docs/p2-18-old-to-new-mapping.md; table cites are "T1 S<n>" = Table 1 section n, with the old item name; P2-18b never merges before P2-18a-1..10 are done):
- [ ] P2-18a-1 Build: row validator for rules/transitions.json, engine/rules/sweep.json and qa.json (strict keys and types, one-line refusal). Closes: T1 S4 `gate_files_why`, `rulesets.KEYS/validate`, `load_reached`; T1 S2 `validate_loop`. Needs: P2-17. Tests first: engine/tests/test_p2_18a_validator.py, class TestRowValidator (unknown key, wrong type, missing id each refused with one line; shipped files pass). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_validator` is OK.
- [ ] P2-18a-2 Build: `actor` condition (`when: {actor: [...]}`) on signer rows from the old EVENT_SIGNERS and gate `signed_by_roles` mapped to ledger roles; no PICKUP_REQUESTED row (the pickup move stays BUILD_ENTRY_CHECKED per P2-10, ruling 27-11 19:54; `engine/tests/test_p2_pickup_06_08.py:44` keeps asserting the refusal 'no row for state 1 and event PICKUP_REQUESTED'). Closes: T1 S5 `signed_by_roles`, `EVENT_SIGNERS`, pickup, hold/resume signers; T1 S7 signer labels. Needs: P2-18a-1. Tests first: engine/tests/test_p2_18a_actor.py, class TestActorRows (wrong role refused, right role accepted, one case per mapped event). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_actor` is OK and `tests.test_p2_decide` still OK.
- [ ] P2-18a-3 Build: row that clears `work: escalated` (old LOOP_RESOLVED; resolvers from `rulesets.py:25` LOOP_RESOLVERS). Closes: T1 S2 loop machinery (escalated state, `resolved_by`, LOOP_RESOLVED). Needs: P2-18a-2. Tests first: engine/tests/test_p2_18a_loop_resolved.py, class TestLoopResolved (resolver role clears, other role refused, state unchanged). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_loop_resolved` is OK.
- [ ] P2-18a-4 Build: QA_FAILED counts as a Build round (`build.py` ROUND_KINDS); caps (Build 3, READ 2, merge refusals 2) move into sweep.json/qa.json. Closes: T1 S2 `loop_cap(stage)`, Build round limit 3, READ loop, MERGE_ARGOS loop. Needs: P2-18a-3. Tests first: engine/tests/test_p2_18a_caps.py, class TestCapsInRules (third round escalates, QA fail counts, cap read from file, changing the file changes the cap). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_caps` is OK.
- [ ] P2-18a-5 Build: rows for events the old gates voided: PR closed unmerged, scope change, body change on Merged/Released (flag `done_void`, `engine/bifrost/common.py:60`), identical patch (no void), issue reopened, release pulled back. Closes: T1 S3 PR_CLOSED_UNMERGED, SCOPE_CHANGE, BODY_EDITED on Merged/Released, IDENTICAL_PATCH, tag voids ISSUE_REOPENED and release pulled back. Needs: P2-18a-4. Tests first: engine/tests/test_p2_18a_void_rows.py, class TestVoidRows (one case per event, expected state and flag). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_void_rows tests.test_p2_decide` is OK. Not in this row: DRIFT_DETECTED reopen (drift.py design question, see ask list).
- [ ] P2-18a-6 Build: close row and a closed state (superseded, duplicate, not planned, shipped) with late facts waiting. Closes: T1 S6 close, reopen, dispose. Needs: P2-18a-5. Tests first: engine/tests/test_p2_18a_close.py, class TestCloseRow (each reason closes, late fact is kept not applied, routes.mjs still reaches the end states). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_close` is OK and `node engine/xstate/routes.mjs` exits 0.
- [ ] P2-18a-7 Build: replay tolerance (`fold`): `rebuild` lets an already-accepted event through after a rule change, as ruled yes (Product Manager ruling 28-11 05:49, R-list WO-M27488). Closes: T1 S6 `fold=True`. Needs: P2-18a-6. Tests first: engine/tests/test_p2_18a_fold.py, class TestReplayTolerance (event accepted before a rule change replays to the same state). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_fold` is OK, including the test that rebuild replays an already-accepted event after a rule change.
- [ ] P2-18a-8 Build (the optional items, as ruled below (Product Manager ruling 28-11 05:49, R-list WO-M27488)). Closes: T1 S1 `circuit_breaker`, `cut_alert_after_h`; T1 S6 `.versions`, work-states. Where each lives today (main): cut-stuck alert = `CUT_ALERT` in `engine/bifrost/scheduler.py:407-409` (hours from `cut_alert_after_h`, `engine/bifrost/common.py:18`; `engine/rules/sweep.json` has no such key: NOT CHECKED whether the row moves it there); `waiting_on` = context field `engine/xstate/core.mjs:36` (ledger columns `waiting_on_target/since/set_by`, `engine/bifrost/ledger.py:30-38`); `.versions` = `XEngine.versions` (`engine/bifrost/xengine.py:46,139`, from `engine/xstate/worker.mjs:21-23`), stored per event at `engine/bifrost/ledger.py:276`. Needs: P2-18a-7. Rulings (Product Manager ruling 28-11 05:49, R-list WO-M27488): circuit breaker = no, stays OFF (deleting it is the owner's plan item 6, to be asked of the owner by the Head: not built here); cut-stuck alert after 6 h = yes, alert only, never stops a cut; `waiting_on` = yes; `stalled` and `done_pending_check` = stay as on main, nothing new built; rules version per event (`.versions`) = yes. Tests first: engine/tests/test_p2_18a_optional.py, class TestOptionalItems (one test per ruled-in item: cut-stuck alert, `waiting_on`, `.versions`; a ruled-out or unchanged item gets a doc line and no test). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_optional` is OK and every item has a ruling line in docs/p2-18-old-to-new-mapping.md.
- [ ] P2-18a-9 Build: port or retire the operator commands `correct, unpin, own, release, setpr, dispose, verdict, sizereason` (`cli.py:29`), then `cli.py` stops importing the old modules (today `cli.py:25` imports `xengine`; `engine/tower/views_build.py:32` imports only `dume`, `readapi` from bifrost, so it needs no change unless the list grows). Closes: T1 S5 command planners; the import list before P2-18b. Needs: P2-18a-8 (P2-18a-6 for dispose/release). Tests first: engine/tests/test_p2_18a_commands.py, class TestOperatorCommands (one case per command, ported or refused with a retire line) and class TestNoOldImports (grep: `engine/tower/views_build.py` and `engine/bifrost/cli.py` import none of xengine, rulesets, scheduler, bifrost.lint, bifrost.diagram). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_commands` is OK. Flag: any command touching tokens, hook files or CLAUDE.md is marked needs the owner, not decided here. readapi.py and lint.py are kept whole (cut in P2-18b).
- [ ] P2-18a-10 Build: cover (d) the DRIFT_DETECTED reopen and (e) the timer and snapshot rows the first rows left PARTIAL. (d) Closes: T1 S3 `DRIFT_DETECTED (to 2)` (mapping line 67, GAP) and Table 2 DONE `voided_by` DRIFT_DETECTED (line 249): a new row in `rules/transitions.json` reopens a wrong merge to Build on an event sent by `engine/bifrost/drift_job.py`/`drift.py` (today it only orders board fixes, `drift.py:67-133`); the event kind is added in `engine/xstate/transitions.mjs` only if the row needs a new effect. (e) Closes: T1 S1 `stage_hours["6"]` = [4,8,12] (line 22: Merged 4, 8 and 12 hour levels and the `stuck_level` flag), `return_again_after_h` = 24 (line 25: a row sent back once is not sent back by itself again within 24 h) and `stall_after_h` (line 24: the stall chase, STALLED and CHASE); Merged rungs go into `engine/rules/sweep.json` (stage 5, next to `:38-39`), the 24 h grace and the chase count into `engine/bifrost/sweep.py` (`:235-237`) reading hours from `sweep.json`; and T1 S6 `Stored snapshot` (line 104): the fields the old context held (pr, builder, merged, tag, body_hash, loops, flags, held, evidence times) get a place in the state in `engine/xstate/transitions.mjs` (`BLANK` `:23`, state `:52-70`) and `engine/bifrost/engine_gate.py:41-46`. Not in this row: `waiting_on`, `stalled` as work-states and the version per event (row 8, rulings). Needs: P2-18a-6 (the rulings asked for rows 7 and 8 do not block it). Tests first: engine/tests/test_p2_18a_timers_reopen.py, classes TestDriftReopen (a drifted merge reopens to Build, a clean one does not), TestMergedLevels (4, 8 and 12 hour rungs read from sweep.json, changing the file changes the hour), TestReturnGrace (a second stop inside 24 h goes to the delegate, after 24 h to Backlog), TestStallChase (a quiet Build row is chased once per quiet time, a held row is not), TestSnapshotFields (each listed field survives a decide and a replay). DONE: `cd engine && python3 -m unittest tests.test_p2_18a_timers_reopen` is OK and `tests.test_p3_sweep tests.test_p2_decide` still OK.
P2-18b is blocked until P2-18a-1..10 are all done.
Done boxes (P2-18a; the 10 items P2-18a-1..10 do not exist yet in `docs/p2-state/done.json`, which holds ids D1..D7 and P2-NN; the builder of each row adds its item there with that id, as a new item, never editing an old one; the Done lines below name the id to add):
- [ ] P2-18a-1 Done (done.json P2-18a-1): validator refuses a bad row with one line; shipped rule files pass
- [ ] P2-18a-2 Done (done.json P2-18a-2): a wrong-role event is refused, the right role is accepted
- [ ] P2-18a-3 Done (done.json P2-18a-3): escalated work is cleared only by a resolver role
- [ ] P2-18a-4 Done (done.json P2-18a-4): a QA fail counts as a Build round; caps come from the rules files
- [ ] P2-18a-5 Done (done.json P2-18a-5): each voided event has a row with the expected state and flag
- [ ] P2-18a-6 Done (done.json P2-18a-6): a ticket can be closed with a reason and late facts wait
- [ ] P2-18a-7 Done (done.json P2-18a-7): replay after a rule change follows the recorded ruling
- [ ] P2-18a-8 Done (done.json P2-18a-8): each optional item has a ruling and, if ruled in, a test
- [ ] P2-18a-9 Done (done.json P2-18a-9): the eight operator commands are ported or retired; no old-module imports in views_build.py and cli.py
- [ ] P2-18a-10 Done (done.json P2-18a-10): a wrong merge reopens; Merged 4/8/12 levels, the 24 h return grace and the stall chase run from the rules files; the snapshot keeps the listed fields

## P3 Rules file and the hourly sweep (CP) · M · Builder Stark · reader/tester Wanda · needs: P2
Goal: one rules file drives every HOURLY_TICK; sweeps never write.
- [ ] P3-01 Reused: scheduler.py, rulesets.py (changes); WIP m-b314 escalation events (untested).
New:
- [ ] P3-02 rules/sweep.json (stage, hour, gather, act, verify, action) for stages 0 (Active Sprint only), 2, 3, 4, 5.
- [ ] P3-03 sweep output = envelopes handed to Dum-E.
- [ ] P3-04 held rows get one daily "held N days" line.
- [ ] P3-05 escalations to Wanda go to the retro feed by 04:00 (retro cut 05:00), Jarvis live only where the design says.
Done boxes:
- [x] P3-06 Done 1 (done.json D1): a rule changed in the file changes the tick with no code change (test)
- [x] P3-07 Done 2 (done.json D2): the sweep module has no database write (test opens the db read-only)
- [x] P3-08 Done 3 (done.json D3): Backlog row not in Active Sprint → no tick
- [x] P3-09 Done 4 (done.json D4): Build hour +2 with no movement → BUILD_REASSIGNED envelope
- [x] P3-10 Done 5 (done.json D5): retro feed file holds every escalation of a test day.

## P4 Ready check lint · M · Builder Wanda · reader/tester Cap · needs: P2 (P3 for the rungs)
Goal: the five-item section linted, hashed and locked.
- [ ] P4-01 Reused: lint.py (hash `v<8 hex>`; legacy hash paths deleted), TOWER ticket_lint.py (rule source).
New:
- [x] P4-02 lint of size S/M/L, no part sections, L has split note or links, 10-15 test cases each naming a test, risk from the fixed list.
- [x] P4-03 Sonnet assessment recorded as READY_ASSESSMENT_RESULT.
- [x] P4-04 failing items as a ticket comment via Dum-E.
- [x] P4-05 hash lock.
- [x] P4-06 body change in 1 → Backlog, in 2+ → BODY_CHANGED_IN_FLIGHT escalation.
Done boxes:
- [x] P4-07 Done 1: fixtures: 15 bodies (pass, each single failure) give the same result twice (deterministic)
- [x] P4-08 Done 2: hash changes only when the five-item section changes
- [x] P4-09 Done 3: body edit in stage 1 → state 0 (test).

## P12 Pre-CI and clark CI reshape · L · Builder Parker · reader/tester Stark · needs: none (must finish before P5)
Goal: local green means CI green; CI runs only what a push needs; the full suite runs once, in the Mergify run.
- [ ] P12-01 Reused: CLARK `dev/tools/ci_scan.py`, `.github/workflows/tests.yml`, `.mergify.yml`, `dev/tools/shard_times.txt`.
New:
- [ ] P12-02 **`dev/tools/pre_ci.py`** (one command under `loadgate.sh -p 70`, target under 5 minutes): (1) ci_scan.
- [ ] P12-03 (2) the test-honesty script (no test deleted, no new skip or xfail, assert count in touched test files not lower) and the scope script (every changed file is one the ticket names).
- [ ] P12-04 (3) the ticket's named tests.
- [ ] P12-05 (4) the affected tests (test files for the changed files).
- [ ] P12-06 (5) Python 3.9 compile check.
- [ ] P12-07 (6) the smoke suite.
- [ ] P12-08 Runs once per push.
- [ ] P12-09 no `--repeat`/`--stress` loops except on a PR that fixes a flaky test.
- [ ] P12-10 the load gate does not force starts outside a release.
- [ ] P12-11 PR size logged, never blocks.
- [ ] P12-12 **CI:** on each PR push only the named tests (fast job first) and the affected tests, on the newest Python plus the 3.9 compile check (no 3.9 shards).
- [ ] P12-13 the full Ubuntu suite runs in Mergify's combined run (the merge queue) and in the nightly, on release lines, on guarded files and on request; an ordinary pull request runs the cheap path (as built).
- [ ] P12-14 **no Tests run on push to main**.
- [ ] P12-15 the nightly in its own concurrency group (never cancelled) refreshes shard_times.txt.
- [ ] P12-16 a named test that flakes twice is quarantined and filed as Tech Debt - Priority.
- [ ] P12-17 Mac never blocks.
- [ ] P12-18 Guarded workflow files: start the change early.
Done boxes:
- [x] P12-19 Done 1 (done.json D1): `pre_ci.py` on a fixture PR runs the six checks and records the result with the head sha
- [x] P12-20 Done 2 (done.json D2): a line 3.9 cannot parse fails the compile check
- [x] P12-21 Done 3 (done.json D3): fixture diffs: deleted test, added skip, fewer asserts, extra file → each fails alone
- [x] P12-22 Done 4 (done.json D4): a PR push runs only named + affected tests (run log)
- [x] P12-23 Done 5 (done.json D5): a push to main starts no Tests run
- [x] P12-24 Done 6a (done.json D6a): the nightly is not cancelled by a later push
- [ ] P12-25 Done 6b (done.json D6b): the nightly commits a refreshed shard_times.txt
- [x] P12-26 Done 7a (done.json D7a): a test failing twice as flaky is quarantined
- [ ] P12-27 Done 7b (done.json D7b): a Tech Debt - Priority ticket is filed.

## P5 Build: entry, progress, exit (CP) · L · Builder Stark (moved from Wanda 27-11 02:00) · reader/tester Cap · needs: P3, P12 (P9a for live)
Goal: pickup to QA with measured progress and the stop rules.
- [ ] P5-01 Reused: WIP y-s311/s312/s313 stall and stop (untested).
New:
- [ ] P5-02 six entry checks (queue order, dependencies merged, file clash against open PR diffs, freshness 7 days, one owner, hash match).
- [ ] P5-03 branch order to Dum-E (`row-<id>` from latest main).
- [ ] P5-04 build verify = pre-CI, at most 3 rounds.
- [x] P5-05 five measures by script every 2 h. (done.json D5, D6)
- [ ] P5-06 +2 reassign, +4 or later stop (bundle, delete branch, back to 1; second stop → 0).
- [x] P5-07 8 h hard stop. (done.json D6)
- [ ] P5-08 3-round limit.
- [ ] P5-09 exit check: done signal, named tests in the change, tests-first proof on the base sha, **pre-CI green on that exact head** (Ready for QA refused until it is), scan clean.
- [ ] P5-10 **CI does not run at Build exit.**
- [ ] P5-11 Until the hold on P9a is lifted, READY_FOR_QA and pre-CI results come from a recorded fixture stream.
Done boxes:
- [x] P5-12 Done 1 (done.json D1): tests for each entry check failing alone
- [x] P5-13 Done 2 (done.json D2): scripted repo fixture: no movement at +2 → reassign, again at +4 → BUILD_STOPPED with bundle file present
- [x] P5-14 Done 3 (done.json D3): exit check refuses a PR whose named tests pass on base
- [x] P5-15 Done 4 (done.json D4): exit check refuses a head with no green pre-CI record, and a head whose green pre-CI was on an older sha.

## P6 QA (CP) · M · Builder Stark · reader/tester Wanda · needs: P5
Goal: independent, script-decided QA on one head.
- [ ] P6-01 Reused: WIP n-e87 evidence pack (untested); the test-honesty and scope scripts from P12.
New:
- [ ] P6-02 computed size (`git diff --shortstat`) and risk (paths) with RISK_RAISED.
- [ ] P6-03 parallel starts on the done signal.
- [ ] P6-04 read only for M or L or risk not "none" (declared or computed), a fresh Sonnet reader that never reruns tests green CI already shows (only to reproduce a suspected defect), paperwork findings recorded as notes that never cost a round.
- [ ] P6-05 delta read on new commits.
- [ ] P6-06 by-eye by a fresh agent with screenshots at 1400 and 900 only (no Argos).
- [ ] P6-07 CI result lines from the collector with run id and finish time, newest per head wins.
- [ ] P6-08 Mac result never blocks (Tech Debt - Priority, ledger release none).
Done boxes:
- [x] P6-09 Done 1 (done.json D1): html change on a ticket declared "none" → RISK_RAISED, read and by-eye required
- [x] P6-10 Done 2 (done.json D2): S ticket with risk "none" → no read
- [x] P6-11 Done 3 (done.json D3): a late result from an older run does not overwrite a newer one on the same head
- [x] P6-12 Done 4 (done.json D4): a computed merge-of-main head → CI reruns, no new read
- [x] P6-13 Done 5 (done.json D5): QA_PASSED only when every blocking result is on the same head.

## P7 Ready to Merge, Mergify, Rework (CP) · M · Builder Cap (role owner Thor and Vision, backup Jarvis) · reader/tester Parker · needs: P6, P12
Goal: merges only through the queue; Rework lane with limits.
- [ ] P7-01 Reused: Mergify (approved 24-11), TOWER dume_consumer label ops.
New:
- [x] P7-02 `queue` label ordered by the engine, added by Dum-E.
- [ ] P7-03 Mergify combined CI run = the full Ubuntu suite and the scan, once (Mac non-blocking).
- [ ] P7-04 Mergify merges exactly the sha it tested.
- [x] P7-05 MERGE_FAILED → Rework.
- [ ] P7-06 Rework touches only PR files, test-honesty again, CI on the fixed head, read of the fix diff only.
- [ ] P7-06d wire the P7-06c fix-diff reader (branch cap-p7-06c-fix-diff-reader f8ca8043): NEW DumeGh.compare(repo, base, head) (engine/bifrost/gh_dume.py, beside pr :43 and comments_of :54) sends one Dum-E READ op compare.get (target "0", payload {base, head}; repo mapped by self.repos, _call :32-41) = GET repos/{repo}/compare/{base}...{head}, and returns status, ahead_by, behind_by, merge_base_commit.sha, files[] filename/status/additions/deletions/changes/sha/previous_filename; NO patch field (the op of P7-06e pages up to 3 times and drops patch text); NEW tick step after 'rework read' (tick.py:206) runs rework_read_exec.run(ledger, gh.compare, now, gh_repo) (rework_read_exec.py:59), which appends READ_FIX_RESULT (:79-82); flag --read-exec (tick.py:183 passes flags=()), default OFF: no call, output unchanged; on with no gh or no --gh-repo: one NOT CHECKED line like tick.py:149/151. The checks stay in rework_read_exec._names (:16-40, MAX_FILES :12): NOT CHECKED when status != ahead, behind_by > 0, merge base != failed head, files >= 300, read error (:74-76), bad shape, empty files. CORRECTION to the first draft: pr.get EXISTS in the Dum-E consumer (dume_consumer.py:1153, op_pr_get :591-596); only compare.get is missing there (grep compare on origin/main gives no op). Target: dume_queue.py:108 refuses a target that is not digits for an op not on its list, so "0" passes today and "" passes only after P7-06e adds compare.get to that list. DEPENDS ON P7-06c f8ca8043, P9a-14; the live path needs P7-06e. LIMITS: offline fixtures, fake transport, no real compare answer; one read per READ_FIX_DIFF order per tick run, a NOT CHECKED order is read again at every run (P7-06f bounds it). Tests: 18 planned, engine/tests/test_p7_06d_wire_compare.py. NOT CHECKED: the P7-06c row text (not in this file), any real compare answer, any installed tick command line, P9a-14 built or not. Done: none yet (row only).
- [ ] P7-06e Dum-E READ op compare.get = GET repos/{repo}/compare/{base}...{head}, the live peer of P7-06d. Two files in engine/tower: dume_consumer.py (NEW op_compare_get beside op_commit_get :855-861, dispatch line beside commit.get :1159 in run_op :1123, ledger_row read list :1235) and dume_queue.py (op name in OPS :15-26, an op not in OPS is refused at :102; ALLOW_DEFAULT read loop :45 = TEAM; no-number-target list :108; payload check: READS4 :291 and validate_reads4 :292-299, called :174). Payload base and head, 40 hex each, no other key (a branch name, a range with ".." or an unknown key is Invalid before any call); read only via Ctx.read (:78-80; dry mode makes no call), per_page=100, up to 3 pages, stop at a page of fewer than 100 files; 300 files is read as NOT CHECKED by the executor (rework_read_exec.py:12,:27-28); result keeps status, ahead_by, behind_by, merge_base_commit.sha, total_commits, files filename/status/additions/deletions/changes/sha/previous_filename, patch DROPPED; not a dict, no merge_base_commit or files not a list = Fatal, never an empty list. Not in READ_ONLY_OPS (:14). Only Dum-E calls GitHub; the tick sends a request. DEPENDS ON P7-06d. LIMITS: no real compare answer read, paging by per_page and page NOT CHECKED against a real answer; which requester id the tick sends under, and whether state/dume-allow.json overrides it, NOT CHECKED; the size of a 300-file result not measured; a 404/422 (gc'd sha) is recorded failed, retried only by the consumer's BACKOFF/MAXTRY (:20). Tests: 18 planned, engine/tower/tests/test_dume_compare_get_28_11.py. Done: none yet (row only).
- [ ] P7-06f back-off and a bounded alert for a repeating NOT CHECKED READ_FIX_RESULT: today it keeps the READ_FIX_DIFF order open (rework_read_exec._read :43-54, result id adds run time :78), so every tick run reads again. ONE design, no new table, no state file: _read also counts the not_checked READ_FIX_RESULT events of a (ticket, head) in event_log (0008_ledger_gateway.sql:6; ts whole seconds :19) and takes the newest ts; the order is read only when now >= that ts + a delay; after the 6th try run appends ONE READ_FIX_RESULT status gave_up (event id ticket:head:gaveup, a replay adds nothing), stops reading, and every run returns an ALERT line (ticket, head, tries, last reason) with exit 2: never a silent drop. status read still holds the order; a new head restarts the count; an old not_checked event without a tries field counts as one try. PROPOSAL, not measured: delays 5 min, 15 min, 1 h, 4 h, 12 h and max 6 tries (the design does not depend on the numbers). DEPENDS ON P7-06c f8ca8043, P7-06d. LIMITS: offline; test_p7_06c tests 5 and 6 need an edit (retry inside the delay), to be shown in the PR; counting scans every READ_FIX_RESULT row per run, not measured; a gave_up order stays open as an alert until a new head or a manual action, no reset command here. NOT CHECKED: whether any consumer reads READ_FIX_RESULT status values and would choke on gave_up (only engine code was grepped); that event_log ts is the run's now; whether the gateway accepts the extra field tries; real tick cadence. Tests: 16 planned, engine/tests/test_p7_06f_readfix_backoff.py. Done: none yet (row only).
- [ ] P7-06g survivors of the P7-06 read step (mutation pass 28-11, rework_read_step.py, 11 mutants, 8 killed, 3 survived; tests.test_p7_06_rework_files): (C1) `key in done or key in seen` to `key in done` is REACHABLE: one MERGE_FAILED, then two PR_HEAD_CHANGED with the same head_sha and different pr give a second order the gateway refuses (same event id, other content, dume.py:309-311), exit 2 and a rejected row; pin test_18_the_same_head_listed_twice_for_two_prs_is_one_order_and_no_refusal in the later tests-only commit (text in the handover file p7-06-reach-dedupe.md; green unmutated 18/18, red on the mutant); (C2) `ordered += got["status"] == "accepted"` to `ordered += 1` is EQUIVALENT for any ledger input: a duplicate answer needs a held order, which `done` skips first (rework_read_step.py:33), and a race is forbidden by the clock's flock (tick.py:28); no pin; (C3) `"exit": 2 if ...` to `"exit": 0` survives: no test makes the gateway refuse an order; pin a rejecting gateway and assert exit 2 and `read order not recorded`. NOT CHECKED: the flock in a real install (docs/p3-clock/install.md not read), a Mac run, the full engine suite. Done: none yet (pins to add).
- [ ] P7-d2b hostile fixes on the P7-d2 `--dume-conflicts` read (PR #336, merged; head 218ba6b7, cites below at that head and equal on main 15f0ffc), ONE PR, tests in with the fix, red on base then green (engine/tests/test_p7_d2b_hostile.py, cases from test_p7_h336_hostile.py): (1)+(2) hourly.py:318-320 the reply pr.number must equal the asked n, else ValueError (an empty pr {} is refused too); (3) hourly.py:313 n must be an int >= 1, not a bool, before the transport call; (4) live_reads.py:23-29 a queued number None or bool = NOT CHECKED line, no Dum-E call; (9) live_reads.py:33 the Dum-E path catches any Exception into NotChecked, the line names the class; (11) hourly.py:355-358 transport build and callable check: on failure print `NOT CHECKED: the Dum-E transport could not be made (...)` to stderr and return 2, not 1 (matches branch cap-p7-d2b-hostile-fix df970f51 hourly.py; no REST fallback). Red tests: 02,04,22 | 05 | 17 | 18 | 30,31 (14 red on 218ba6b7: 02 04 05 07 11 14 15 16 17 18 20 22 30 31). LIMITS, not built: (5) alias None or '' sent as repo; (6) mergeable False with DIRTY case or blocked becomes unknown; (7) a dirty detail with a bad head_sha becomes unknown; (8) the same PR listed 3 times = 3 reads (collector dedupe NOT CHECKED); (10) bad entries in live_reads._queued (:11-12) raise AttributeError, same code on main for the REST path (not run there). NOT CHECKED: real `dume` CLI errors, Dum-E-side validation, any live run. Done: tests and fix on branch cap-p7-d2b-hostile-fix df970f51 (not on any PR, passes false until it merges).
- [ ] P7-d2c LIMITS of PR #338 (merged; DumeGh.pr passes mergeable_state through, head 9390cb1b; gh_dume.py:53-54; hostile pass 28-11, tests/test_p7_h338_hostile.py: 10 observation tests pass, 5 pin tests fail = 5 findings, all LOW today because no consumer reads the field; the only consumer of gh.pr, queue_again.execute, reads state and head.sha): (1) any value is passed as given ('', 'DIRTY', 'dirty ', Cyrillic 'dirty', 123, True, a dict, a list): a later `== "dirty"` consumer silently misses 'DIRTY' or 'dirty '; GitHub's strings are clean, dirty, unstable, blocked, behind, draft, has_hooks, unknown; (2) a reply with mergeable_state null keeps the key with None, while the docstring and test_12b_absent_when_the_reply_has_none (test_p7_d2_adapter.py:119-122) say absent when the reply has none; (4) a contradicting pair (mergeable True + 'dirty', False + 'clean', None + 'clean') is passed as a fact, unlike collector.dume_pr_item. Findings 3 (dict/list aliased to the reply) and 5 (5 MB string passed) are moot if 1 is fixed by a whitelist. Held, no finding: non-dict replies, bad PR numbers, bad repo, old checks, mergeable None. Not built; NOT CHECKED: any run on a real reply.
- [ ] P7-d2d follow-up for the day a consumer of mergeable_state appears (before it reads the field): whitelist the GitHub strings and treat any other value, a None value and a contradicting pair as absent or 'unknown' (findings 1, 4), and for finding 2 make the docstring and test_12b wording say 'absent when the reply has no mergeable_state key, None when it is null' or drop the key on None, whichever is cheaper; pins are the 5 pin tests of test_p7_h338_hostile.py. Done: none (row only).
- [ ] P7-07 FEATURE_CHANGE_NEEDED → hold until Wanda or Alan decides (back to build lead, or a new Backlog ticket).
- [ ] P7-08 24 h → Jarvis.
- [ ] P7-09 over 5 in Rework → Jarvis.
- [ ] P7-10 Mergify config in clark is a guarded file: Alan's go needed.
Done boxes:
- [x] P7-11 Done 1 (done.json D1): on a test repo: green PR merged by Mergify at the tested sha, MERGED recorded with the merge sha
- [ ] P7-12 Done 2 (done.json D2): conflict → Rework
- [x] P7-13 Done 3 (done.json D3): a fix touching a new file → refused.

## P8 Release automation and release check (CP) · M · Builder Parker · reader/tester Stark · needs: P7 (P9a for live)
Goal: two automated cuts a day and a provable Released.
- [ ] P8-01 Reused: CLARK check_release_assets.py (as is; 52 tests ran OK at origin/main 31104fa5c), TOWER daily_cut.py, done_check.py (`--ref`); WIP n-q77, n-h3, y-rt14, m-ir4 (untested).
New:
- [ ] P8-02 one workflow at 12:00 and 00:00 Dubai, each only if at least 5 user-visible merges since the last release ("cut now" for hotfixes).
- [ ] P8-03 no freeze.
- [ ] P8-04 the newest main sha green in a **Mergify combined run** (no cut branch, no second run, no candidate tags).
- [ ] P8-05 tag, Mac zip (never blocks), draft, asset check, publish as a full release.
- [ ] P8-06 per row `git merge-base --is-ancestor <merge_sha> <tag>`.
- [ ] P8-07 done_check on the merge commit at MERGED.
- [ ] P8-08 Released, done-check failed + P0 ticket.
- [ ] P8-09 Mac by-hand checks by Cap after publish, never block.
- [ ] P8-10 Signing: not now (deferred).
- [ ] P8-11 One release procedure written, the other three retired (Wanda, non-build item).
- [ ] P8-17 Two-lead READY gate (Alan 27-11 ~23:45): every cut needs TWO distinct leads who each state READY with evidence on the SAME main sha (the sha the cut would tag). One lead, the same lead twice, evidence missing, or a READY on another sha is not enough: no cut, "cut now" included. A lead who says NOT READY on that sha is a disagreement: it is assessed against the code, a command run on the sha decides (its exit code and the sha recorded), the resolution is recorded in the plan, and with no recorded resolution there is no cut. The source is the LEDGER (Wanda 27-11 ~23:54: the ledger is the single truth, Dum-E the sole writer): each lead posts a CUT_READY event through Dum-E with {lead, sha, evidence, ready: true|false}; the gate's `ready[]` is built from those events (the last one per lead on the sha counts), no file written by hand. A resolution is a CUT_READY_RESOLVED event {sha, command, exit}. Epics (P8-18) come from EPIC_SPLIT ledger events {epic, title, parts: [row ids]} written at the split (the last event of an epic is its whole list); a part is merged when its row is a merged row of the ledger; the epic is named 'Epic - <x> Features <original ticket description>' with x = its number of sub-tickets (Features always) and has at least 2 sub-tickets, or the gate refuses. Built in the release plan (`engine/release/cut_plan.py`, the gate in `engine/release/cut_ready.py`), tested first. Done row: done.json D10 (tests named in P8-19).
- [ ] P8-18 No partial epics (Alan 27-11 ~23:48): an epic merges only when all its parts are built and QA'd; the same gate refuses a cut while any epic has a sub-ticket that is not merged. A snapshot that does not say is "not checked", never a pass. `cut_snapshot.py` and `cut_scheduled.py` take `--live-epics N` (Jarvis passes the live ledger epic count): without it the limits say live epics NOT compared; with live epics above the shadow's the snapshot is NOT CHECKED. Done row: done.json D10 (tests named in P8-19); the source and the name rule are in P8-17.
Done boxes:
- [x] P8-12 Done 1 (done.json D1): dry run at both times on a fixture repo: 4 user-visible merges → no cut, 5 → cut
- [x] P8-13 Done 2 (done.json D2): the cut picks the newest Mergify-green sha, never a sha without a Mergify run
- [x] P8-14 Done 3 (done.json D3): a row merged after the tagged sha stays 5 and is listed
- [x] P8-15 Done 4 (done.json D9): Mac job off, red or not finished → the tag is made, the draft WAITS for the zip (nothing drafted, nothing published), Tech Debt - Priority filed; a later run with the zip goes on. Ruling 27-11: the asset check asks every release for the zip, so there is no release without a download (this replaces "release published")
- [x] P8-16 Done 5 (done.json D5): `check_release_assets.py` exit 0 on the drafted release.
- [ ] P8-19 Done 10 (done.json D10, `tests.test_p8_two_lead_ready`, 55 tests): a cut with READY from two distinct leads on the same sha goes on; one lead, the same lead twice, no evidence, another sha, an unresolved NOT READY, or an epic with an unmerged sub-ticket gives no cut; a disagreement resolved by a command run on the sha (exit 0, sha recorded) goes on, one resolved by exit 1 does not. Test per case: two leads goes on = `test_two_distinct_leads_ready_with_evidence_on_the_same_sha_goes_on`; one lead / same lead twice = `test_one_lead_the_same_lead_twice_or_a_lead_spelled_two_ways_is_not_two`; no evidence = `test_no_evidence_blank_evidence_or_a_non_text_evidence_does_not_count`; another sha = `test_a_ready_on_another_sha_does_not_count_and_two_leads_on_two_shas_are_not_two`; unresolved NOT READY = `test_a_not_ready_on_the_sha_without_a_recorded_resolution_stops_the_cut`; resolved exit 0 = `test_a_disagreement_resolved_by_a_command_that_exited_0_on_the_sha_goes_on_and_is_recorded`; resolved exit 1 = `test_a_disagreement_resolved_by_a_failing_command_stops_the_cut`; unmerged sub-ticket = `test_an_epic_with_a_sub_ticket_that_is_not_merged_stops_the_cut_and_is_named`; epic name and 2+ parts = `test_an_epic_not_named_epic_x_features_description_or_with_under_2_sub_tickets_stops_the_cut_and_is_named`; not checked = `test_missing_or_malformed_data_is_not_checked_never_a_pass`; from the ledger = `test_what_the_ledger_holds_feeds_the_gate_end_to_end`; in the plan, cut now included = `test_a_plan_that_would_cut_does_not_cut_without_two_ready_leads_cut_now_included`.

## P9a Dum-E collector core · M · Builder Wanda · reader/tester Cap · needs: P1, P2 · **hold lifted (Alan 26-11 23:44)**
On hold until Alan lifts it. While held: P5, P6, P8 and P10 use a recorded fixture stream; no phase goes live and P11 cannot start.
Goal: GitHub facts become engine events.
- [ ] P9a-01 Reused: TOWER dume_keeper_poll.py (ETag polling), WIP y-p2sl / n-checks (untested).
New:
- [ ] P9a-02 collector for READY_FOR_QA, CI results per head (with run id and finish time), Mergify run results, pushes and force-pushes, merges, reverts linked to rows, tags.
- [ ] P9a-03 hourly catch-up read.
- [ ] P9a-04 every event keyed source + source id.
Done boxes:
- [ ] P9a-05 Done 1: recorded GitHub fixture stream replayed twice → identical ledger
- [ ] P9a-06 Done 2: a revert PR is linked to its row
- [ ] P9a-07 Done 3: a force-push gives HEAD_CHANGED.
- [ ] P9a-05b Follow-up to P9a-05 (owner Cap or Wanda): the rejected table grows 7 rows per replay pass (non-envelope lines refused each pass); stop recording them again. Pinned by tests.test_p9a_replay_ledger test_known_gap_refused_lines_are_recorded_again.
- [ ] P9a-12 collector writes PR_HEAD_CHANGED from a pull_request synchronize; the hourly head read is NOT a source yet (limit) (ticket, pr, head_sha, previous_head, forced, Dubai time; key source + pr:<n>:head:<sha>); github_lines.envelope makes it a ledger record, not a move. Done (on #334, passes false until it merges): tests.test_p9a_12_pr_head_changed, 15 tests (one event per head, repeat dropped, previous_head never the new head, no ticket/bad sha gives none, envelope is a record not a move, ledger replay, neighbours unchanged). LIMITS: offline fixture and temp ledger; does not prove the live webhook delivers synchronize; issues no read order; push HEAD_CHANGED untouched. SURVIVORS (mutation pass 28-11, 9 mutants, 4 killed, 5 survived; pins to add in the next test touch of the module, none written): (1) `synchronize` widened to `opened`: assert an opened and a reopened payload with a row give 0 events (test_6); (2) ` and not draft` removed: new test, a synchronize of a mergify/merge-queue draft (title `merge queue: embarking #N`) gives 0 events and does not move pr_head; (3) `n > 0` to `n >= 0`: PR number 0 with a row gives 0 events (test_4); (4) `forced is True` to `bool(forced)`: `"forced": "yes"` and `1` give forced False (test_8); (5) `actor=sender` to `actor=None`: assert the event actor is the payload sender (test_1). Not checked: that the five mutants were rerun on #334 head.
- [ ] P9a-13 hourly head read writes PR_HEAD_CHANGED: the hourly read of an open PR (live_reads.mergeable_items via collector.rest_pr_item, collector.py:310-315 on main: action is closed for a merged PR, else None, so no event; rest_pr_item is reached from live_reads.py:43 only for dirty queued PRs) gives a PR_HEAD_CHANGED fact with the same key (pr:<n>:head:<sha>) and fields as P9a-12 when the head differs from the last head seen, so a head moved between two syncs is caught. DEPENDS ON P9a-12. LIMITS: offline fixtures; not run against a real PR read; no read order (P7-06c). Done: none yet (row only).
- [ ] P9a-14 new live_reads.head_items(c, repo, prs, saved) feeds the hourly open-PR list (already read, 0 extra calls: hourly.py _open_prs) to the collector as rest_pr_item, before mergeable_items, and saves the last head per open PR in the state file (state heads), behind --head-feed, default OFF; a failed list read is NOT CHECKED, no fact; same key pr:<n>:head:<sha> as P9a-12. DEPENDS ON P9a-12, P9a-13. Done: none (row only, not built; false until its PR merges): tests.test_p9a_14_hourly_feed, 14 tests planned. LIMITS: offline fixtures; no real pulls read; hourly not installed on the tower; mergeable_items pins unchanged; an old state file without the heads map loads without error (first run: no fact) and a file with the map still loads in the current reader (test_14_state_file_compat planned); NOT CHECKED lines of the head feed are not logged (hourly.py:252-255 drops them today). SURVIVOR (mutation pass 28-11, 7 new mutants, 6 killed, 1 survived): live_reads.head_items `or pr.get("merged_at")` dropped is not killed (test_8 builds merged true only); pin in test_8: an open-state PR with merged_at set and merged false or absent gives no item and no heads entry.

Open question P9a-Q1 | OPEN | owner of the ruling: the plan owner | open question, not a build
- Question: owner and release on a LIVE new ticket. The live collector's TICKET_CREATED carries no owner and no release (collector.py:221 gives ticket, actor, evidence, title, body, labels, time only); the seed path does carry them (seed.py: release kept in the state, owner in the event body). So a ticket created live has neither in the ledger until something writes them.
- The plan owner's recommendation (27-11, relayed): the board is the truth for both; the hourly collector reads them from the board into the ledger as an event (P9a).
- Owner: the plan owner. Ruling: none yet. NOT CHECKED: the event name and shape, and how the board fields are read (no board transport on main).

## P9b Drift check, Keeper off · M + 7 days shadow · Builder Cap (moved from Wanda 27-11 03:10) · reader/tester Jarvis · needs: P9a, P10 · ASAP
Goal: Dum-E replaces Keeper. The Dum-E switch from Keeper runs in shadow first (kept by the design).
- [ ] P9b-01 Reused: TOWER ledger_guard.py pattern; Dropped: keeper*.py.
New:
- [ ] P9b-02 hourly drift check (board vs ledger, fix the board; alert on GitHub events never taken in).
- [ ] P9b-03 shadow run beside Keeper.
Done boxes:
- [ ] P9b-04 Done 1: 7 days of shadow with 0 unexplained diffs (drift log)
- [ ] P9b-05 Done 2: Keeper cron removed by Jarvis (housekeeping), one line to Alan.
- [ ] P9b-06 known-reasons table: engine/rules/known_reasons.json (id, cause, scope shadow or board, tickets, reason, proof, added, expires) gives `known` to compare_hour and `causes` to board_vs_ledger; every entry expires (life capped by MAX_LIFE_DAYS), an expired one is unexplained again and logs one line per Dubai day; the keeper_known rules win; the alias map stays in code. Done (built locally, not on any PR yet; passes false until its PR merges): tests.test_p9b_known_reasons, 14 tests, plus neighbours green. LIMITS: offline; the table decides no cause (entries come with a proof ticket, one change each); status/release board diffs stay unexplained; no replay; not run on the live box.
- [ ] P9b-07 size cap and rotation: the shadow file and the drift log rotate by Dubai day (<name>.<date>), a file is removed only when its newest record is older than RETAIN_DAYS (at least 7), a file over MAX_BYTES rotates with a suffix, and over the total cap with nothing old enough only a NOT CHECKED line is written (never delete); readers (drift_job._log_keys, clean_days_check) take all retained files. Done (planned, not on any PR yet; passes false until its PR merges): tests.test_p9b_log_rotation, 15 tests, shadow_sink LIMIT line replaced. LIMITS: offline, temp dirs, fixed clocks; no live disk, cron or flock proof; record contents unchanged; no archive off the box; run.log outside this row. Re-measure after the first 7 clean days: logrotate.py RETAIN_DAYS 14, MAX_BYTES 50 MB, MAX_TOTAL_BYTES 10 x MAX_BYTES are guesses, not measured; read real bytes/day, adjust one constant per PR.
- [ ] P9b-08 the shadow stage map is replayed from the shadow ledger file (event_log, all columns, ORDER BY ticket, seq; ts not used; ids and (ticket,seq) are unique in the source) through engine_gate.decide into a mkdtemp scratch copy removed in finally; the ledger is never written. No node, an unreadable or truncated file, or no event row = None = NOT CHECKED; an engine fault mid-fold (Unavailable, and ValueError/KeyError after the GAP-B fix) = None, never a partial or empty map. A rule-refused event is listed (drift log, one line, first 20) and the ticket keeps its last stage. Seed-only = has a SEEDED_FROM_OLD_LEDGER row and no engine state: left out of the map, known reason "seed only, no engine history" (a table or Keeper reason wins); the count line "history N, seed-only M" goes to the drift log. A ticket in one map only is a diff with None on the missing side.
- [ ] P9b-08c tests 12-22 of tests.test_p9b_shadow_replay (13 tests at cap-p9b-08t 546e8d25) and the open gaps. Tests: 12 order by seq not ts and a seq gap; 13 a duplicate id is ignored, not counted; 14 a truncated file is NOT CHECKED; 15 scratch removed when node fails; 16 two replays use different dirs; 17 hourly writes the refused line, capped at 20; 18 seed-only with a Keeper row is explained; 19 Keeper-only and shadow-only diffs; 20 a mid-fold Unavailable gives None; 21 a seed-only ledger is NOT CHECKED (GAP-A); 22 a ValueError mid-fold is NOT CHECKED (GAP-B). Fix for A (empty map = None) and B (ValueError/KeyError/TypeError mid-fold = whole replay None) is committed on branch cap-p9b-08t (da95651, after the tests aa4d94b; not on main, not on a PR). The delegate ruled 28-11: test_11 of tests/test_p9b_shadow_replay.py is edited (one history ticket added) and seed records are skipped before decide (gap E); that part of 08t is being finished (mutants, bundle) and is NOT committed at the time of this row. GAP-E (verified): SEEDED_FROM_OLD_LEDGER is not an event in rules/transitions.json (grep: 0 hits), so a seed record is rule-refused by the engine; the fix skips seed records before decide. GAP-C (open, a row, not built): shadow_replay.py copies the db and the -wal as two copies, not one snapshot; fix is one sqlite backup call (or a read-only uri connection) into the scratch, or NOT CHECKED; not run. GAP-D (open, LOW row, not built): SCRATCH_PATHS is a process global read as SCRATCH_PATHS[-1] (two threads could take each other's path); hourly is one thread; fix is a local variable. LIMITS: truncation of a valid db at a page boundary is not detected (only sqlite errors give NOT CHECKED); ticket text order puts '1046' before '999'. NOT CHECKED: a SIGKILL leaves the scratch dir, a torn WAL tail.
- [ ] P9b-S1 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. Board Status compare in drift.py:97 is case-sensitive and not pinned: mutant `have == want[field]` made lower-case survived. Add test_a_status_that_differs_only_in_case_is_a_diff to tests/test_p9b_drift_pins.py: board {"7": {"status": "2 build", "release": "v1.3"}} against ledger stage 2 release 1.3 gives one BOARD_SET order with value "2 Build" and one log line. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S2 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. Sink.run_record(now, exit_code) (shadow_sink.py:28-29) writes the exit it is given; the hourly script only passes 0, so a mutant writing 0 always survived. Add test_run_record_writes_the_exit_it_is_given to tests/test_p9b_shadow_sink.py: run_record(100, 2) on a temp file reads back {"exit": 2, "kind": "RUN", "now": 100}. The handover text cited shadow_sink.py:303, the file has 29 lines: cite corrected here. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S3 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): EQUIVALENT for production input, no pin (reach read at b224896, ~/ag/handover/p9b-s3-s8-reach.md): the `.replace("_", " ")` on the closed reason (drift.py:81) is dead for every value the one producer makes: hourly.py:121-124 builds `"closed " + stateReason.lower()` (open gives "open"); only not_planned has an underscore and CLOSED_REASONS (drift.py:46) answers it first, so the fallback is not run; mutant and code differ only for an invented string ("closed some_thing"), and only in log text (no order, key, diff or explained flag changes). A pin on the synthetic string would pin an input the transport never makes: not written. Open choice: delete the `.replace` step (dead code) or accept the survivor. NOT CHECKED: real GitHub stateReason answers (none read live; values from the hourly.py:103 docstring).
- [ ] P9b-S4 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. Transport.issue_states must leave a ticket that is not all digits out of the GraphQL query (hourly.py:104, `str(t).isdigit()`); mutant `list(tickets)` survived. Add test_a_non_numeric_ticket_is_not_in_the_query_and_the_digit_ones_are_read to tests/test_p9b_issue_states.py: ask ["12", "abc"] with a canned answer for i12 only, the posted query holds "i12:issue(number:12)" and no "abc", the result is the one for 12. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S5 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. An event created exactly at the read window start is kept (live_reads.py:72, `>= since`, since = now - 3600); mutant `> since` survived, so a fact on the boundary second would be lost between two hourly runs. Add test_an_event_exactly_at_since_is_taken_and_one_second_older_is_not to tests/test_p9b_live_reads.py (two issue events at since and since - 1, only the first becomes a fact). BUILT as its own tests-only PR: branch cap-p9b-s5-window-pin f0a2914a (tests only, 4 mutants), pending push (not on main).
- [ ] P9b-S6 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. The REST board failover with exactly 100 cards is NOT CHECKED (hourly.py:89, `len(body) >= 100`): a page of exactly 100 may be a cut board; mutant `> 100` survived (the existing test uses a short and a bigger page). Add test_4g_the_rest_failover_with_exactly_100_cards_is_not_read_and_99_is_ to tests/test_p9b_hourly.py: GraphQL failing, REST with 100 items gives board None, with 99 a board of 99. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S7 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. feed.run dates an event by the Keeper row's own time only when it is not after now (feed.py:64, `at <= int(now)`), else now; mutant dropping the check survived. Add test_35_a_row_time_ahead_of_now_is_dated_now_and_one_at_now_is_kept to tests/test_p9b_feed.py: rows at now + 1 and now both stored with time now, a row below now keeps its own time. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S8 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): REACHABLE: REAL_RELEASE needs at least one dot (seed.py:29); a bare release "1" or "13" is skipped unmutated (seed.py:85, reason text :86) but written to the shadow ledger with the mutant `(\.\d+)*` (seed.py:89 takes the release), where drift then orders BOARD_SET against "1". The drift half (drift.py:19) is already pinned by test_1b_a_card_with_no_real_release_has_no_alert_but_a_real_release_has (tests/test_p9b_drift.py:23-24); only the seed is open. Pin test_a_release_with_no_dot_is_not_a_real_release in tests/test_p9b_seed.py (pure seed.plan(): rows 2001 release "1", 2002 "13", 2003 "1.3" give todo [2003] and skipped [2001, 2002] with text "release '1' is not a real release"; green unmutated, red on the mutant; body in ~/ag/handover/p9b-s3-s8-reach.md). Planned in the one tests-only bundle with S1, S2, S4, S6, S7, S9, S10, after PR #334 and #335 land. NOT CHECKED: a bare number as a real release in the live old ledger (not on the box); the full suite on the pin. Done: none yet (pin not committed).
- [ ] P9b-S9 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. The seeded title, owner and hold text is cut at MAX_TEXT = 300 characters (seed.py:35, applied at :46); mutant with 3000 survived. Add test_a_title_longer_than_300_characters_is_cut_to_300 to tests/test_p9b_seed_fix.py: a 301-character row title, apply, the stored seed title has length 300 and equals the first 300. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
- [ ] P9b-S10 Survivor of the P9b mutation pass 28-11 (origin/main 797af99, 76 mutants, 10 survived all p9b tests and the drift neighbours): the code is right today, the pin is missing; tests first, see the named test fail on the mutant, then pass on the current code; no fix built. A draft release with action published is not RELEASE_PUBLISHED (collector.py:256, `r.get("draft")`): the existing draft case uses action created, so the draft flag itself is never what refuses it; mutant dropping `r.get("draft")` survived. Add test_a_draft_release_with_action_published_is_not_published to tests/test_p9b_collector_issues.py: release(action="published", draft=True) gives no event. Planned as ONE tests-only bundle after PR #334 and #335 land. Done: none yet (row only).
Status 27-11 04:1x: slices 1 (PR 14), 2 (PR 15, hourly job) and 3 (PR 16, collector issues and release) merged, fixtures only. LIMIT of slice 3 (Jarvis read 03:46): a prerelease also gives RELEASE_PUBLISHED with prerelease True, so the engine rows for duty 9 must read that flag; an opened issue with no created_at gives TICKET_CREATED with time None; closed, reopened, transferred and label-only issue changes are not collected. Still open: the real board and GitHub transport, the shadow sink, the 7 days.

## P10 Board and panel views unchanged · M · Builder Parker · reader/tester Stark · needs: P2 (P9a for live)
Goal: same pages, new source.
- [ ] P10-01 Reused: readapi.py, TOWER facts_build.py, views_check.py (changes).
New:
- [ ] P10-02 views built from the read API.
- [ ] P10-03 panel sections exactly as today (one line per check: pass / fail / not checked, head, time).
- [ ] P10-04 board Status/Release written only by Dum-E's mirror.
Done boxes:
- [ ] P10-05 Done 1 (done.json D1): `views_check.py` exit 0 on the new source
- [x] P10-06 Done 2 (done.json D2): a side-by-side of 20 rows shows the same fields.
- [x] P10-07 Done 3 (done.json D3): the panel has one line per check (pass / fail / not checked, head, Dubai time) built from QA_CHECK_RESULT events the REAL writer path wrote (qa.ci_result, qa._env, the gateway). Proved on a small ledger by tests.test_p10_real_events -k test_a_real_ci_pass; the REAL-VIEW part (the same lines on the views built from the tower's ledger) waits for the first real QA_CHECK_RESULT in that ledger: until then a ticket with no check event shows "not checked" (views_build.NC; tests.test_p10_k4_fresh_27_11 test_d3), never a pass.
- [ ] P10-08 Done 9 (done.json D9): the panel history lists MERGE_DEQUEUED and MERGE_INTERRUPTED (views_build.HISTORY_EVENTS), with actor and Dubai time, and a hold in history, for a ticket whose events came from the engine's merge path. Proved on a small ledger by tests.test_p10_k4_fresh_27_11 -k test_d9 (exists on main; run by me 27-11: 1 test OK). REAL-VIEW part: waits for the first such event in the tower ledger (collector P9a): until then the history shows none, never a made-up line.
- [x] P10-09 Done 11 (done.json D11): release rows carry the owner of a passed entry check (BUILD_ENTRY_CHECKED pass) or of a later BUILD_REASSIGNED, kept after QA and merge. Proved on a small ledger by tests.test_p10_real_events -k test_the_owner_of_a_passed_entry_check; REAL-VIEW part: the owner column of the 535-row release view is empty for 398 rows today (read 27-11 ~16:54, owner empty 398, hold 7) because the tower ledger holds no claim events for them: filling it needs real claim events, not a view change.

## P11 Cutover (CP) · S · Builder Stark (coordination Wanda; Keeper cron Jarvis) · reader/tester Wanda · needs: all above (incl. P9a and P9b, on hold)
Goal: the new ledger is the truth.
- [ ] P11-01 Reused: importer.py (changes: TICKET_CREATED only, no old-stage mapping, legacy code deleted).
New:
- [ ] P11-02 rebuild the ledger.
- [ ] P11-03 every Active Sprint item starts at 0 Backlog.
- [ ] P11-04 switch.
- [ ] P11-05 old NATS ledger read-only. No cutover rehearsal and no engine shadow run (cut by the design); the one release-cut rehearsal of P8 D8 (non-v tag) is allowed by the 27-11 ruling; it writes a real `rehearsal-<n>` ref and a real draft release, only publish is blocked, no done.json tick by the builder.
Done boxes:
- [ ] P11-06 Done 1: the live import gives the same row count as the Active Sprint list
- [ ] P11-07 Done 2: `rebuild` equals live
- [ ] P11-08 Done 3: Alan signs the cutover.
- [ ] P11-12 New: percent-encode the path in every sqlite `file:` URI built by string join (LOW, read of merged PRs 326/332; which finding belongs to which PR NOT CHECKED). Sites: ledger_check.py:27, cutover_day.py:169 (`_row_count`) and :203 (the b5 open), seed.py:100; correct patterns already in sweep.py:143 and readapi.py:184. Done 1: a ledger whose path holds `?`, `#` or `%` is opened by all four, test engine/tests/test_p11_uri_path_escape.py::UriPathEscape fails on origin/main and passes after (a decoy file at the decoded name). Done 2: no `"file:" + path` or `f"file:{path}` is left in engine/ (grep). Fix: one helper, e.g. bifrost/dburi.py ro_uri(path, immutable=False). LIMITS: only the URI string changes, the open mode stays; cutover_day.py must still import as a script; Linux paths only. NOT CHECKED: that the unescaped path fails in practice (nothing was run).
- [ ] P11-13 New: a test that separates `immutable=1` from `mode=ro` in ledger_check._open_ro (LOW, read of a merged PR). The test at test_p11_a4_ledger_checks.py:326 passes through the explicit -wal refusal (ledger_check.py:22-24) that runs before the connect, so it needs neither flag. Done 1: class OpenModes in test_p11_a4_ledger_checks.py has one test that fails when `immutable=1` is dropped (the directory listing changes) and one that fails when `mode=ro` is dropped (a write is accepted), each proved by a run against a copy with that one flag removed (run lines in the PR). LIMITS: test only; sqlite version recorded in the PR; cutover_day.py:203 uses immutable=1 alone and is not covered. NOT CHECKED: whether NoSideFiles (:298-323) goes red without immutable=1 (nothing was run).
- [ ] P11-14 New: the argparse description of engine/tools/cutover_day.py names step B6 (LOW, read of a merged PR). The description (:367) and the docstring line 1 name B3, B5 and C2-C3 only and list B6 as people-only, while the b6-count-check command exists (:369, function :190); `writes only under --work` is also wrong for b6-count-check, c1-check, c4-check. Done 1: `cutover_day.py --help` contains "B6" and "b6-count-check"; test engine/tests/test_p11_b6_count_check.py::HelpNamesB6 fails on origin/main. Done 2: docstring line 1 says B6 is partly here (the count only) and partly by eye. LIMITS: text only, no behaviour change. NOT CHECKED: whether --help already shows B6 through the subcommand list (not run).

Open question P11-Q1 | OPEN | owner of the ruling: the coordination lead, then the owner if it is sent up
- Question: the engine numbers stages 0..7 (xstate/core.mjs:1195 MIGRATED `mapped`, common.py STAGE_NAMES); the ledger and rules/transitions.json number 0..6; bifrost#90 (seed.py STAGE_MAP) maps old 5,6 -> 4, 7 -> 5, 8 -> 6. importer.py (24-11 numbering: 5/6 -> 5 or 4, 7 -> 6, 8 -> 7) is deleted by bifrost#8 (held), so it is no longer the question (coordination-lead ruling 27-11 16:47: do nothing, #8 deletes it).
- (b) Does the engine keep its 8-stage numbering, or match the ledger's 7 stages? If it matches, core.mjs:1195 and STAGE_NAMES change in their own ticket, with tests first.
- (c) Old stage 4 (In reads): stays 4 (as seed.py has it) or becomes 3 (QA)?
- (d) "Old 5 and 6 both -> 4" has no written source (head-role read of #90, 16:36: bifrost-lite-proposal says 5 Ready to merge, 6 Merged). A source must be written before cutover.
- NOT CHECKED: ~40 test files that pin importer values; cutover.py; live rows already imported with the 24-11 numbers.

Open question P11-Q2 | ANSWERED | owner of the ruling: the plan owner | open question, not a build
- Question: Active Sprint import starts every ticket at stage 0 although 7 of the 33 Active Sprint rows are old Merge ready / Merged / Released. Facts from the plan owner 27-11 17:15, NOT re-measured here: 7 of the 33 rows are old Merge ready, Merged or Released; the import (`bifrost.cutover`, docs/p11-cutover/steps.md B4) writes all of them at stage 0.
- What the code does (read 27-11 on origin/main): `bifrost/cutover.py` is NOT on main (it is in PR 8, held; steps.md line 45), so what it does with the stage of an imported row is NOT CHECKED. The plan text says stage 0 (P11-01 "no old-stage mapping", P11-03 "every Active Sprint item starts at 0 Backlog"). For comparison, the code on main that does read the old stage: importer.py:50 `stage_now` (24-11 numbering, deleted by PR 8) and seed.py:34 `STAGE_MAP` (old 5,6 -> 4, 7 -> 5, 8 -> 6; shadow ledger only). By that map the 7 rows would land at 4, 5 or 6 by their old column.
- (a) Keep all at stage 0 and let the stage-0 lint / ruling cycle run again for the 7.
- (b) Import the old stage with the 24-11 numbering (new 4 Ready to Merge, 5 Merged, 6 Released), with a test first.
- (c) Close or merge-check those 7 by hand before the import.
- Recommendation (a recommendation, not a ruling): (c), then (a) for what remains, so no row restarts the cycle after it is already merged or released. NOT CHECKED: the 7 rows themselves; whether the 24-11 numbering equals the ledger's (see P11-Q1).
- Owner: the plan owner. Ruling: the owner 28-11 ~11:00, on the question, reply "keep at stage 0 (recommended)" (relayed by the coordination lead, then the Head 13:12): the 7 old-merged Active Sprint rows stay at stage 0; P11-03 stands (option a; the recommendation above is superseded by this ruling).

## Cut from the plan (design, "Not in Bifrost 2.0")
Engine shadow run and cutover rehearsal (the P8 D8 release-cut rehearsal with a non-v tag is the one exception, ruling 27-11: it writes a real `rehearsal-<n>` ref and a real draft release, only publish is blocked, no done.json tick by the builder); nightly mutation sweeps and oracle; hostile tests on every read; the Mac 10-times repeat job; done-checks by hand for split rows; a second release suite on the cut commit; Argos screenshots; Python 3.9 test shards; Tests on every push to main.

## Risks
1. The 3,000 copied tests mostly cover the old 8-gate machine; once P2 replaces core.mjs the reusable share is the store layer. Keep a count of tests dropped per phase.
2. Dum-E is live tower code, not under git, built on NATS. The collector and drift work (P9a, P9b) are on hold, and every live stage exit depends on them: the longer the hold, the later P11. Only the Dum-E switch from Keeper runs in shadow (P9b).
3. P7, P8 and P12 need writes in the clark repo (Mergify config, tests.yml, release workflow, pre_ci.py): guarded files and Alan's go. Start that ask early or P12 and P7/P8 stall.
4. One Node version on every box (P0) touches the lead boxes; a box left on another version makes decide.mjs refuse there.

**Readers (Alan ~23:52):** Jarvis also reads: Stark's P1, P3, P6, P11 (instead of Wanda) plus second reads on P12 and P0.
