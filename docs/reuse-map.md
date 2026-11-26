# Bifrost 2.0: reuse map of the old engine

26-11-2026 Dubai. Sonnet helper for Wanda. Judged against docs/Bifrost 2.0 Framework Design.md (the spec, incl. Alan's ~23:40 changes). Revised 26-11-2026 to match the approved design (XState as a script per decision, old log versions deleted, cut on a Mergify-green sha, collector on hold).
Sources: OLD = `Bifrost Archive/engine/build/` (tree identical to bundle master 21c0664, checked with `diff -rq`); WIP = a wip/* branch of the bundle (BUILT NOT RUN per Hawkeye's stop note: **untested**); TOWER = `creaite@tower:~/wo/` (live, not under git); CLARK = `clark` origin/main 31104fa5c.
Verdicts: **AS IS** = reuse unchanged; **CHANGES** = reuse, then change in the phase named; **DROP** = not carried forward. "Baseline" = DROP but copied for now because copied code imports it; it goes in the phase named.
Every copied file and its origin: docs/copied-files.tsv (355 files).

## Store and ledger (Python, standard library, SQLite)
| Component | Origin | Verdict | Why / change | Phase |
|---|---|---|---|---|
| db.py (migrate in name order, one transaction per event) | OLD | AS IS | append + derived row in one transaction is what the design asks | P1 |
| migrations 0001-0007 (append-only triggers, rejected, outbox, gh_facts, work_state) | OLD | CHANGES | new 0008: states 0-6 + Reverted, Rework/hold sub-states, roles (builder, merge specialist, Dum-E, Alan), event id = source+source id UNIQUE, per-ticket seq for compare-and-append, inbox table; part columns left unused | P1 |
| envelope.py (bad envelope refused AND logged) | OLD | CHANGES | add design fields: event id, source, head sha, actor from login, Dubai time, result, evidence, OUTSIDE_PIPELINE | P1 |
| roles.py | OLD | CHANGES | role list of the new design | P1 |
| replay.py (fold + rebuild check) | OLD | AS IS | "state computed from events" + hourly self-check | P1 |
| ledger.py (submit, refuse, IR-3 key, busy retry, rebuild) | OLD | CHANGES | compare-and-append on ticket seq; Dum-E the only caller (IR-2) | P1 |
| common.py | OLD | CHANGES | new stage names; gate order and part text removed | P2 |
| importer.py (dry run / --apply, own file, never live) | OLD | CHANGES | cutover: Active Sprint rows become TICKET_CREATED at Backlog, no old-stage mapping (MIGRATED and legacy code deleted); no rehearsal | P11 |
| readapi.py (read-only HTTP, 503 on unreadable) | OLD | CHANGES | panel/board feed from the new ledger; same panel sections | P10 |
| cli.py (dry run default, exit codes, idempotency) | OLD | CHANGES | commands: pickup (Alan or Jarvis relay quoting Alan), hold, decision | P2 |

## State engine (XState v5.33.4, Alan 24-11)
| Component | Origin | Verdict | Why / change | Phase |
|---|---|---|---|---|
| package.json + lock (xstate 5.33.4 pinned, integrity hash) | OLD | AS IS | ruling stands; `engines` gets the one pinned Node version | P0 |
| worker.mjs + xengine.py (stateless JSON-lines adapter, snapshot in, snapshot out) | OLD | CHANGES | worker.mjs becomes `decide.mjs`, a script per decision (state + event on stdin, next state or refusal out; batch mode for replays), no long-lived worker; xengine.py calls it per decision and checks the pinned Node; event shape of the new design | P2 |
| machine.mjs (setup, refuse guard, persisted snapshot) | OLD | CHANGES | states from the design's transition list | P2 |
| generate.mjs (rules files -> machine config, nothing in code) | OLD | CHANGES | input = rules/transitions.json, not 8 gate files | P2 |
| routes.mjs (reachability, dead ends via xstate/graph) | OLD | CHANGES | event menu of the new states | P2 |
| diagram.mjs, diagram.py, diagrams/ (generated, never drawn) | OLD | CHANGES | regenerate from the new machine | P2 |
| core.mjs (gate regions, points, parts, derive) | OLD | DROP (baseline) | 8-gate/parts logic; replaced by the transition table | P2 |
| rulesets/*.json (8 gate files) + schema.json | OLD | DROP (baseline) | replaced by rules/transitions.json and rules/sweep.json | P2/P3 |
| rulesets.py (versioned, hashed rule file + validator) | OLD | CHANGES | validate the one sweep rules file (stage, hour, gather, act, verify, action) | P3 |
| scheduler.py (the only clock, returns envelopes, never writes) | OLD | CHANGES | becomes the hourly sweep driven by rules/sweep.json | P3 |
| lint.py (section hash v<8 hex>, voids) | OLD | CHANGES | Ready lint of the five-item section, hash + lock; legacy hash paths deleted (ledger rebuilt) | P4 |

## Tests and tooling
| Component | Origin | Verdict | Why / change | Phase |
|---|---|---|---|---|
| tests/ (258 test files + fixtures, helpers) | OLD | CHANGES | store tests stay; gate/parts tests pruned when P2 replaces the machine | P0-P2 |
| run_tests.py (osascript stub, unittest) | OLD | AS IS | | P0 |
| smoke.sh | OLD | CHANGES | reads /proc/loadavg (Linux) and old CHECKLIST.md; point at the new plan | P0 |
| 3 tests of old docs (test_box_1_1, test_checklist_json, test_2_15_loop_caps) | OLD | DROP | they test the old README table, CHECKLIST.json and old docs | - |
| CHECKLIST.md/json, STATE.md, CLAUDE.md, .doc/, docs/, archive/, data/ | OLD | DROP | old plan evidence | - |

## Tower and release tools
| Component | Origin | Verdict | Why / change | Phase |
|---|---|---|---|---|
| dume_consumer.py, dume_queue.py, dume_cli.py, dume_client.py, gh_shared.py (+ 26 dume tests) | TOWER | CHANGES | idempotent keyed GitHub writes = Dum-E's out side; add ledger append from the engine outbox; NATS stays or is replaced (decide in P1) | P1 |
| dume_keeper_poll.py | TOWER | CHANGES | base of the collector (ETag polling inside Dum-E); on hold (Alan 26-11) | P9a |
| ledger_guard.py | TOWER | CHANGES | pattern for "one write path"; retired with the NATS ledger; on hold (Alan 26-11) | P9b |
| dume_watch.py | TOWER | CHANGES | add: queue older than 15 min -> alert Wanda | P1 |
| done_check.py (--ref) | TOWER | CHANGES | run on the merge commit against the ticket's test cases, not a PR point map | P8 |
| ticket_lint.py | TOWER | CHANGES | rules source for the five-item Ready lint (engine lint.py holds the tested hash) | P4 |
| daily_cut.py (green sha pick from snapshot) | TOWER | CHANGES | cuts at 12:00 and 00:00 Dubai, >=5 user-visible; newest main sha green in a Mergify combined run (no Tests on push to main, no second release suite) | P8 |
| facts_build.py, views_check.py | TOWER | CHANGES | board/panel views kept; source switched to the new ledger | P10 |
| check_release_assets.py (+ test_release_assets.py) | CLARK | AS IS | called by the release script | P8 |
| keeper.py, keeper_p3.py, keeper_reads.py, keeper_router.py, keeper_snap.py | TOWER | DROP | Keeper is removed after the P9b shadow; collector + drift check replace it | P9b |
| ledger.py, ledger_cmds.py (NATS KV ITEMS) | TOWER | DROP | replaced by the event ledger; shadow until P11 | P11 |

## WIP branches (untested: BUILT NOT RUN). Port only after their own test list passes.
| Branch | What | Verdict | Phase |
|---|---|---|---|
| wip/x-ir2 f955c46 | IR-2 one write path | CHANGES (untested) | P1 |
| wip/m-ir8 1540275 | IR-8 future-dated events (300 s; design 10 min) | CHANGES (untested) | P1 |
| wip/y-ir16 136e7ed | IR-16 event id shape | CHANGES (untested) | P1 |
| wip/m-b314 b466d97 | escalation open/resolve events | CHANGES (untested) | P3 |
| wip/y-s311, y-s312, y-s313 | stall, stop, exemptions | CHANGES (untested) | P5 |
| wip/m-ir4 3575272 | IR-4 revert clears checks | CHANGES (untested) | P8 |
| wip/y-p2sl d654f79, wip/n-checks f8a5cd0 | CI events name the PR; check runs | CHANGES (untested) | P9a (on hold) |
| wip/n-q77 53dcccb, wip/n-h3 50685e6, wip/y-rt14 dd9d716 | Released only after the tag check; pull-back; p_tags.py | CHANGES (untested) | P8 |
| wip/n-e87 67f2419 | evidence pack per head | CHANGES (untested) | P6 |
| wip/n-parts, y-q61b, y-pp28, y-b23, n-q49/q51/q53/q55, m-q76b, n-q76, n-c1, n-gates, n-import, n-f4, y-f4b, m-ir910, y-w86, y-epb2, m-ir2, wip-3.8-3.9-parked | parts, points, 8 gates, marks, old importer, superseded | DROP | - |
| wip/n-q61, wip/stack-1 | already in master (4.3 order key; stack = master) | n/a (in the copy) | - |

## Counts
Component rows above (WIP excluded): AS IS 5, CHANGES 26, DROP 4, plus 2 baseline DROPs copied until P2. WIP: 36 branches: 14 CHANGES (untested, not copied), 20 DROP, 2 already in master.
