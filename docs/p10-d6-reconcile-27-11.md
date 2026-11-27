# P10 D6 reconcile (27-11): owner / pr / release in release rows

Read from code only. The real old-ledger rows and the tower shadow ledger were NOT readable here: every statement about them is NOT CHECKED.
Reported by the Head after the 16:43 re-seed: of 535 rows owner set 137, pr set 0, release not none 520.

## Where each field comes from (engine/ paths)
- Where the view row gets them: tower/views_build.py `_facts` (l.117-134) takes title, release, pr from the NEWEST event body that names a non-empty value; `build_release` l.146-150 writes them.
  The state (ticket_state) holds none of the three: dume.fold (bifrost/dume.py l.111-130) only sets stage, head, hold, escalation. The legacy kinds OWNER_SET / RELEASE_SET / PR_SET are not folded there (only importer.py l.23-25 and the old xstate list them).
- owner, seeded path: seed.py reads old row `owner`, `_text()`, puts it in the SEEDED_FROM_OLD_LEDGER body (main, event dict). `_facts` l.125 counts it only while the ticket has no claim event.
  A later BUILD_ENTRY_CHECKED pass / BUILD_REASSIGNED owner overrides it. Live path: only those claim events (l.111-114); the collector TICKET_CREATED carries no owner.
- release, seeded path: old row `release` -> body.release (and state["release"], seed.decide); a row in work with release "none" is seeded with release None, so its view release is "". "520 not none" is
  consistent with the code. Live path: no event sets it (collector.py `_issue` l.221 copies ticket, actor, evidence, title, body, labels only; RELEASE_PUBLISHED is a published tag, not a row field).
- pr, seeded path: BEFORE this change seed.py never read `pr`/`prs` of the old row; body held kind, release, title, owner only. So pr 0/535 follows from the code whatever the old rows hold.
  Whether old rows carry `pr` at all is NOT CHECKED (importer.merged_pr reads `pr` then `prs`, so the old `list --json` rows are expected to have them; the test fixtures of test_p9b_seed_fix have "pr": None).
  Live path: collector puts pr=n in the body of READY_FOR_QA, MERGED, MERGE_CONFLICT, PR_REVERTED, MERGE_DEQUEUED, check events (l.134-188), and `_facts` takes it from there.
  So a LIVE ticket gets a pr only after its first PR event; a seeded one never did unless a PR event later came for it.

## What "real ledger" must mean for D6
The release.json built from the shadow ledger (the file the hourly job and the page read), not a hand-made fixture: every field of a row must be traceable to an event in that ledger (seeded body or live event).
A seeded row's owner/pr/release must equal the old row's. D6 is provable on a seeded fixture db (below); the real-count claim needs one read of release.json on the tower (NOT CHECKED here).

## Smallest change (done on this branch, pure code, tests first)
- 61492d0 tests only: tests/test_p10_d6_seed_fields.py, 5 tests. On base: 3 fail for the right reason (pr "" instead of 2100 / 2101 / 2103 / later pr), 2 pass (owner+release reach the view row; no-number pr is no pr).
- fb0fc2b code: seed.py `old_pr` (whole number above 0, digits text, else last of `prs`; as importer.merged_pr) -> body.pr, state seed.pr; a pr that changes later is one new event, an unchanged one adds nothing.
  Result: 22 tests of test_p10_d6_seed_fields, test_p9b_seed_fix, test_p10_views and 19 of test_p9b_seed, test_p9b_seed_in_work green.
- views_build.py is unchanged: it already reads body.pr.

## Not done / needs a ruling or a real read
- Re-seed on the tower (the seed run is the Head's; adding pr makes a row whose old pr is set one new event; rows with no pr add nothing): NOT RUN.
- Whether the owner count 137/535 is right (old rows with an empty owner, or an owner later overridden by a claim event): NOT CHECKED.
- Live TICKET_CREATED still has no owner/release: a ruling (who sets them on a new ticket: claim event, or a new kind) is for the PM, not built.
- done.json D6 not edited.
