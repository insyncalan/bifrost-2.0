# Bifrost Lite: one page
26-11-2026 19:54 Dubai. Sonnet helper for Wanda. Proposal only; nothing changed. Full mapping: bifrost-lite-mapping-26-11.md (beside this file).
Idea: we build HTML and Python. Keep the state machine (stages 0-7), the ledger as the single truth and one writer (Dum-E). Cut the gates to three, give each ticket one owner, drop the machinery around them.

## 1. The stage line
`0 Backlog =[G1 READY]=> 1 Ready -> 2 Building -> 3 PR open -> 4 In reads =[G2 PR GREEN]=> 5 Ready to merge -> 6 Merged =[G3 DONE/RELEASE]=> 7 Released`
- **G1 READY:** size S/M/L; anything likely over 800 lines becomes separate tickets (no parts inside a ticket); 3-7 testable criteria, each naming its test; one risk line (visible UI = by-eye, data/security = deeper review); the owning lead signs; the body locks.
- **G2 PR GREEN:** CI tests, size and scan green on the exact head, plus one read by someone who is not the builder, on that head. A new commit means everything runs again. Stage 5 is computed, never typed. Mergify merges.
- **G3 DONE/RELEASE:** every criterion checked against the merged head (automatic for single-PR rows); the tag matches the release. The row stays at Merged until the tag check passes.
- **Kept around the gates:** the engine door knows who is sending (IR-1); the old second write path is removed (IR-2); a reused order number is refused (IR-3); a revert clears the checks (IR-4). Stages get one age alert each (to the owner, then the Head). A hold flag with a reason pauses the alert.

## 2. Who does what
| who | does |
|---|---|
| Owning lead | Signs G1. Builds, tests, opens the PR, fixes, asks for the merge. Owns the ticket to Released. No handoffs. |
| Independent reader | One read per head; never the builder or anyone who fixed code on it (B8). |
| Product Manager | Writes and sorts the backlog; reviews G1 on risky tickets; signs G3 by hand only for guarded files. |
| Head | Answers age alerts, sets holds, cuts releases. |
| Human | Rulings, money, keys, cutover approval. |

## 3. Counts (from the files read)
- Gates: **8 to 3** (8 ruleset files; they hold 47 void lines, 18 not-void lines, 6 entry refusals).
- Team rules: **50 to 41** standalone (RULES v2.16 37 + DEV-RULES 13). 9 fold into the gate files (RULES 4, 6, 8, 15, 20, 32; DEV R1, R2, R10). None dropped.
- Plan boxes: **153 to 85** (repo copy at 21c0664; the named file holds 110). The 68 removed: 15 Phase 0 boxes close into one sign-off, 16 are dropped (parts, automatic stall/stop, loop caps, own merge train, order intake), 37 are merged into other boxes.
- Fix register: **7 of 162 rows vanish** (IR-5, IR-6, IR-13, RT1-3 and their duplicates FW-1, P2S-C1, P2S-H1). Of the 31 cutover-gate rows, **3 vanish** (IR-5, IR-6, RT1-3); 10 merge into G1-G3, the door, the collector or 7.9; 18 stay. IR-6 vanishes only if decision 2 is yes.

## 4. What we lose (honest)
- No automatic stop or reassignment of quiet builds. A lead who goes quiet is found only by the age alert and the Head.
- No parts. A big ticket must be split well at G1; a bad split shows up late, as several tickets.
- Rerunning on every new head (merges of main too) costs CI time and reads. The strict "up to date" setting is OFF, so merges of main should be rare.
- One owner builds and tests their own work. Only G2's single read stands between them and main; the risk line must be honest.
- 21 Human rulings plus the 24-11 loop-caps approval are reversed or narrowed (list in mapping section 5). Nothing is reversed until the Human answers.
- Built work is thrown away (section 5) and the hostile tests shrink.

## 5. Migration
Hawkeye's work (stop note 21c0664). Master is landed and tested (stack-1, 3069 ran, 0 failed). The note names 33 wip branches, all BUILT and NOT RUN. The "34" figure is NOT CHECKED.
- **Reuse (24):** x-ir2, m-ir4, m-ir8 (set 600 s), y-q61b (IR-3), n-f4, y-f4b, n-import, n-q77, n-h3, m-q76b (without B4), n-checks, y-p2sl, m-ir910, y-ir16, y-epb2, y-rt14, n-e87, y-w86, n-q49, n-q53, n-q55, y-pp28, y-b23 (as the criteria record), m-b314 (as 3.7).
- **Throw away or park (7):** n-parts, y-s311, y-s312, y-s313, n-q51, n-c1 (if decision 2 is yes), m-ir2 (already superseded).
- **Partial (1):** n-gates (keep Q50, Q68; drop Q58).
- **Kept as is:** the store, XState, the generator, the adapter, the importer, scheduler.py's clock (its stall rules shrink).

Order:
1. The Human signs Lite.
2. Test pass on master, as STOP section D already plans.
3. Write 3 gate files plus the A1 alert table. Regenerate the machine (X.2, X.14).
4. Land the reuse branches one at a time, each after a green run.
5. Rewrite tests 9.1 and 9.2 for 3 gates.
6. Import, shadow run, rehearsal and cutover (7.x, unchanged). Dum-E (Phase 5) stays held until the Human lifts the hold (answer 36).

## 6. Decisions for the Human
1. Approve Lite: three gates (G1, G2, G3), one owning lead, and no parts inside a ticket. This reverses rulings 48, 75, 81, 82, 87, 88 and B4.
2. Should every new head rerun CI and the read, including a merge of main? Yes removes IR-6, but reverses 37, 78 and RULES 20.
3. Replace the automatic quiet-build stop and the loop caps with one age alert per stage. This reverses 38, 43-47, 51, 58-60, 70 and the 24-11 loop caps.
4. Acceptance proof: the tests named per criterion run in CI, the reader checks at G2, and G3 is automatic on the merged head. This narrows 52.
5. Hawkeye resumes on the Lite order above. The 7 branches listed are parked, not deleted.
