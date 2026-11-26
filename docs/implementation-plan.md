# Bifrost 2.0: implementation plan

26-11-2026 Dubai. Sonnet helper for Wanda. Spec: docs/Bifrost 2.0 Framework Design.md (incl. Alan's ~23:40 changes). Reuse: docs/reuse-map.md; copied files and origins: docs/copied-files.tsv.
Owner of every approval: Alan. Roles: **builder** (lead + builder agent), **Wanda** (tooling, ledger, Dum-E), **merge specialist** (FDE + DevOps; backup Jarvis).
Sizes: S = under a day, M = 1-2 days, L = 3-5 days (one builder). **CP** = on the critical path.
Critical path: **P0 → P1 → P2 → P9a → P5 → P6 → P7 → P8 → P11**. P3, P4 and P10 run beside it.
Rule for every phase: tests first, failing on the base; a box is done only with the command, its output and the head sha.

## Baseline (26-11, copied, nothing changed but paths)
`cd engine && python3 run_tests.py` on macOS, Python 3.14.8, node 26.8.2, xstate 5.33.4 from the lock: see README "Test baseline". Failures are old-plan files not copied and macOS file-name limits; none is in store logic.

## P0 Repo and CI (CP) · S · Wanda · needs: none
Goal: the repo builds and tests the same way on every machine.
Reused: engine/ as copied (OLD master 21c0664), run_tests.py, xstate lock.
New: .gitignore (node_modules, __pycache__); CI job on Ubuntu (Python 3.12, node 20, `npm ci --ignore-scripts`, run_tests.py); smoke.sh reads load on Linux and macOS and no longer names CHECKLIST.md; the 2 archive asserts and test_smoke_14 point at this repo's files.
Done: (1) CI job on Ubuntu: `python3 run_tests.py` exit 0, 0 failed. (2) `bash engine/smoke.sh` prints `SMOKE OK`. (3) the 9 macOS-only failures (non-UTF-8 and over-long file names) pass on Ubuntu or are marked skip-on-darwin with the reason.

## P1 Ledger, event store and the Dum-E gateway (CP) · L · builder + Wanda · needs: P0
Goal: one append-only event ledger, one writer (Dum-E), nothing lost in an outage.
Reused: db.py, replay.py (as is); migrations, envelope.py, roles.py, ledger.py (changes); TOWER dume_consumer.py, dume_queue.py, dume_client.py, gh_shared.py, dume_watch.py; WIP x-ir2, m-ir8 (set to 10 min), y-ir16 (untested: run their tests first).
New: migration 0008 (states 0-6 + Reverted after release, Rework and hold sub-states, event id = source + source id UNIQUE, per-ticket seq, inbox table, new roles); event fields of the design (actor from login, Dubai time, result, evidence, OUTSIDE_PIPELINE); compare-and-append; outbox (engine orders) and inbox (raw GitHub events) replayed in order; backup + checksum after each write; hourly self-check (recompute and compare); queue older than 15 min alerts Wanda. Decide: Dum-E keeps NATS or reads the SQLite outbox directly (Wanda, one line to Alan).
Done: tests (1) the same event id twice → one row, second answer `duplicate`; (2) the same id with other content → refused, row in `rejected`; (3) append with a stale seq → refused, nothing written; (4) a writer that is not Dum-E → refused (IR-2); (5) event 11 min in the future → refused; (6) kill during replay → no half event; (7) `rebuild` of 10,000 events equals the live table; (8) outbox item older than 15 min → one alert line. `python3 run_tests.py` exit 0.

## P2 State engine: the transition list (CP) · L · builder · needs: P1
Goal: every arrow of the design, and nothing else, in the XState machine.
Reused: machine.mjs, generate.mjs, worker.mjs, xengine.py, routes.mjs, diagram.mjs, common.py, cli.py (changes). Dropped here: core.mjs, rulesets/*.json (8 gate files), the gate and parts tests.
New: rules/transitions.json (one row per line of the design's transition list, incl.: PR_REVERTED on Merged → 2 Build with the original build lead on a fresh branch from main; DECISION_RECORDED "other route" → 0 Backlog as a new ticket by Wanda or Alan; Reverted after release + new ticket); unlisted engine move refused and logged; GitHub fact recorded with OUTSIDE_PIPELINE; HEAD_CHANGED voids that head's results; work-state active/hold/escalated; cli `pickup` (Alan, or a logged Jarvis relay quoting Alan).
Done: (1) one test per transition row, generated from the file: count = rows; (2) `node engine/xstate/routes.mjs` → every state reachable, the only end states are 6 Released and Reverted after release; (3) a move not in the file → `rejected` row, state unchanged; (4) hand merge in stage 2 → 5 Merged with OUTSIDE_PIPELINE; (5) diagram regenerated and equal to the checked-in file.

## P3 Rules file and the hourly sweep · M · builder · needs: P2
Goal: one rules file drives every HOURLY_TICK; sweeps never write.
Reused: scheduler.py, rulesets.py (changes); WIP m-b314 escalation events (untested).
New: rules/sweep.json (stage, hour, gather, act, verify, action) for stages 0 (Active Sprint only), 2, 3, 4, 5; sweep output = envelopes handed to Dum-E; held rows get one daily "held N days" line; escalations to Wanda go to the retro feed by 04:00, Jarvis live only where the design says.
Done: (1) a rule changed in the file changes the tick with no code change (test); (2) the sweep module has no database write (test opens the db read-only); (3) Backlog row not in Active Sprint → no tick; (4) Build hour +2 with no movement → BUILD_REASSIGNED envelope; (5) retro feed file holds every escalation of a test day.

## P4 Ready check lint · M · builder · needs: P2 (P3 for the rungs)
Goal: the five-item section linted, hashed and locked.
Reused: lint.py (hash `v<8 hex>`), TOWER ticket_lint.py (rule source).
New: lint of size S/M/L, no part sections, L has split note or links, 10-15 test cases each naming a test, risk from the fixed list; Sonnet assessment recorded as READY_ASSESSMENT_RESULT; failing items as a ticket comment via Dum-E; hash lock; body change in 1 → Backlog, in 2+ → BODY_CHANGED_IN_FLIGHT escalation.
Done: fixtures: 15 bodies (pass, each single failure) give the same result twice (deterministic); hash changes only when the five-item section changes; body edit in stage 1 → state 0 (test).

## P9a Dum-E collector core (CP, brought forward) · M · Wanda · needs: P1, P2
Goal: GitHub facts become engine events (needed by P5 and P6).
Reused: TOWER dume_keeper_poll.py (ETag polling), WIP y-p2sl / n-checks (untested).
New: collector for READY_FOR_QA, CI results per head (with run id), pushes and force-pushes, merges, reverts linked to rows, tags; hourly catch-up read; every event keyed source + source id.
Done: recorded GitHub fixture stream replayed twice → identical ledger; a revert PR is linked to its row; a force-push gives HEAD_CHANGED.

## P5 Build: entry, progress, exit (CP) · L · builder · needs: P3, P9a
Goal: pickup to QA with measured progress and the stop rules.
Reused: WIP y-s311/s312/s313 stall and stop (untested).
New: six entry checks (queue order, dependencies merged, file clash against open PR diffs, freshness 7 days, one owner, hash match); branch order to Dum-E (`row-<id>` from latest main); five measures by script every 2 h; +2 reassign, +4 or later stop (bundle, delete branch, back to 1; second stop → 0); 8 h hard stop; 3-round limit; exit check incl. tests-first proof on the base sha.
Done: tests for each entry check failing alone; scripted repo fixture: no movement at +2 → reassign, again at +4 → BUILD_STOPPED with bundle file present; exit check refuses a PR whose named tests pass on base.

## P6 QA scripts · M · builder · needs: P5
Goal: independent, script-decided QA on one head.
Reused: WIP n-e87 evidence pack (untested).
New: test-honesty script (no test deleted, no new skip/xfail, assert count not lower); scope script; computed size (`git diff --shortstat`) and risk (paths) with RISK_RAISED; parallel starts; Mac result never blocks (Tech Debt - Priority, ledger release none).
Done: fixture diffs: deleted test, added skip, fewer asserts, extra file → each fails alone; html change on a ticket declared "none" → RISK_RAISED, by-eye required; QA_PASSED only when every blocking result is on the same head.

## P7 Ready to Merge, Mergify, Rework · M · merge specialist · needs: P6
Goal: merges only through the queue; Rework lane with limits.
Reused: Mergify (approved 24-11), TOWER dume_consumer label ops.
New: `queue` label ordered by the engine, added by Dum-E; Mergify combined CI (Ubuntu + scan, Mac non-blocking); MERGE_FAILED → Rework; Rework touches only PR files, test-honesty again, read of the fix diff; FEATURE_CHANGE_NEEDED → hold until Wanda or Alan decides (back to build lead, or a new Backlog ticket); 24 h → Jarvis; over 5 in Rework → Jarvis. Mergify config in clark: a guarded file, Alan's go needed.
Done: on a test repo: green PR merged by Mergify, MERGED recorded with the merge sha; conflict → Rework; a fix touching a new file → refused.

## P8 Release automation and release check (CP) · L · Wanda + builder · needs: P7, P9a
Goal: two automated cuts a day and a provable Released.
Reused: CLARK check_release_assets.py (as is; 52 tests ran OK at origin/main 31104fa5c), TOWER daily_cut.py, done_check.py (`--ref`); WIP n-q77, n-h3, y-rt14, m-ir4 (untested).
New: one workflow at 12:00 and 00:00 Dubai, only if at least 5 user-visible merges since the last release ("cut now" for hotfixes); newest main sha with a green Ubuntu run; tag, Mac zip (never blocks), draft, asset check, publish as a full release; per row `git merge-base --is-ancestor <merge_sha> <tag>`; done_check on the merge commit at MERGED; Released, done-check failed + P0 ticket; one release procedure written, the other three retired (Wanda).
Done: (1) dry run at both times on a fixture repo: 4 user-visible merges → no cut, 5 → cut; (2) a row merged after the tagged sha stays 5 and is listed; (3) Mac runner off → release published, Tech Debt - Priority filed; (4) `check_release_assets.py` exit 0 on the drafted release.

## P9b Drift check, Keeper off · M · Wanda · needs: P9a, P10
Goal: Dum-E replaces Keeper.
Reused: TOWER ledger_guard.py pattern; Dropped: keeper*.py.
New: hourly drift check (board vs ledger, fix the board; alert on GitHub events never taken in); shadow run beside Keeper.
Done: 7 days of shadow with 0 unexplained diffs (drift log); Keeper cron removed by Jarvis (housekeeping), one line to Alan.

## P10 Board and panel views unchanged · M · Wanda · needs: P2, P9a
Goal: same pages, new source.
Reused: readapi.py, TOWER facts_build.py, views_check.py (changes).
New: views built from the read API; panel sections exactly as today; board Status/Release written only by Dum-E's mirror.
Done: `views_check.py` exit 0 on the new source; a side-by-side of 20 rows shows the same fields.

## P11 Cutover · M · Wanda + Jarvis · needs: all above
Goal: the new ledger is the truth.
Reused: importer.py (changes: TICKET_CREATED only, no old-stage mapping).
New: rebuild the ledger; every Active Sprint item starts at 0 Backlog; rehearsal on a copy; switch; old NATS ledger read-only.
Done: rehearsal and live import give the same row count as the Active Sprint list; `rebuild` equals live; Alan signs the cutover.

## Risks
1. The 3,000 copied tests mostly cover the old 8-gate machine; once P2 replaces core.mjs the reusable share is the store layer. Keep a count of tests dropped per phase.
2. Dum-E is live tower code, not under git, built on NATS; making it the only ledger writer touches a live system. P1 and P9b must run in shadow first.
3. P7 and P8 need writes in the clark repo (Mergify config, release workflow): guarded files and Alan's go. Start that ask early or P7/P8 stall.
