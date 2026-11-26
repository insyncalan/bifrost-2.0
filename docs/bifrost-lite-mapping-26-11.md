# Bifrost Lite: full mapping (KEEP / MERGE / DROP)

26-11-2026 19:54 Dubai. Sonnet helper for Wanda. Read only; companion to bifrost-lite-proposal-26-11.md.
Verdicts: KEEP = stays as is. MERGE = folds into the named Lite item. DROP = goes. "needs Human" = the drop or merge reverses a Human ruling.
Lite items: G1 READY (Backlog to Ready), G2 PR GREEN (PR open to Ready to merge), G3 DONE/RELEASE (Merged to Released), A1 one age alert per stage, DOOR (engine identity and one write path).

Sources and short names used below:
- GATES = S.H.I.E.L.D/bifrost-2.0/engine/build/rulesets/*.json (8 gate files + schema.json).
- PLAN-N = .scratch/Bifrost 2.0/.doc/bifrost-2.0-build-plan-24-11.md (named file, 110 boxes, line numbers cited).
- PLAN-R = the repo copy at commit 21c0664, docs/bifrost-2.0-build-plan-24-11.md (153 boxes; the only copy with Phase 10 and boxes 3.14, 7.9-7.14, X.13, X.14).
- REG = .scratch/Bifrost 2.0/.doc/Fable Fix Plan/findings-register-26-11.json (162 rows, 31 cutover_gate).
- RUL = .doc/alan-rulings-26-11-1305.md. RULES = scratchpad rules-v216/RULES.md (v2.16). DEV = ~/wo/DEV-RULES-13.md.
- STOP = 21c0664:docs/stop-note-hawkeye-26-11.md.

## 1. Gates (8 to 3)

| id | what it is | verdict | merged into | reason |
|---|---|---|---|---|
| LINT (0-1) | ticket body hash, REVIEW APPROVE stamp, PM Ready check; 5 void lines | MERGE | G1 | Ready check becomes the one intake gate; body locked after Ready |
| BUILDER (1-2) | Head signs BUILDER_ASSIGNED with points hash; stall timers, circuit breaker | MERGE | G1 | the owning lead signs at Ready; no separate assignment gate; timers go to A1 |
| CI_SCAN (2-3) | green ci_scan on head, draft point map, tests red on main; 6 void lines | MERGE | G2 | scan and named tests are CI checks on the exact head |
| PT_MAP_CI (3-4) | point-map, Tests passed, closes-guard, test-exists, nocards, size band | MERGE | G2 | same checks, one gate; size measured by CI from the diff |
| READ (4-5) | READ <PR> <sha8> APPROVE by non-builder; 8 void lines | MERGE | G2 | one independent read on the exact head |
| MERGE_ARGOS (5-6) | required checks + Scan + clean + read, --match-head-commit, part x of y | MERGE | G2 + merge queue | G2 green = Ready to merge; Mergify merges; part x of y dropped (see 4) |
| DONE (6-7) | PM done-check, per-point merged_in_pr and acceptance_verified_sha | MERGE | G3 | criteria checked against the merged head; automatic for single-PR rows (RUL:136, answer 14) |
| TAG (7) | tag matches exact release, tag-tree check, report-only first two cuts | MERGE | G3 | tag must match release; report-only count of cuts kept (RUL:25, answer 55) |
| stage 5 derived (PLAN-N:106) | stage 5 computed, never typed | KEEP | G2 | stage 5 = G2 passed (RUL:47, answer 76) |
| void lines | 47 voided_by, 18 not_voided_by, 6 entry_refusals across the 8 files | MERGE | G1-G3 files | each Lite file names who may send each void (IR-11) |

## 2. Plan boxes (PLAN-R 153 to Lite 85)

| id | what it is | verdict | merged into | reason |
|---|---|---|---|---|
| P0 (16 boxes) | design sign-off, D1-D9 | MERGE | L1 one Lite sign-off | 15 boxes close into one Human sign-off of Lite |
| 1.1-1.2, 1.4-1.11 | build area, SQLite schema, append-only, rebuild, envelope, roles, scheduler, work_state | KEEP | - | the store and the single truth stay |
| 1.3 (PLAN-N:84) | row fields incl. partial, part_x, part_y, follow_up_id | MERGE | 1.3 | keep points/hash fields; part fields go with parts |
| 1.12 (PLAN-N:93) | set_hold, clear_hold, set_waiting_on | MERGE | one hold flag with reason | waiting is a hold with a reason; exempt from A1 |
| 2.1, 2.2 | LINT, BUILDER files | MERGE | G1 | see section 1 |
| 2.3, 2.4, 2.5, 2.6, 2.7, 2.14 | CI_SCAN, PT_MAP_CI, READ, derived 5, MERGE_ARGOS, head change returns to 4 | MERGE | G2 | new commit = rerun |
| 2.8, 2.9 | DONE, TAG files | MERGE | G3 | see section 1 |
| 2.10 | "any change voids the gate" tests | KEEP | - | one test per void line of 3 files |
| 2.11 (PLAN-N:111) | Part-of PR merges only if follow-up exists | DROP | - | no parts; reverses rulings 81, 82, 87, 88 (RUL:57-66, 161, 166), needs Human |
| 2.12 (PLAN-N:112) | PR title "Row <id> part x of y" check | DROP | - | reverses ruling 48 (RUL:18), needs Human |
| 2.13 | fold to stages 0-7 | KEEP | - | done; numbering stays |
| 2.15 (PLAN-N:115) | loop caps on stage 5 | DROP | A1 | reverses loop-caps approval 24-11 ~15:45 and answers 51, 70 (RUL:21, 40), needs Human |
| 3.1, 3.2, 3.4, 3.5, 3.6 | per-stage assign / count / 4-8-12 h / Merged 4-8-10 h / cut alert | MERGE | A1 | one table: age per stage, alert to owner then Head |
| 3.3, 3.12 (PLAN-N:123, 132) | quiet-build automatic stop, two-log rule | DROP | A1 | owner keeps the ticket; reverses answers 38, 44, 45, 46, 47, 58, 60 (RUL:8-17, 28-30), needs Human |
| 3.8, 3.9, 3.10, 3.11, 3.13 | work_state chase, stalled, hourly check rows, reassign, exemptions | DROP | A1 | no automatic stall or reassignment; reverses 43, 59 (RUL:13, 29); 42 (propose only) stays true by default; 3.10-3.11 were draft (answer 39), needs Human |
| 3.7 | each alert = one event + one report line | KEEP | - | facts only |
| 3.14 (PLAN-R) | escalation open/resolve events | MERGE | 3.7 | |
| 4.1, 4.3, 4.5 | CLI names, idempotency key (IR-3), closed state | KEEP | - | callers unchanged; IR-3 lives here |
| 4.2 | done-check unchanged for callers | MERGE | G3 | |
| 4.4 | pins as a flag | MERGE | hold flag | |
| 4.6 | intake over CLI, HTTP, NATS | MERGE | DOOR | one door, one login per agent |
| 4.7 | order intake writes hold automatically | DROP | - | the owner sets hold by command |
| 5.0-5.5 | Dum-E only GitHub door, events, outbox, sync fixes, auditor | KEEP | - | Human direction: one-door writer; hold stays (RUL:6, answer 36) |
| 6.1, 6.2, 6.5 | Mergify test, D7 decision, guarded files need Human | KEEP | - | merge queue is the merger (RUL:135, answer 13) |
| 6.4, 7.10 | checks on the train; Mergify at go-live | MERGE | 6.1 | |
| 6.3 | the Head's own train | DROP | - | D7: only if Mergify fails (PLAN-N:72) |
| 6.6, 6.7 | partial parts hold at 5; PR naming announce | DROP | - | no parts; reverses 48 (RUL:18) and B4 (RUL:203), needs Human |
| 6.8 | only compliant rows enter 5 | MERGE | G2 | this is G2 itself |
| 7.1, 7.2, 7.4-7.9, 7.11, 7.12, 7.13 | import, replay, invariants, order, rollback, approval, cutover, fresh record, engine CI, shadow+rehearsal, recorder | KEEP | - | data truth and safe cutover are design-neutral |
| 7.3 | parity period | MERGE | 7.12 | one side-by-side run |
| 7.14 | signed cutover mark | MERGE | 7.8 | |
| 8.1, 8.3, 8.4, 8.5 | read API, 1.3-only reports, memory, SHIELD docs | KEEP | - | |
| 8.2, 8.6 | PARTIAL x of y and stuck lines; stage + work-state lines | MERGE | 8.1 | no parts; hold reason shown |
| 8.7 | evidence pack per head | MERGE | G2 | the reader's pack (B1, RUL:114) |
| 9.1-9.5 | voids tested, hostile tests, non-author reads, no secrets, facts only | KEEP | - | on 3 gates |
| 9.6 | row 1523 hold replay | MERGE | 9.1 | |
| X.1-X.4, X.6, X.9-X.14 | XState pin, generator, adapter, snapshots, routes, diagram, config in files, fold names, work_state, diagram landings, rules read from files | KEEP | - | engine reused; regenerate from 3 files |
| X.5, X.7 | EXPECTED table, scenario tests | MERGE | 9.1 | rewritten for 3 gates |
| X.8 | hostile tests (90 OK at 24-11) | MERGE | 9.2 | parts and stall cases removed |
| 10.x (34 boxes) | register rows B and C | see section 3 | | 21 kept, 11 merged, 2 dropped |

## 3. Fix register (all 31 cutover_gate rows, the other engine rows that change, and every workstream)

| id | what it is | verdict | merged into | reason |
|---|---|---|---|---|
| IR-1 (10.11) | nobody identified at the engine door | KEEP | DOOR | Human direction |
| IR-2 (10.12) | old second write path | KEEP | DOOR | Human direction; branch x-ir2 built |
| IR-3 | reused order number swallows a different event | KEEP | 4.3 | Human direction; answers 61, 62 (RUL:31-32) |
| IR-4 (10.13) | revert keeps old checks | KEEP | G2 | Human direction; branch m-ir4 built |
| IR-5 | split ticket: builder drops unbuilt part | DROP (vanishes) | - | no parts in one ticket; reverses 81/82 drop rules, needs Human |
| IR-6 | pure merge / identical patch are claims | DROP (vanishes) | G2 | only if every new head reruns CI and read; reverses 37, 78 and RULES 20 (RUL:7, 49; RULES:34), needs Human |
| IR-7a-d (10.14-10.17) | importer: release none, group 1.3, in flight, merged on trust | KEEP | 7.1 | data truth; answers 6, 7, 86 |
| IR-8 (10.18) | future-dated events | MERGE | DOOR | door stamps its own time (B5, 10 min) |
| IR-9 (10.19) | size not resent keeps old size | MERGE | G2 | CI measures size from the diff |
| IR-10 (10.20) | zero acceptance points reach Released | MERGE | G1 | G1 requires 3-7 criteria |
| IR-11 (10.21) | any role can send void events | MERGE | G1-G3 files | each void line names its sender |
| IR-12 | Released before tag check; any tag for '1.3' | MERGE | G3 | answer 77, B1, B2 |
| IR-15 (10.23) | 'database is locked' loses events | KEEP | DOOR | |
| FW-3 | Ready to merge while Scan missing | MERGE | G2 | answer 76 is G2's definition |
| FW-4 (10.7) | author check skipped with no author | MERGE | DOOR + G1 | owner named at Ready |
| FW-5 | rule files are not the rules | KEEP | X.14 | easier with 3 files; answer 78 |
| FW-8 | check result has no run number | MERGE | 5.1 collector | |
| FW-12 | 72 replay exceptions | MERGE | 7.9 | fresh record (answer 79); not caused by Lite |
| P2S-H4 | tag / done-check not linked to merge | MERGE | G3 | |
| P2I-2, P2I-6 (10.28, 10.31) | importer proofless Merged; removed rows live | KEEP | 7.1 | |
| RT1-1 (10.2) | engine on one server | KEEP | - | backup |
| RT1-3 (10.3) | two plan copies disagree | DROP (moot) | one Lite plan | one plan file in the repo |
| RT1-5 | no rulings register | KEEP | - | workstream E, outside the engine |
| RT1-6 | tower tooling not under git | KEEP | - | workstream G, outside |
| RT1-7, RT1-8, RT1-11 (10.5) | cutover order, real events, dirty data | KEEP | 7.5, 7.12, 7.13 | |
| IR-13 (10.22, not cutover) | build stop can be starved | DROP (vanishes) | - | no automatic stop |
| FW-11 (10.9) | one role signs every done-check | MERGE | G3 + A1 | automatic done-check for single-PR rows |
| RT1-12 (10.6) | same people build and review | MERGE | G2 | independent read |
| FW-9, P2S-L2 (10.8, 10.26) | sender-supplied values; CI events name no PR | MERGE | 5.1 collector | |
| P2S-L3 (10.27) | stale blocked_by text | MERGE | 8.1 | |
| EP-B2, FW-13, IR-16, IR-17, P2I-4/5/10/11/12 | unreadable refuse; names in code; id shape; importer hygiene | KEEP | own boxes | small, design-neutral |
| duplicates FW-1, P2S-C1 (of IR-6), P2S-H1 (of IR-5) | | DROP (vanish) | - | follow their parent |
| Workstream A | model rule and helper use (16 rows) | KEEP | - | outside Bifrost |
| Workstream B | engine correctness (46 rows) | MERGE | G1-G3, DOOR | most rows survive; IR-5, IR-6, IR-13 vanish |
| Workstream C | safety net and cutover (26 rows) | KEEP | Phase 7 | design-neutral |
| Workstreams D, E, F, G, H, I | library/permissions, comms, memory, tower git, servers, test strategy (75 rows) | KEEP | - | outside Bifrost; I-row answers 13-17 feed 6.1, G3, 7.11 |

## 4. Team rules (RULES v2.16: 37; DEV-RULES-13: 13)

| id | what it is | verdict | merged into | reason |
|---|---|---|---|---|
| RULES 4 (RULES:18) | size bands 400/800, over 800 split | MERGE | G1 + G2 | split at Ready into separate tickets; CI checks size |
| RULES 6 (RULES:20) | after READY no pushes | MERGE | G2 | new commit = rerun |
| RULES 8 (RULES:22) | merge own PR when green + clean + approve on head | MERGE | G2 + queue | owner asks, queue merges |
| RULES 15 (RULES:29) | ci_scan before PR | MERGE | G2 | |
| RULES 20 (RULES:34) | merge-only heads keep the read | MERGE | G2 | reverses 37/78 carry if rerun-all; needs Human |
| RULES 32 (RULES:47) | release tag only on released, verified items | MERGE | G3 | |
| RULES 5, 9, 18, 19, 22, 25, 36 | guarded files; Sonnet readers, never own; one reader per head; one list per round; one PR per row; diff-only sweep; Mac single-file run | KEEP | (used by G2) | |
| RULES 1-3, 7, 10-14, 16, 17, 21, 23, 24, 26-31, 33-35, 37 | comms, agents, load, mock-ups, facts, done means done, model use | KEEP | - | not Bifrost gates |
| DEV R1 (DEV:13) | done contract with thresholds | MERGE | G1 | 3-7 criteria, each names its test |
| DEV R2 (DEV:16) | done list, only `passes` flips | MERGE | G3 | |
| DEV R10 (DEV:40) | skeptic filter on adversarial review | MERGE | G2 | one read; skeptic pass only on the risk line |
| DEV R3-R9, R11-R13 | session protocol, test integrity, verifier limits, evals, cost (parked), CLAUDE.md, tools, lessons, feedback, Stop hook | KEEP | - | not gates |

## 5. Human rulings touched (none reversed silently)

| ruling | Lite effect |
|---|---|
| 48, 75, 81, 82, 87, 88, B4 (parts) | reversed by "no parts inside a ticket": needs Human |
| 37, 78 (+ RULES 20) | reversed only if a merge of main also reruns the read: needs Human |
| 38, 43-47, 58-60 (quiet-build stop), 51, 70 + loop caps 24-11 | reversed by A1 age alerts: needs Human |
| 52 (acceptance record, checker not builder, before PR open) | narrowed: tests per criterion in CI, reader checks at G2, G3 on merged head: needs Human |
| 13, 14, 36, 55, 61, 62, 69, 76, 77, 79, 86, B1, B2, B5, B8, D2, D7, D8 | kept as is |

Not checked: the "34 wip branches" figure (STOP names 33 wip branches; Hawkeye's box and the backup bundle were not read, no ssh); whether any branch's tests pass (STOP: BUILT, NOT RUN).
