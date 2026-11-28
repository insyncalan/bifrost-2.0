# Bifrost 2.0 Framework Design

**Status: APPROVED by Alan, 26-11-2026.** This is the design Bifrost 2.0 is built to. Rules written here overwrite older rules where they differ. Background: bifrost-lite-proposal-26-11.md, bifrost-lite-mapping-26-11.md and release-process-critical-review-26-11.md (this folder).

Stage line: `0 Backlog =[READY CHECK]=> 1 Ready for Build =[Alan pickup + entry check]=> 2 Build -> 3 QA (read, CI, by-eye, Mac in parallel) -> 4 Ready to Merge -> 5 Merged =[RELEASE CHECK]=> 6 Released`.

## The loop and the hourly sweep

Kept from the first Bifrost 2.0 design (looped stages, 24-11-2026):
> Every stage is one loop with the same four parts: do, verify by a rule (never a model opinion), retry with a cap, escalate to a named role. Beside the stage, every row carries a work-state, so a held or waiting row is never chased as "no output". An hourly check looks at every row in every stage and applies the hourly rungs in that stage's block. A second, slow loop proposes improvements once a day and changes nothing by itself.

**Purpose of the loop (Alan 26-11):** make sure there is progress, even if small. Progress is good; a stoppage is bad, and the loop takes action on it (do → verify → action → escalate).

Each stage runs **gather → act → verify → action**. The hourly sweep is kept. **One simple rules file** (one row per stage per rung: stage, hour, gather, act, verify, action) drives the sweep; changing behaviour means editing that file, not code. Each stage below ends with its loop table and its hourly rungs.

**Sweeps never write.** A sweep reads, decides through the engine, and hands every log line and ledger event to Dum-E. Only Dum-E writes (see "The ledger").

**Escalations:** where a rung names Jarvis, Jarvis is told live (he must act). Wanda is never pinged live for a stage escalation; every escalation of the day goes into her daily retro feed (see "Daily retro").

---

## Stage 0 Backlog → 1 Ready for Build:  (gate: Ready check)

**Purpose:** no ticket goes to build until it is sized, split where needed, and holds the test cases that prove it is done.

**Who checks:** two checks, both must pass. No lead or PM signs this gate (Alan 26-11).
1. **Ready lint (formal, script, no model):** a deterministic check of the ticket body, like a linter. Same input, same result, every time.
2. **Ready assessment (Sonnet):** a Sonnet agent judges what a script cannot: is the size realistic, does it need splitting, are the test cases real and testable. The same Sonnet may fill and assess the ticket (Alan 26-11: too many handovers otherwise).

### The five items a ticket must hold
The five items live in one section of the ticket body. Only that section is hashed and locked.

| # | Item | Ready lint checks (script) | Ready assessment checks (Sonnet) |
|---|---|---|---|
| 1 | **Size** S, M or L, from the files and lines it will touch | field present, value is S, M or L | size matches the described work |
| 2 | **Split** on complexity: work too complex for one build becomes separate tickets (no parts inside one ticket) | no "part" sections; L tickets carry a split note or links to the split tickets | the work is one coherent piece; else sends it back with a proposed split. PR size is not a hard limit (Alan 26-11) |
| 3 | **Test cases: 10 to 15**, each a testable statement naming the test that proves it | count is 10 to 15; every case has a named test | each case is testable, not vague; together they cover the ticket |
| 4 | **Risk line:** visible UI (needs a by-eye check), data, security, or none | field present, value from the fixed list | the risk line is honest for the change described |
| 5 | **Checked by Sonnet plus the lint**, not by a lead or PM | lint result recorded | assessment result recorded |

### What passing means
- Both checks pass → the ticket moves to stage 1 Ready for Build. The hash of the five-item section is recorded and that section is **locked**.
- A change to the five-item section in stage 1 Ready for Build → the ticket goes back to stage 0 Backlog and both checks run again.
- A change to the five-item section in stage 2 or later → BODY_CHANGED_IN_FLIGHT, escalated to Jarvis and Wanda. No silent reset: the ticket stays where it is until they decide.
- Either check fails → the ticket stays in Backlog. The failing items go in a ticket comment, never in the body (so the hash is not touched).

### Loop table: Backlog
| Step | What |
|---|---|
| Gather | the ticket body and the files it names |
| Act | Ready lint, then Ready assessment (Sonnet); failing items written in a ticket comment |
| Verify | both pass; hash of the five-item section recorded |
| Action | pass → Ready for Build. Fail → stays in Backlog, fix and rerun |


**Hourly rungs: Backlog** (Alan 26-11). Run **only for tickets flagged for the next cut (Active Sprint)**; other Backlog tickets get no rungs. Each sweep writes a log line through Dum-E.
- Hour 0: Do: whatever is needed to get the ticket to Ready for Build: Sonnet fills or fixes the five items (size, split, 10-15 test cases, risk), then the Ready lint and the Ready assessment run on the current hash. Verify: both pass → Ready for Build; else log tick 0 with the failing items. Escalate: none.
- Hour +2: Do: the same again if the ticket is still in Backlog. Verify: as hour 0; else log tick 2. Escalate: none.
- Hour +4: Do: nothing more. Verify: the ticket has not moved. Escalate: Wanda, with the failing items (daily retro feed).
- Hours +1 and +3: log "waiting", do nothing.

---

## Stage 1: Ready for Build

**Entry:** the Ready check passed (section above). The five-item section is locked.

**Nothing happens here until Alan triggers a pickup.** No hourly rungs, no chasing, no assigning: the ticket waits.

## Stage 1 Ready for Build → 2 Build:  (entry check, script, no sign-off)

Starts only when **Alan triggers a pickup** (PICKUP_REQUESTED). The pickup comes from Alan, or from a logged Jarvis relay that quotes Alan; the event records which.
Then all must be true:
1. **Queue order:** the ticket picked is the top of the queue, ranked by priority (P0 first), then release. A lead never picks.
2. **Dependency check:** every ticket it depends on has merged.
3. **File clash check:** no ticket in stages 2 to 4 (Build, QA, Ready to Merge) touches the same files. Checked against the real diff files of every open PR plus the files each ticket names. Two builders never work on the same files.
4. **Freshness check:** if the ticket sat in Ready for Build more than 7 days, or the files it names changed on main, the Ready lint runs again. A fail sends it back to Backlog.
5. **Claim:** a lead takes the ticket, and the claim names one owner.
6. **Hash matches:** the hash of the five-item section matches the one recorded at the Ready check (the ticket has not changed since).

**On a passing check the engine orders the branch; Dum-E cuts it on GitHub and records BRANCH_CREATED:** a git branch named after the ticket (for example `row-1712`), made from the latest main. This marks the real start of the build, links every commit and the PR back to the ticket by name, and makes sure work starts from current main.

### Loop table: Ready for Build → Build
| Step | What |
|---|---|
| Gather | Alan's pickup, the queue, dependencies, diff files of open PRs in stages 2-4, main's changes, ticket age |
| Act | run the six entry checks |
| Verify | all six pass |
| Action | pass → engine orders the branch, Dum-E cuts and records it, ticket to Build. Stale and lint fails → Backlog. Blocked or clash → stays, reason logged |

---

## Stage 2: Build

**Entry:** the Ready for Build → Build check passed and the branch is cut.

**The build loop** (one owning lead and its builder agent):
1. **Gather:** read the ticket, its 10-15 test cases and the files it touches.
2. **Act:** write the named tests first, failing on main; then write the code.
3. **Verify = pre-CI (scripts only, never a model opinion; Alan 26-11).** One command, `dev/tools/pre_ci.py`, run under `loadgate.sh -p 70` (RULES 29), target under 5 minutes, same tools as CI, so local green should mean CI green: (1) `ci_scan.py`; (2) the test-honesty and scope scripts; (3) the ticket's named tests; (4) the affected tests (test files for the changed files); (5) the Python 3.9 compile check (see the Python note in QA); (6) the smoke suite. PR size is logged for information only, never blocks. Dum-E records the result with the head sha. The daily retro (feed by 04:00, cut 05:00) tracks the **first-time CI pass rate** per lead.
4. **Action:** pass → open the PR (exit check below). Fail → fix and verify again, at most **3 rounds**; still failing after 3 → escalate to Jarvis & Wanda.

### Build progress: the sweep sees it every hour, measures every 2 hours
Measured by script, never typed: (1) branch exists, true or false; (2) count of named tests passing; (3) commits since the last log; (4) lines changed, from `git diff --shortstat` against the base; (5) time of the last commit. **Movement** = the count of named tests passing went up since the last log; new commits are the secondary measure, used when the count has not changed. No rise in passing tests and no new commits = "no movement". Hour 0 is the baseline: the branch is just cut, so 0 is normal there.

**Hourly rungs: Build.** Each sweep writes a log line through Dum-E. The clock runs from the time the branch was cut and does not restart on a reassign. A return from QA (QA_FAILED) starts a new 2-hour window for the rework: the next measure is 2 hours after the QA fail.
- Hour 0: Do: log the baseline (the five measures). Verify: log tick 0. Escalate: none.
- Hour +2: Do: measure and log the movement since hour 0. Verify: no movement → reassign to another lead (branch kept), log tick 2. Moving → keep going, log tick 2. Escalate: none.
- Hour +4: Do: measure and log the movement since hour +2. Verify: no movement again → **STOP the build** (BUILD_STOPPED): the work is bundled for reference, the branch is **deleted**, and the ticket goes back to Ready for Build, where it waits for Alan's next pickup. Re-pickup cuts a fresh branch from main with a new clock. A second stop of the same ticket sends it to Backlog to be split. Still moving but not done → keep it open. Escalate: **Jarvis and Wanda** in both cases, with the five measures and the last verify result (a build should not run past 4 hours).
- After hour +4 (if kept open): measure every 2 hours; any 2-hour window with no movement → stop as above.
- **Hard stop at 8 hours in Build:** the build stops as above, moving or not.
- Hours +1 and +3: log "waiting", do nothing.

### The "done" signal: Ready for QA
The builder signals done with one recorded act: **marking its PR Ready for QA**: on GitHub this is the PR's "Ready for review" button; Bifrost logs and shows it as **Ready for QA** (the PR stays a draft while building). GitHub records who did it, when, and on which head; Dum-E's collector records the event. That event is the trigger: the engine then runs the exit check below on that exact head. Pass → QA. Fail → the PR goes back to draft, the ticket stays in Build, and the failure counts as one round of the build loop. Until that signal no exit check runs, so a half-built PR is never moved by accident.

## Stage 2 Build → 3 QA:  (exit check, script)

All must be true:
1. The builder has marked the PR Ready for QA (the done signal), and the PR is linked to the ticket.
2. All 10-15 named tests are in the change.
3. **Tests-first proof:** the named tests run on the base sha and fail there.
4. **Pre-CI green on that exact head** (recorded by Dum-E). Ready for QA is refused until it is (Alan 26-11).
5. The scan is clean.

CI does not run at Build exit: pre-CI is the exit gate and CI runs once, in QA, on that head (Alan 26-11). CI results always come from Dum-E's collector, never a builder-recorded line.

### Loop table: Build 
| Step | What |
|---|---|
| Gather | ticket, 10-15 test cases, files touched; every hour the five progress measures |
| Act | named tests first (failing on main), then code |
| Verify | pre-CI green on the head (all six checks), command and result recorded by Dum-E; movement = passing named tests up (commits secondary) |
| Action | pass → PR, exit check, QA. Fail → fix, up to 3 rounds, then Jarvis and Wanda. Two logs with no movement, or 8 hours in Build → stop, branch deleted (work bundled), back to Ready for Build; a second stop → Backlog to be split |

---

## Stage 3: QA 

**Entry:** the Build → QA exit check passed on the done signal (PR marked Ready for QA).

**Computed size and risk (at QA entry, script):** size from `git diff --shortstat` on the head; risk from the paths touched (html, css, js = visible UI; ledger, db, auth, secrets paths = data or security). If the computed size or risk is higher than the ticket declared, the read and the by-eye become required and a RISK_RAISED event is logged. The rules below use the higher of declared and computed.

**On the done signal the engine starts these in parallel, all on that exact head:**
| Check | Who / what | Blocks QA? |
|---|---|---|
| Test-honesty script | script, no model, three separate checks: (1) no test function deleted; (2) no new skip or xfail; (3) assert count in the touched test files not lower | yes |
| Scope script | script, no model: every changed file is one the ticket names; any extra file is listed and makes the read required | yes |
| Read (risk-based) | a fresh Sonnet reader that never saw the build. **Only for M or L tickets, or any risk line other than "none"** (declared or computed). S tickets with risk "none" get no read. The read checks four things only: tests not weakened, tests really prove the test cases, no change outside scope, nothing tests cannot show (secrets, unsafe input, wrong approach). No full design review The reader never reruns tests to confirm a green CI already shows on the head; it runs a test only to reproduce a suspected defect. Paperwork findings are notes and never cost a round (Alan 26-11). | yes, when required |
| CI tests | On each PR push CI runs **only the ticket's named tests (first, as a fast job) and the test files for the changed files**; the **full Ubuntu suite runs once, in Mergify's combined run** before merge (Alan 26-11). Run by script; pass/fail needs no model. A named test that flakes twice is quarantined and filed as Tech Debt - Priority. Mac-only named tests are reported, never block | yes |
| By-eye | only when the risk (declared or computed) says visible UI. Run by a fresh agent with screenshots at widths 1400 and 900 only; the result is logged | yes, when required |
| Mac shards | macOS run | never; a fail or not-run is filed as Tech Debt - Priority, ledger release none (Alan 26-11 ~12:10) |

**Owner:** the build lead owns the ticket through QA and fixes every QA failure; the checks themselves stay independent (scripts, CI, the fresh reader). Ownership ends at QA pass.

**Python (Alan 26-11):** CI tests on the newest released Python only. clark still promises users Python 3.9 or newer (README, BRD), so pre-CI and CI also run a Python 3.9 **compile check** (seconds): any line 3.9 cannot parse fails it. No Python 3.9 test shards.

**QA passes** when the test-honesty and scope scripts pass, the read (when required) is APPROVE, CI is green and any by-eye is OK, all on the same head.
**Any fail** → QA_FAILED: the PR goes back to draft, the ticket goes back to Build with its build lead, it counts as one build round, and a new 2-hour build window starts. A new head means every check runs again.

### Logging: unchanged from today 
Every parallel check is logged exactly as today's ticket panel shows it: one line per check with its own result, **pass / fail / not checked**, the head it ran on, and the time; an errored check is "not checked", never "no change". The panel keeps the same sections: why this stage, time in stage, next action, PR, CI, merge state, READ on head, board Status, the GATES list, and the stage history of recorded moves (who moved it, when, from what to what). Lite changes which gates appear in the list, not how they are logged or shown.

**Hourly rungs: QA** (stuck checks, same pattern as Build). Each sweep writes a log line through Dum-E. The clock runs from the done signal.
- Hour 0: Do: log each check started (test honesty, read if required, CI, by-eye if UI, Mac). Verify: log tick 0. Escalate: none.
- Hour +1: Do: any blocking check not started (reader not spawned, CI not queued) → start it. Verify: log tick 1. Escalate: none.
- Hour +2: Do: any blocking check still running or "not checked" → rerun it once, logged. Verify: log tick 2. Escalate: none.
- Hour +4: Do: nothing more. Verify: a blocking check still has no result. Escalate: **Jarvis and Wanda**, with each check's line. Mac shards still without a result are recorded "not run" (never blocks).
- Hour +3: log "waiting", do nothing.

### Loop table: QA 
| Step | What |
|---|---|
| Gather | the head from the done signal, the ticket's test cases, declared risk, computed size and risk |
| Act | start test honesty, read, CI, by-eye (if UI) and Mac shards in parallel |
| Verify | test-honesty and scope scripts pass, read APPROVE (when required), CI green, by-eye OK, all on the same head; each result logged |
| Action | all pass → next stage. Any fail → back to Build (PR to draft), one round, new 2-hour window |

---

## Stage 4: Ready to Merge 

**Entry:** computed from the QA log lines, never typed: every blocking QA check passed on the same head.

**Owner: the merge specialist, held by Thor and Vision** (Alan 26-11; not the build lead). They cover each other; backup: **Jarvis**. The build lead hands over at QA pass and starts the next ticket.

**The merge path:**
1. The engine orders the `queue` label; Dum-E adds it on GitHub and records MERGE_QUEUED.
2. Mergify tests the PR on top of current main: one combined CI run (Ubuntu tests and the scan; Mac never blocks).
3. Green → Mergify merges on GitHub. Dum-E's collector records MERGED with the merge sha, and the ticket moves to Merged.
4. A conflict with main, or the combined CI run is red → the ticket moves to the **Ready to Merge – Rework** lane.

### Ready to Merge – Rework lane
The merge specialist fixes the merge problem and resubmits. Limits:
- Only files already in the PR are touched.
- No test is deleted, skipped or weakened (the test-honesty script runs again).
- The named and affected tests run again on the fixed head (the full suite runs in the Mergify run); a fresh reader reads **only the fix diff**.
- Pass → back into the Mergify queue.
- **If the fix needs a real feature change:** stop and report to Wanda (FEATURE_CHANGE_NEEDED; the row is put on hold); Wanda or Alan decides what happens: back to the build lead, or the other route: **Wanda or Alan sends it back to Backlog as a new ticket** (Alan 26-11). Nothing moves until they decide. A decision still waiting after 24 hours → escalate to Jarvis.
- Rework queue over 5 tickets → escalate to Jarvis (the specialist must not become a bottleneck).

Every step is logged like QA: one line per check, pass / fail / not checked, head and time.

**Hourly rungs: Ready to Merge** (same pattern). The clock runs from QA pass.
- Hour 0: Do: queue label ordered; Dum-E adds it and logs. Verify: log tick 0. Escalate: none.
- Hour +2: Do: not merged → read the Mergify queue state and log it; a ticket in Rework with no new commit → nudge the merge specialist. Verify: log tick 2. Escalate: none.
- Hour +4: Do: nothing more. Verify: still not merged. Escalate: **Jarvis and Wanda**, with the queue state and each check's line.
- Hours +1 and +3: log "waiting", do nothing.

### Loop table: Ready to Merge
| Step | What |
|---|---|
| Gather | QA result lines, the Mergify queue state, main |
| Act | queue label (engine orders, Dum-E adds); Mergify combined CI run and merge; Rework fixes when needed |
| Verify | merge commit recorded by Dum-E's collector; in Rework: test-honesty and scope scripts, named and affected tests, read of the fix diff |
| Action | merged → Merged. Conflict or red → Rework → back to the queue. Feature change needed → hold, Wanda or Alan decides; 24 hours waiting → Jarvis |

### The merge specialist role
Role card: **DevOps / FDE** (role-devops-fde.md, approved 26-11; held by Thor and Vision). Knows git (conflicts, rebases, reverts), CI and Mergify, and reads Python and HTML well enough to make small fixes. Does no feature work. Owns: the merge queue, the Rework lane, main staying green, and failed main runs. Hands any feature change to Wanda or Alan. Named backup: Jarvis.

---

## Stage 5: Merged → 6 Released (gate: Release check) 

**Entry:** MERGED (merge sha recorded).

**When the work is checked:** at merge time `done_check.py` (exists on the tower; takes `--ref`) runs against the merge commit: each of the ticket's test cases is checked against the merged code. Pass → the row waits for the next cut. Fail → the row stays Merged with the misses listed; Wanda is told (daily retro feed).

**The daily cut (automated, no hand steps; Alan 26-11):**

1. **When:** twice a day, at **midday and midnight Dubai** (Alan 26-11), each only if at least 5 user visible changes have merged since the last release ("user visible" = computed risk visible UI, from QA). "Cut now" stays for hotfixes.
2. **No freeze.** No Tests run on every push to main (Alan 26-11). The cut picks the newest main sha that went green in a **Mergify combined run** (Mergify merges exactly the sha it tested). That run is the release run: no cut branch, no second run, no candidate tags.
3. **One script or workflow** acts on GitHub: tag the sha, build the app zip on macOS in CI, draft the release, run `check_release_assets.py`, publish. Dum-E's collector records the tag and RELEASE_PUBLISHED. **Every release is a full release** (never a pre-release). **If the Mac runner is down,** the release publishes without the Mac zip and the not-run is filed as Tech Debt - Priority (Mac never blocks).
4. **Release check (replaces today's guessed "Released"):** per row, `git merge-base --is-ancestor <merge_sha> <tag>` (scriptable). Each row whose merge sha is inside the tag → **Released**. A row not in the tag stays Merged and is listed (stops the 1350/1351 failure). The test-case `done_check` stays at merge time. A row whose merge done-check failed and is inside the tag → state **Released, done-check failed**, plus a P0 fix ticket; never silent.
5. **Mac by-hand checks:** after publishing; **never block**. Cap runs them and posts the result; Dum-E records it. A fail is filed as Tech Debt - Priority, ledger release none.
6. **Signing:** not now; revisit later (Alan 26-11).

**One procedure:** today four release documents disagree (SHIELD cut procedure, `dev/RELEASING.md`, the tower crontab, the comms copy). One is chosen or written fresh from this section and the others are retired. Owner: Wanda.

Source: release-process-critical-review-26-11.md (same folder).

**Hourly rungs: Merged.** A row Merged with the done-check failing at merge time → Wanda, in the daily retro feed. Escalate to Jarvis and Wanda only when a cut ran and a passing row's merge sha is an ancestor of the cut sha but the row is not Released.

**Reverts:** the collector links each revert PR to its row. PR_REVERTED on a Merged row → back to Build with the **original build lead**, on a **fresh branch from main** (clears scan, checks and approval, IR-4; Alan 26-11). PR_REVERTED on a Released row → state **Reverted after release**, plus a new ticket in Backlog.

### Loop table: Merged → Released
| Step | What |
|---|---|
| Gather | merged rows, the Mergify run results, the last tag |
| Act | midday and midnight: pick the green sha, tag, build, publish (one script); Dum-E records each event |
| Verify | `git merge-base --is-ancestor <merge_sha> <tag>` per row; release assets check |
| Action | in the tag → Released (or Released, done-check failed + P0 ticket). Not in the tag → stays Merged, listed; escalated only if its sha is an ancestor of the cut sha |

---

## The ledger: the single source of truth

The ledger, with the state engine, is the one truth. It must be correct all the time, never missed, never wrong.
- **One writer: Dum-E.** The engine decides; the sweeps and the engine write ONLY through Dum-E. Nobody types a stage.
- **Sources, never writers:** Mergify, the release workflow or script, builder pushes, Cap's Mac result and any human act on GitHub are sources. They act on GitHub; Dum-E's collector records their events.
- **Append-only:** the ledger is a list of events; the current state is computed from them, never edited by hand.
- **Ordered:** each ticket has a sequence number; Dum-E appends with compare-and-append (the write succeeds only if the sequence is still the one it read). Event id = source + source id.
- **Checked before stored:** every engine-made move is checked against the rules file; a bad move is refused and logged, never half-applied.
- **Activity outside the pipeline is always recorded, never refused.** A hand merge (for example by Alan), a force-push, a hand tag: Dum-E records it as a GitHub fact, the state updates to match, and the event is flagged OUTSIDE_PIPELINE (logged and shown). Only engine-made moves can be refused.
- **Nothing missed:** GitHub events come in twice: when they happen, and an hourly catch-up read. Every event has an id, so seeing it twice changes nothing.
- **Direction:** the ledger decides and GitHub follows. Board differs → the board is fixed. GitHub holds an event the ledger never took in → it is taken in as a new event; the ledger is never overwritten.
- **Outage (Dum-E or GitHub down):** changes are queued: engine decisions in a local outbox, raw GitHub events in an inbox. When back, they replay in order, idempotent by event id. After any outage an audit compares the ledger and GitHub. Alert Wanda if the queue grows past 15 minutes.
- **Safety:** a backup and checksum after every write; an hourly self-check recomputes the state from the events and compares.

## Dum-E: minimal, the engine's hands on GitHub 

Dum-E has no judgement. **Dum-E is the single writer to the ledger and the engine's only hands on GitHub**, and makes sure both always match. **Dum-E replaces Keeper as soon as possible; Keeper is removed.**
1. **Board mirror (out):** writes every ledger change to the board's Status and Release fields; each write has a unique key, so a retry never doubles.
2. **GitHub actions the engine orders (out):** cut the branch, the Mergify `queue` label, PR back to draft, ticket comments. Nothing else in the pipeline carries out engine orders on GitHub.
3. **Collector (in):** turns GitHub events (Ready for QA, CI results, merges, reverts, tags, force-pushes, hand acts) into engine events. Links each revert PR to its row. Takes over Keeper's polling.
4. **Hourly drift check:** board against ledger; fixes the board; alerts when GitHub holds an event the ledger never took in.

Dum-E never decides a stage, judges or edits a ticket: the engine decides, Dum-E writes. One writer to the ledger: Dum-E.

---

## The state engine

**Technology (Alan 26-11):** the store is Python + SQLite (standard library). Transitions are decided by **XState v5, pinned 5.33.4**, generated from the transition list. XState runs as a **script per decision**, not a long-lived worker: Python calls `node decide.mjs` with the stored state and the event, and gets back the next state or a refusal; a batch mode takes many events in one call for replays. No daemon to keep alive. **One Node version, pinned, on every box.**

The engine holds one state per ticket and moves it only on an **event**. Nothing is typed into a stage: every move is an event the engine checks against the rules file. Every event carries the same fields (check results also carry their **run id and finish time**; the newest result per head wins, so a late result from an older run never overwrites a rerun; Alan 26-11): **ticket, sequence number, event id (source + source id), event name, stage, head sha (when there is a PR), actor (from the login, never typed: IR-1), time (Dubai), result (pass / fail / not checked), evidence (command, log line or link), and the OUTSIDE_PIPELINE flag when it applies**. Each event is one log line and one ledger append, written by Dum-E; the ticket panel shows them as today.

**States:** 0 Backlog · 1 Ready for Build · 2 Build · 3 QA · 4 Ready to Merge (sub-state: Rework) · 5 Merged · 6 Released (sub-state: Released, done-check failed) · Reverted after release (end). Beside the state each ticket carries a **work-state**: active, hold (with actor and reason), escalated (to whom).

| Stage | Entry event (from) | Inside the stage: ticks and results | Problem / stop events | Exit event (to) |
|---|---|---|---|---|
| 0 Backlog | TICKET_CREATED; BODY_CHANGED from 1; READY_LINT_FAILED (freshness) from 1; BUILD_STOPPED (second stop) from 2 | HOURLY_TICK (Active Sprint only); READY_LINT_RESULT; READY_ASSESSMENT_RESULT | READY_CHECK_FAILED (failing items in a comment); NO_PROGRESS at +4 → ESCALATED (Wanda, retro feed) | READY_CHECK_PASSED + TICKET_LOCKED (hash of the five-item section) → 1 |
| 1 Ready for Build | READY_CHECK_PASSED; BUILD_STOPPED (first stop) from 2 | none (waits; no ticks) | BODY_CHANGED → 0 | PICKUP_REQUESTED (Alan, or logged Jarvis relay quoting Alan) → BUILD_ENTRY_CHECKED (6 results) pass → BRANCH_CREATED → 2. Stale and lint fails → READY_LINT_FAILED → 0 |
| 2 Build | BRANCH_CREATED (branch, base sha); QA_FAILED from 3; PR_REVERTED from 5; DECISION_RECORDED (back to build lead) from 4 | HOURLY_TICK; BUILD_PROGRESS_MEASURED (branch, passing named tests, commits, lines, last commit) at 0/+2/+4 and every 2 hours after; BUILD_ROUND_RESULT n (commands, results) | NO_PROGRESS at +2 → BUILD_REASSIGNED; NO_PROGRESS at +4 or later, or 8 hours in Build → BUILD_STOPPED (branch deleted, work bundled) → 1, second stop → 0; ESCALATED at +4 (Jarvis, Wanda); BUILD_ROUND_LIMIT_HIT (3) → ESCALATED (Jarvis, Wanda); BODY_CHANGED_IN_FLIGHT → ESCALATED (Jarvis, Wanda) | READY_FOR_QA (PR, head, actor) → BUILD_EXIT_CHECKED pass → 3. Fail → stays, counts a round |
| 3 QA | BUILD_EXIT_CHECKED pass | HOURLY_TICK; RISK_RAISED (computed > declared); QA_CHECK_STARTED and QA_CHECK_RESULT per check (test-honesty, read if required, CI, by-eye if UI, Mac), each on the head | not started at +1 → QA_CHECK_STARTED; no result at +2 → QA_CHECK_RERUN; at +4 → ESCALATED (Jarvis, Wanda); any fail → QA_FAILED → 2 (PR to draft, new 2-hour window); BODY_CHANGED_IN_FLIGHT → ESCALATED (Jarvis, Wanda) | QA_PASSED (computed: all blocking results pass on one head) → 4 |
| 4 Ready to Merge | QA_PASSED | HOURLY_TICK; MERGE_QUEUED (label); MERGE_RUN_RESULT (combined CI) | MERGE_FAILED (conflict or red) → Rework; REWORK_SUBMITTED → checks again → MERGE_QUEUED; FEATURE_CHANGE_NEEDED → HOLD_SET until DECISION_RECORDED (Wanda or Alan), 24 hours waiting → ESCALATED (Jarvis); not merged at +4 → ESCALATED (Jarvis, Wanda); REWORK_QUEUE_OVER_LIMIT (5) → ESCALATED (Jarvis); BODY_CHANGED_IN_FLIGHT → ESCALATED (Jarvis, Wanda) | MERGED (merge sha) → 5 |
| 5 Merged | MERGED | MERGE_DONE_CHECK_RESULT (done_check on the merge commit) | MERGE_DONE_CHECK_FAILED → listed, ESCALATED (Wanda, retro feed); PR_REVERTED → clears scan, checks and approval (IR-4) → 2; cut ran, sha is an ancestor of the cut sha, not Released → ESCALATED (Jarvis, Wanda) | RELEASE_PUBLISHED (tag, sha) → RELEASE_CHECK_PASSED (merge sha is an ancestor of the tag) → 6, or → 6 Released, done-check failed (+ P0 fix ticket) if the merge done-check failed. Not in the tag → RELEASE_CHECK_FAILED, stays 5 |
| 6 Released | RELEASE_CHECK_PASSED | MAC_CHECK_RESULT (after publish, never blocks; Cap posts, Dum-E records) | MAC_CHECK_FAILED or not run → Tech Debt - Priority ticket filed; PR_REVERTED → Reverted after release + new ticket | end |

### Transition list: from state + event → to state
Every arrow in this design, in one place. Anything not listed is refused if the engine made it, and recorded with OUTSIDE_PIPELINE if it is a GitHub fact.

| From | Event | To |
|---|---|---|
| (none) | TICKET_CREATED | 0 Backlog |
| 0 Backlog | READY_CHECK_FAILED | 0 Backlog (failing items in a comment) |
| 0 Backlog | READY_CHECK_PASSED + TICKET_LOCKED | 1 Ready for Build |
| 1 Ready for Build | BODY_CHANGED (five-item section) | 0 Backlog |
| 1 Ready for Build | PICKUP_REQUESTED → BUILD_ENTRY_CHECKED fail (blocked or clash) | 1 Ready for Build (reason logged) |
| 1 Ready for Build | PICKUP_REQUESTED → BUILD_ENTRY_CHECKED fail (stale, READY_LINT_FAILED) | 0 Backlog |
| 1 Ready for Build | PICKUP_REQUESTED → BUILD_ENTRY_CHECKED pass → BRANCH_CREATED | 2 Build |
| 2 Build | BUILD_REASSIGNED | 2 Build (new lead, branch kept, clock kept) |
| 2 Build | BUILD_ROUND_LIMIT_HIT (3) | 2 Build, escalated (Jarvis, Wanda) |
| 2 Build | BUILD_STOPPED (first stop, or 8-hour hard stop) | 1 Ready for Build (branch deleted, work bundled) |
| 2 Build | BUILD_STOPPED (second stop) | 0 Backlog (to be split) |
| 2 Build | READY_FOR_QA → BUILD_EXIT_CHECKED fail | 2 Build (PR to draft, one round) |
| 2 Build | READY_FOR_QA → BUILD_EXIT_CHECKED pass | 3 QA |
| 2, 3, 4 | BODY_CHANGED_IN_FLIGHT | same state, escalated (Jarvis, Wanda); no reset |
| 3 QA | RISK_RAISED | 3 QA (read and by-eye now required) |
| 3 QA | QA_FAILED | 2 Build (PR to draft, one round, new 2-hour window) |
| 3 QA | QA_PASSED | 4 Ready to Merge |
| 3, 4 | HEAD_CHANGED (new push or force-push) | same state, that head's results voided, checks run again |
| 4 Ready to Merge | MERGE_QUEUED | 4 Ready to Merge |
| 4 Ready to Merge | MERGE_FAILED | 4 Rework |
| 4 Rework | REWORK_SUBMITTED → checks fail | 4 Rework |
| 4 Rework | REWORK_SUBMITTED → checks pass → MERGE_QUEUED | 4 Ready to Merge |
| 4 Rework | FEATURE_CHANGE_NEEDED → HOLD_SET | 4 Rework, hold |
| 4 Rework, hold | DECISION_RECORDED (back to build lead) | 2 Build |
| 4 Rework, hold | DECISION_RECORDED (other route) | 0 Backlog as a new ticket (Wanda or Alan), logged |
| 4 Ready to Merge | MERGED | 5 Merged |
| 5 Merged | MERGE_DONE_CHECK_FAILED | 5 Merged (listed, retro feed) |
| 5 Merged | PR_REVERTED | 2 Build: original build lead, fresh branch from main (clears scan, checks and approval) |
| 5 Merged | RELEASE_PUBLISHED → RELEASE_CHECK_FAILED | 5 Merged (listed) |
| 5 Merged | RELEASE_PUBLISHED → RELEASE_CHECK_PASSED | 6 Released |
| 5 Merged (done-check failed) | RELEASE_PUBLISHED → RELEASE_CHECK_PASSED | 6 Released, done-check failed + P0 fix ticket |
| 6 Released | MAC_CHECK_FAILED or not run | 6 Released + Tech Debt - Priority ticket |
| 6 Released | PR_REVERTED | Reverted after release + new ticket (0 Backlog) |
| any | HOLD_SET (actor, reason) | same state, work-state hold |
| any, hold | HOLD_RELEASED (actor, reason) | same state, work-state active |
| 1, 2, 3, 4 | MERGED (hand merge), OUTSIDE_PIPELINE | 5 Merged, flagged |
| 5 Merged | RELEASE_PUBLISHED (hand tag), OUTSIDE_PIPELINE | release check runs per row as above, flagged |
| any | any other GitHub fact, OUTSIDE_PIPELINE | the state the fact implies, flagged, logged and shown |

Rules for the engine:
- A new head on the PR in QA or Ready to Merge voids the earlier results (results belong to a head), with one refinement (Alan 26-11): **CI reruns on every new head** (named and affected tests; the full suite runs once, in the Mergify run); the **read reruns only on the new commits** since the approved head (a delta read); if the engine computes that the new head is only a merge of main (never a typed claim), no new read is needed.
- A reused event id with different content is refused and logged as rejected (IR-3).
- The engine decides every move; Dum-E alone writes it to the ledger; there is no second write path (IR-2).
- Only engine-made moves can be refused. A GitHub fact from outside the pipeline is always recorded, flagged OUTSIDE_PIPELINE.
- Held rows are not chased; each held row gets one daily "held N days" line.
- The rules file (one row per stage per rung) drives every HOURLY_TICK; changing behaviour means editing that file.

---

## Daily retro

Escalations do not ping Wanda live. All stage escalations of the day and all reporting go into Wanda's daily retro feed by **04:00 Dubai**. Wanda cuts the retro at **05:00 Dubai**. Live escalation stays only where this design says Jarvis must act (for example stuck builds at +4).

---

## Migration

The ledger is rebuilt. All items from the Active Sprint release start as Backlog in Bifrost 2.0. No old-stage mapping is needed.

---


## CI housekeeping (Alan 26-11)
- **Pre-CI** runs once per push. No `--repeat` or `--stress` loops, except on a PR that fixes a flaky test. The load gate does not force starts outside a release.
- **The nightly** runs in its own concurrency group, so it is never cancelled, and it refreshes `shard_times.txt` so shards stay balanced.
- **Bifrost itself** has its own CI workflow; the builder runs the full engine suite once before the PR and CI runs it otherwise; no other hand-runs of the engine suite. Code for old engine log versions is deleted (the ledger is rebuilt).

## Not in Bifrost 2.0 (cut as bloat, Alan 26-11)
Engine shadow run and cutover rehearsal (the Dum-E switch from Keeper still runs in shadow first); nightly mutation sweeps and oracle; hostile tests on every read; the Mac 10-times repeat job; done-checks by hand for split rows; a second release suite on the cut commit; Argos screenshots.
## Naming convention: agents and workflows

Every agent and workflow label: **`<model> <owner> <ticket> <stage> <description>`**
- **model:** Hu (Haiku), So (Sonnet), Fa (Fable). No Op (Alan 26-11).
- **owner:** the session that started it: Cap, Banner, Stark, Hawkeye, Lang, Parker, Wanda, Jarvis, Romanoff, Friday, Thor, Vision (Thor and Vision hold the merge specialist role).
- **ticket:** the ledger row id, or `none` for work not tied to a ticket.
- **stage:** BL (Backlog), RFB (Ready for Build), Build, QA, RTM (Ready to Merge), Rework, Merged, REL (Released), or `Ops` for work outside the pipeline.
- **description:** 1-4 words, lower case, hyphens.

Examples: `So Cap 1712 Build tests-first` · `Hu Stark 1712 QA ci-relay` · `So Thor 1712 Rework conflict-main` · `Hu Wanda none Ops ledger-count`.
Workflow definitions use the same parts joined by hyphens for the script name: `so-cap-1712-qa-parallel-checks`.
Hook: the model gate v3 enforces this form (installed by Alan 26-11 23:04; v3.1 adds the owners Thor and Vision, comms/hook-drafts/agent_model_gate.v3.1-draft.py). The old 3-part form stays accepted until 10-12-2026.

