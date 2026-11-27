# Bifrost 2.0: implementation plan

**Revised 26-11-2026 to match the approved design; team split 26-11 ~23:40 (Alan)** (docs/Bifrost 2.0 Framework Design.md, approved by Alan 26-11; the design wins where this plan differs).
Change summary:
1. Pre-CI (`dev/tools/pre_ci.py`) is the Build verify step and the Build exit gate; CI no longer runs at Build exit. New phase P12 builds pre-CI and reshapes clark CI (named + affected tests per push, full suite once in the Mergify run, newest Python + 3.9 compile check, nightly in its own group, flaky-twice quarantine).
2. XState 5.33.4 runs as a script per decision (`node decide.mjs`, batch mode for replays), no worker; one pinned Node version on every box (new P0 task); Bifrost gets its own CI workflow; code for old engine log versions is deleted.
3. QA: the reader never reruns green tests, paperwork findings are notes, delta read on new commits, no read for a computed merge of main; results carry run id and finish time, newest per head wins; by-eye = fresh agent screenshots at 1400 and 900, no Argos.
4. Release: cuts at 12:00 and 00:00 Dubai only if at least 5 user-visible merges ("cut now" for hotfixes), on the newest sha green in a Mergify run; no Tests on push to main, no second release suite, no rehearsal, no engine shadow run; signing deferred. P7 owner: Thor and Vision (backup Jarvis).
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
Reused: engine/ as copied (OLD master 21c0664), run_tests.py, xstate lock.
New: .gitignore (node_modules, __pycache__); **Bifrost's own CI workflow** on Ubuntu (newest released Python, the pinned Node, `npm ci --ignore-scripts`, run_tests.py); agents never hand-run the engine suite; smoke.sh reads load on Linux and macOS and no longer names CHECKLIST.md; the 2 archive asserts and test_smoke_14 point at this repo's files.
**New task: choose and pin one Node version** (Wanda chooses, one line to Alan): recorded in `.nvmrc` and package.json `engines`; installed on the Mac, the tower and every lead box, and used by CI.
Done: (1) CI job on Ubuntu: `python3 run_tests.py` exit 0, 0 failed. (2) `bash engine/smoke.sh` prints `SMOKE OK`. (3) the 9 macOS-only failures (non-UTF-8 and over-long file names) pass on Ubuntu or are marked skip-on-darwin with the reason. (4) `node --version` gives the pinned version on the Mac, the tower, each lead box and in CI (output of each recorded).

## P1 Ledger, event store and the Dum-E gateway (CP) · L · Builder Stark · reader/tester Wanda · needs: P0
Goal: one append-only event ledger, one writer (Dum-E), nothing lost in an outage.
Reused: db.py, replay.py (as is); migrations, envelope.py, roles.py, ledger.py (changes); TOWER dume_consumer.py, dume_queue.py, dume_client.py, gh_shared.py, dume_watch.py; WIP x-ir2, m-ir8 (set to 10 min), y-ir16 (untested: run their tests first).
New: migration 0008 (states 0-6 + Reverted after release, Rework and hold sub-states, event id = source + source id UNIQUE, per-ticket seq, inbox table, new roles); event fields of the design (actor from login, Dubai time, result, evidence, OUTSIDE_PIPELINE; check results also carry run id and finish time); compare-and-append; outbox (engine orders) and inbox (raw GitHub events) replayed in order; backup + checksum after each write; hourly self-check (recompute and compare); queue older than 15 min alerts Wanda. **Delete the code for old engine log versions** (legacy hashes, MIGRATED, old envelope shapes): the ledger is rebuilt. Decide: Dum-E keeps NATS or reads the SQLite outbox directly (Wanda, one line to Alan). Built and tested in this repo; live Dum-E is not changed until P11.
Done: tests (1) the same event id twice → one row, second answer `duplicate`; (2) the same id with other content → refused, row in `rejected`; (3) append with a stale seq → refused, nothing written; (4) a writer that is not Dum-E → refused (IR-2); (5) event 11 min in the future → refused; (6) kill during replay → no half event; (7) `rebuild` of 10,000 events equals the live table; (8) outbox item older than 15 min → one alert line; (9) no reference to an old log version left (grep in the test). CI green.

## P2 State engine: the transition list, decide.mjs (CP) · L · Builder Cap · reader/tester Parker · needs: P1
Goal: every arrow of the design, and nothing else, decided by XState 5.33.4 run as a script per decision.
Reused: machine.mjs, generate.mjs, xengine.py, routes.mjs, diagram.mjs, common.py, cli.py (changes). Dropped here: worker.mjs (replaced by decide.mjs), core.mjs, rulesets/*.json (8 gate files), the gate and parts tests.
New: **`decide.mjs`**: Python calls `node decide.mjs` with the stored state and the event on stdin, gets back the next state or a refusal; a batch mode takes many events in one call for replays; no long-lived process. rules/transitions.json (one row per line of the design's transition list, incl.: PR_REVERTED on Merged → 2 Build with the original build lead on a fresh branch from main; DECISION_RECORDED "other route" → 0 Backlog as a new ticket by Wanda or Alan; Reverted after release + new ticket); unlisted engine move refused and logged; GitHub fact recorded with OUTSIDE_PIPELINE; HEAD_CHANGED voids that head's results, with CI rerun on every new head, a delta read only on the new commits, and no new read when the engine computes the head is only a merge of main; work-state active/hold/escalated; cli `pickup` (Alan, or a logged Jarvis relay quoting Alan).
Done: (1) one test per transition row, generated from the file: count = rows; (2) `node engine/xstate/routes.mjs` → every state reachable, the only end states are 6 Released and Reverted after release; (3) a move not in the file → `rejected` row, state unchanged; (4) hand merge in stage 2 → 5 Merged with OUTSIDE_PIPELINE; (5) diagram regenerated and equal to the checked-in file; (6) a batch of N events gives the same states as N single calls, and no node process is left running after a call; (7) xengine refuses to run on a Node version other than the pinned one.

## P3 Rules file and the hourly sweep (CP) · M · Builder Stark · reader/tester Wanda · needs: P2
Goal: one rules file drives every HOURLY_TICK; sweeps never write.
Reused: scheduler.py, rulesets.py (changes); WIP m-b314 escalation events (untested).
New: rules/sweep.json (stage, hour, gather, act, verify, action) for stages 0 (Active Sprint only), 2, 3, 4, 5; sweep output = envelopes handed to Dum-E; held rows get one daily "held N days" line; escalations to Wanda go to the retro feed by 04:00 (retro cut 05:00), Jarvis live only where the design says.
Done: (1) a rule changed in the file changes the tick with no code change (test); (2) the sweep module has no database write (test opens the db read-only); (3) Backlog row not in Active Sprint → no tick; (4) Build hour +2 with no movement → BUILD_REASSIGNED envelope; (5) retro feed file holds every escalation of a test day.

## P4 Ready check lint · M · Builder Wanda · reader/tester Cap · needs: P2 (P3 for the rungs)
Goal: the five-item section linted, hashed and locked.
Reused: lint.py (hash `v<8 hex>`; legacy hash paths deleted), TOWER ticket_lint.py (rule source).
New: lint of size S/M/L, no part sections, L has split note or links, 10-15 test cases each naming a test, risk from the fixed list; Sonnet assessment recorded as READY_ASSESSMENT_RESULT; failing items as a ticket comment via Dum-E; hash lock; body change in 1 → Backlog, in 2+ → BODY_CHANGED_IN_FLIGHT escalation.
Done: fixtures: 15 bodies (pass, each single failure) give the same result twice (deterministic); hash changes only when the five-item section changes; body edit in stage 1 → state 0 (test).

## P12 Pre-CI and clark CI reshape · L · Builder Parker · reader/tester Stark · needs: none (must finish before P5)
Goal: local green means CI green; CI runs only what a push needs; the full suite runs once, in the Mergify run.
Reused: CLARK `dev/tools/ci_scan.py`, `.github/workflows/tests.yml`, `.mergify.yml`, `dev/tools/shard_times.txt`.
New: **`dev/tools/pre_ci.py`** (one command under `loadgate.sh -p 70`, target under 5 minutes): (1) ci_scan; (2) the test-honesty script (no test deleted, no new skip or xfail, assert count in touched test files not lower) and the scope script (every changed file is one the ticket names); (3) the ticket's named tests; (4) the affected tests (test files for the changed files); (5) Python 3.9 compile check; (6) the smoke suite. Runs once per push; no `--repeat`/`--stress` loops except on a PR that fixes a flaky test; the load gate does not force starts outside a release; PR size logged, never blocks. **CI:** on each PR push only the named tests (fast job first) and the affected tests, on the newest Python plus the 3.9 compile check (no 3.9 shards); the full Ubuntu suite only in Mergify's combined run; **no Tests run on push to main**; the nightly in its own concurrency group (never cancelled) refreshes shard_times.txt; a named test that flakes twice is quarantined and filed as Tech Debt - Priority; Mac never blocks. Guarded workflow files: start the change early.
Done: (1) `pre_ci.py` on a fixture PR runs the six checks and records the result with the head sha; (2) a line 3.9 cannot parse fails the compile check; (3) fixture diffs: deleted test, added skip, fewer asserts, extra file → each fails alone; (4) a PR push runs only named + affected tests (run log); (5) a push to main starts no Tests run; (6) the nightly is not cancelled by a later push and commits a refreshed shard_times.txt; (7) a test failing twice as flaky is quarantined and a Tech Debt - Priority ticket is filed.

## P5 Build: entry, progress, exit (CP) · L · Builder Stark (moved from Wanda 27-11 02:00) · reader/tester Cap · needs: P3, P12 (P9a for live)
Goal: pickup to QA with measured progress and the stop rules.
Reused: WIP y-s311/s312/s313 stall and stop (untested).
New: six entry checks (queue order, dependencies merged, file clash against open PR diffs, freshness 7 days, one owner, hash match); branch order to Dum-E (`row-<id>` from latest main); build verify = pre-CI, at most 3 rounds; five measures by script every 2 h; +2 reassign, +4 or later stop (bundle, delete branch, back to 1; second stop → 0); 8 h hard stop; 3-round limit; exit check: done signal, named tests in the change, tests-first proof on the base sha, **pre-CI green on that exact head** (Ready for QA refused until it is), scan clean. **CI does not run at Build exit.** Until the hold on P9a is lifted, READY_FOR_QA and pre-CI results come from a recorded fixture stream.
Done: tests for each entry check failing alone; scripted repo fixture: no movement at +2 → reassign, again at +4 → BUILD_STOPPED with bundle file present; exit check refuses a PR whose named tests pass on base; exit check refuses a head with no green pre-CI record, and a head whose green pre-CI was on an older sha.

## P6 QA (CP) · M · Builder Stark · reader/tester Wanda · needs: P5
Goal: independent, script-decided QA on one head.
Reused: WIP n-e87 evidence pack (untested); the test-honesty and scope scripts from P12.
New: computed size (`git diff --shortstat`) and risk (paths) with RISK_RAISED; parallel starts on the done signal; read only for M or L or risk not "none" (declared or computed), a fresh Sonnet reader that never reruns tests green CI already shows (only to reproduce a suspected defect), paperwork findings recorded as notes that never cost a round; delta read on new commits; by-eye by a fresh agent with screenshots at 1400 and 900 only (no Argos); CI result lines from the collector with run id and finish time, newest per head wins; Mac result never blocks (Tech Debt - Priority, ledger release none).
Done: html change on a ticket declared "none" → RISK_RAISED, read and by-eye required; S ticket with risk "none" → no read; a late result from an older run does not overwrite a newer one on the same head; a computed merge-of-main head → CI reruns, no new read; QA_PASSED only when every blocking result is on the same head.

## P7 Ready to Merge, Mergify, Rework (CP) · M · Builder Cap (role owner Thor and Vision, backup Jarvis) · reader/tester Parker · needs: P6, P12
Goal: merges only through the queue; Rework lane with limits.
Reused: Mergify (approved 24-11), TOWER dume_consumer label ops.
New: `queue` label ordered by the engine, added by Dum-E; Mergify combined CI run = the full Ubuntu suite and the scan, once (Mac non-blocking); Mergify merges exactly the sha it tested; MERGE_FAILED → Rework; Rework touches only PR files, test-honesty again, CI on the fixed head, read of the fix diff only; FEATURE_CHANGE_NEEDED → hold until Wanda or Alan decides (back to build lead, or a new Backlog ticket); 24 h → Jarvis; over 5 in Rework → Jarvis. Mergify config in clark is a guarded file: Alan's go needed.
Done: on a test repo: green PR merged by Mergify at the tested sha, MERGED recorded with the merge sha; conflict → Rework; a fix touching a new file → refused.

## P8 Release automation and release check (CP) · M · Builder Parker · reader/tester Stark · needs: P7 (P9a for live)
Goal: two automated cuts a day and a provable Released.
Reused: CLARK check_release_assets.py (as is; 52 tests ran OK at origin/main 31104fa5c), TOWER daily_cut.py, done_check.py (`--ref`); WIP n-q77, n-h3, y-rt14, m-ir4 (untested).
New: one workflow at 12:00 and 00:00 Dubai, each only if at least 5 user-visible merges since the last release ("cut now" for hotfixes); no freeze; the newest main sha green in a **Mergify combined run** (no cut branch, no second run, no candidate tags); tag, Mac zip (never blocks), draft, asset check, publish as a full release; per row `git merge-base --is-ancestor <merge_sha> <tag>`; done_check on the merge commit at MERGED; Released, done-check failed + P0 ticket; Mac by-hand checks by Cap after publish, never block. Signing: not now (deferred). One release procedure written, the other three retired (Wanda, non-build item).
Done: (1) dry run at both times on a fixture repo: 4 user-visible merges → no cut, 5 → cut; (2) the cut picks the newest Mergify-green sha, never a sha without a Mergify run; (3) a row merged after the tagged sha stays 5 and is listed; (4) Mac job off, red or not finished → the tag is made, the draft WAITS for the zip (nothing drafted, nothing published), Tech Debt - Priority filed; a later run with the zip goes on. Ruling 27-11: the asset check asks every release for the zip, so there is no release without a download (this replaces "release published"); (5) `check_release_assets.py` exit 0 on the drafted release.

## P9a Dum-E collector core · M · Builder Wanda · reader/tester Cap · needs: P1, P2 · **hold lifted (Alan 26-11 23:44)**
On hold until Alan lifts it. While held: P5, P6, P8 and P10 use a recorded fixture stream; no phase goes live and P11 cannot start.
Goal: GitHub facts become engine events.
Reused: TOWER dume_keeper_poll.py (ETag polling), WIP y-p2sl / n-checks (untested).
New: collector for READY_FOR_QA, CI results per head (with run id and finish time), Mergify run results, pushes and force-pushes, merges, reverts linked to rows, tags; hourly catch-up read; every event keyed source + source id.
Done: recorded GitHub fixture stream replayed twice → identical ledger; a revert PR is linked to its row; a force-push gives HEAD_CHANGED.

## P9b Drift check, Keeper off · M + 7 days shadow · Builder Cap (moved from Wanda 27-11 03:10) · reader/tester Jarvis · needs: P9a, P10 · ASAP
Goal: Dum-E replaces Keeper. The Dum-E switch from Keeper runs in shadow first (kept by the design).
Reused: TOWER ledger_guard.py pattern; Dropped: keeper*.py.
New: hourly drift check (board vs ledger, fix the board; alert on GitHub events never taken in); shadow run beside Keeper.
Done: 7 days of shadow with 0 unexplained diffs (drift log); Keeper cron removed by Jarvis (housekeeping), one line to Alan.
Status 27-11 04:1x: slices 1 (PR 14), 2 (PR 15, hourly job) and 3 (PR 16, collector issues and release) merged, fixtures only. LIMIT of slice 3 (Jarvis read 03:46): a prerelease also gives RELEASE_PUBLISHED with prerelease True, so the engine rows for duty 9 must read that flag; an opened issue with no created_at gives TICKET_CREATED with time None; closed, reopened, transferred and label-only issue changes are not collected. Still open: the real board and GitHub transport, the shadow sink, the 7 days.

## P10 Board and panel views unchanged · M · Builder Parker · reader/tester Stark · needs: P2 (P9a for live)
Goal: same pages, new source.
Reused: readapi.py, TOWER facts_build.py, views_check.py (changes).
New: views built from the read API; panel sections exactly as today (one line per check: pass / fail / not checked, head, time); board Status/Release written only by Dum-E's mirror.
Done: `views_check.py` exit 0 on the new source; a side-by-side of 20 rows shows the same fields.

## P11 Cutover (CP) · S · Builder Stark (coordination Wanda; Keeper cron Jarvis) · reader/tester Wanda · needs: all above (incl. P9a and P9b, on hold)
Goal: the new ledger is the truth.
Reused: importer.py (changes: TICKET_CREATED only, no old-stage mapping, legacy code deleted).
New: rebuild the ledger; every Active Sprint item starts at 0 Backlog; switch; old NATS ledger read-only. No rehearsal and no engine shadow run (cut by the design).
Done: the live import gives the same row count as the Active Sprint list; `rebuild` equals live; Alan signs the cutover.

Open question P11-Q1 | OPEN | owner of the ruling: the coordination lead, then the owner if it is sent up
- Question: the engine numbers stages 0..7 (xstate/core.mjs:1195 MIGRATED `mapped`, common.py STAGE_NAMES); the ledger and rules/transitions.json number 0..6; bifrost#90 (seed.py STAGE_MAP) maps old 5,6 -> 4, 7 -> 5, 8 -> 6. importer.py (24-11 numbering: 5/6 -> 5 or 4, 7 -> 6, 8 -> 7) is deleted by bifrost#8 (held), so it is no longer the question (coordination-lead ruling 27-11 16:47: do nothing, #8 deletes it).
- (b) Does the engine keep its 8-stage numbering, or match the ledger's 7 stages? If it matches, core.mjs:1195 and STAGE_NAMES change in their own ticket, with tests first.
- (c) Old stage 4 (In reads): stays 4 (as seed.py has it) or becomes 3 (QA)?
- (d) "Old 5 and 6 both -> 4" has no written source (head-role read of #90, 16:36: bifrost-lite-proposal says 5 Ready to merge, 6 Merged). A source must be written before cutover.
- NOT CHECKED: ~40 test files that pin importer values; cutover.py; live rows already imported with the 24-11 numbers.

## Cut from the plan (design, "Not in Bifrost 2.0")
Engine shadow run and cutover rehearsal; nightly mutation sweeps and oracle; hostile tests on every read; the Mac 10-times repeat job; done-checks by hand for split rows; a second release suite on the cut commit; Argos screenshots; Python 3.9 test shards; Tests on every push to main.

## Risks
1. The 3,000 copied tests mostly cover the old 8-gate machine; once P2 replaces core.mjs the reusable share is the store layer. Keep a count of tests dropped per phase.
2. Dum-E is live tower code, not under git, built on NATS. The collector and drift work (P9a, P9b) are on hold, and every live stage exit depends on them: the longer the hold, the later P11. Only the Dum-E switch from Keeper runs in shadow (P9b).
3. P7, P8 and P12 need writes in the clark repo (Mergify config, tests.yml, release workflow, pre_ci.py): guarded files and Alan's go. Start that ask early or P12 and P7/P8 stall.
4. One Node version on every box (P0) touches the lead boxes; a box left on another version makes decide.mjs refuse there.

**Readers (Alan ~23:52):** Jarvis also reads: Stark's P1, P3, P6, P11 (instead of Wanda) plus second reads on P12 and P0.
