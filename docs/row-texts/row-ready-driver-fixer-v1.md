**Feature (Bifrost 2.0, Pipeline, release none, P0, Row ROW? number from Jarvis): the Ready driver FIXES a non-compliant ticket body (fixer job rewrites it to the template, re-lint, restamp, 2 retries, then escalate) instead of only sending a make_it_compliant job to the lead (Alan 14:37 via Wanda, G11 row).**

## Scope in and out

In: engine/bifrost/ready_driver.py (today `drive` only decides: a failing ticket gets ONE job of KIND "make_it_compliant" to its lead, a compliant Backlog ticket gets a move; there is no function named make_it_compliant and nothing raises: the only raise is DriverError for live=True without writers, ready_driver.py:47-48). New pure module engine/bifrost/ready_fix.py (the fix loop with injected adapters), tests, sweep.json action unchanged until the live wiring piece.
LIVE, NO SHADOW MODE: Alan's order overrides the usual "shadow first" rule (plan O8 / the shadow default of `drive`, ready_driver.py:4). The fix loop has no `live=False` branch for its writes. Safety comes from the gates below (lint decides, compare-and-set, 2 retries, escalate), not from a dry run. The existing `drive` report-only path (live=False) stays for the decisions (jobs, moves) and its tests.
Out: the content of the fixer itself if it is an LLM (open question 1); the tower files (gates/ticket_lint.py = board lint L7+L8, the REVIEW stamp writer, the ISSUEBODY store code): NOT CHECKED, not in this repo; Dum-E allow rules (Wanda); changing the template or ready.py lint codes.
Rule used: a missing fact is NOT CHECKED and goes to escalation, never made up and never a pass. The fixer's output is never trusted: only the lint decides.

## Numbered points

| AP1 | a compliant body (ready_lint ok, board lint pass, stamp current, hash equals stored) is not touched: fixer called 0 times, 0 body writes, 0 stamps | 0 calls, 0 writes | no layout | no layout | tests | engine/tests/test_ready_fix.py::Fix::test_compliant_body_untouched |
| AP2 | a non-compliant body (e.g. codes SIZE, CASES_COUNT) is rewritten by the fixer, the new body passes `ready.ready_lint` and keeps the five-item section format (Size, Split, Risk, 5 to 10 `<statement> \| test: <name>` cases) | ok True after 1 fix | no layout | no layout | tests | engine/tests/test_ready_fix.py::Fix::test_noncompliant_body_is_fixed_to_template |
| AP3 | the fix does not change the meaning: every line of the old body outside the five-item section is byte-identical in the new body, and every test name and statement of the old section is still in the new one; the fixer may only reformat or fill from facts already in the body; a fact the body lacks (no test name, no size) is NOT CHECKED and escalated, never invented | 0 invented lines | no layout | no layout | tests | engine/tests/test_ready_fix.py::Guard::test_outside_section_unchanged ; ::test_missing_fact_is_not_checked_not_invented |
| AP4 | re-lint after every fix with the same pure `ready.ready_lint` (and the injected board lint); a fixer that returns a body that still fails counts as a failed try | lint called after each try | no layout | no layout | tests | engine/tests/test_ready_fix.py::Fix::test_relint_after_every_fix |
| AP5 | restamp (the REVIEW stamp / gate0 stamp) is called only after a clean re-lint, once, on the new body sha; never on a failed lint | 0 stamps on fail, 1 on pass | no layout | no layout | tests | engine/tests/test_ready_fix.py::Fix::test_restamp_only_on_clean_lint |
| AP6 | at most 2 RETRIES: first try plus 2 retries = 3 fixer calls at most; after the third failed lint the ticket is escalated and no further call is made | calls <= 3 | no layout | no layout | tests | engine/tests/test_ready_fix.py::Retry::test_two_retries_then_escalate |
| AP7 | escalation sends the Words text below once to each of notifier.ESCALATE_TO (Jarvis, Wanda) through notifier.notify (dedupe by ticket, lead, reason, Dubai day); a failed send stays pending and is tried again | 1 note, 2 recipients | no layout | no layout | tests | engine/tests/test_ready_fix.py::Escalate::test_escalation_text_and_targets |
| AP8 | idempotent: a second run on a ticket already fixed and stamped (hash equals stored, stamp current) writes nothing; a second run on an escalated ticket does not escalate again the same day and does not call the fixer again until the body sha changes | 0 writes second run | no layout | no layout | tests | engine/tests/test_ready_fix.py::Idem::test_second_run_writes_nothing ; ::test_escalated_ticket_not_refixed_same_body |
| AP9 | the body write is compare-and-set on the body sha: it carries the sha of the body that was read; if the stored body changed meanwhile (an edit by a human) the write is refused, nothing is stamped, the fixer result is dropped and the ticket is re-read next sweep | refused on mismatch | no layout | no layout | tests | engine/tests/test_ready_fix.py::Cas::test_stale_sha_write_is_refused |
| AP10 | crash safety: the order is (1) save original body, (2) write new body by CAS, (3) re-lint the stored body, (4) restamp. A crash after (2) before (4) leaves a new lint-clean body with a stale or no stamp: the next sweep sees STAMP_STALE, finds the lint clean, does NOT call the fixer, only restamps. A crash after (1) before (2) changes nothing | restamp only on resume | no layout | no layout | tests | engine/tests/test_ready_fix.py::Crash::test_crash_between_rewrite_and_restamp_resumes_with_restamp_only |
| AP11 | the fixer output is never trusted: a body that lints clean in the fixer's own report but fails `ready_lint` here is a failed try; a fixer that raises, times out or returns a non-string is a failed try (counted, then escalated) | counted as try | no layout | no layout | tests | engine/tests/test_ready_fix.py::Retry::test_fixer_claim_ignored_lint_decides ; ::test_fixer_error_counts_as_try |
| AP12 | `drive` hands a failing ticket to the fix loop (instead of the lead job) only for the codes the template can repair (ready lint codes and STAMP_*/HASH_DIFFERS); BOARD_LINT-only failures and no body / no lead stay NOT CHECKED as today | existing 9 tests of test_p1_ready_driver.py unchanged | no layout | no layout | tests | engine/tests/test_p1_ready_driver.py (all existing) ; engine/tests/test_ready_fix.py::Drive::test_drive_routes_fixable_codes |
| AP13 | the original body is kept: each fix stores (ticket, old sha, old body, new sha, try number, time) in the history before the write, so a rollback is a CAS write of the old body | 1 history row per write | no layout | no layout | tests | engine/tests/test_ready_fix.py::History::test_original_kept_before_write |

## Words

Escalation message (for approval, sent to Jarvis and Wanda, one per ticket per day):
"READY FIX FAILED: ticket <N> body still fails the Ready template after 1 try and 2 retries. Failing codes: <codes>. The body was left as the last lint-clean version (or unchanged). Nothing was invented. The ticket needs a human edit; it stays in Backlog. Original body kept (sha <sha8>)."
When a fact was missing: "READY FIX NOT CHECKED: ticket <N>: <the missing fact, e.g. no test name for case 3>. Needs the owner to supply it."

## Source of truth

engine/bifrost/ready_driver.py (drive, check), engine/bifrost/ready.py (ready_lint, five_items_hash, section_lines), engine/bifrost/notifier.py (ESCALATE_TO = Jarvis, Wanda; notify), engine/tower/daily_cut.py:243 (alert_jarvis, the sender pattern via wo.py send), engine/rules/sweep.json lines 16-17 (stage 0 and 1 `intake_check` fail -> job make_it_compliant), engine/bifrost/seed_stage.py and entry_check.py (REVIEW stamp rules), tools/feed_events.py + engine/bifrost/feed.py (ISSUEBODY refresh by Dum-E issue.get), the template: the `## Five items` section (Size, Split, Risk, Test cases 5 to 10 with `| test: name`).

## Guarded

GUARDED: no CODEOWNERS file in the repo (only .github/workflows found, checked on origin/main 0b32a93 local checkout; the fetch failed, no credentials, so main may be newer: NOT CHECKED). Engine and test files only. A guard on sweep.json or Dum-E allow rules: NOT CHECKED.

## Open questions

1. What is the fixer? Nothing in engine/ tools/ docs/ is a fixer or rewriter today (grep fixer/rewrite finds no body rewriter). Options: (a) deterministic code (normalise headings, number the cases, add `| test:` only when the name is already in the body): safe, small, fixes only format; (b) an LLM job (Dum-E/agent) rewriting to the template: covers more but can invent; needs AP3 guards and a lead. Recommendation: (a) first, (b) as the injected fixer for what (a) cannot repair, same loop.
2. Who runs it live: the tower sweep (sweep.json job make_it_compliant) or Dum-E? The sweep runner (test_p2_sweep_runner) exists; no caller of ready_driver.drive found in tools/, engine/tower or engine/live_kv. Needs Jarvis.
3. Where the new body is PUBLISHED: Dum-E is the only process that reads or writes GitHub, so a GitHub issue edit needs a Dum-E op (issue.edit / issue.update?) and an allow rule from Wanda; the repo has only issue.get (feed_events.py:47). NOT CHECKED that an edit op exists.
4. The body store and CAS: ISSUEBODY (KV bucket, key = ticket number) is read only here; its write path, its revision/sha field and CAS support are tower side: NOT CHECKED. If the KV has revisions, CAS = KV update with the last revision; else the compare is the five-item hash plus the full body sha at read time, then a GitHub edit.
5. The REVIEW stamp / gate0 stamp: written by tower code (gates/ticket_lint.py, board lint L7+L8; stamp is "the last REVIEW APPROVE stamp in the body or a comment, matches the current hash"). Does a restamp need a new READ APPROVE by a human reviewer (then the fixer cannot restamp alone) or may the driver write it? Needs Alan or Jarvis; if a human must approve, restamp becomes "request re-review" and AP5 changes.
6. Is a body edit allowed after Ready (stage 1+)? feed.py names BODY_CHANGED at stage 1 and BODY_CHANGED_IN_FLIGHT at stages 2-4: the loop should run at stages 0 and 1 only (as `drive`).
7. History for rollback: where kept (ledger event BODY_FIXED with old body? tower file?). Proposal: a ledger note with the old body sha and a copy in a file under the tower state dir.
8. Row number and type (Feature vs Tech Debt): set by Jarvis.

## Definition of done

DoD-1 | AP1: compliant body untouched | engine/tests/test_ready_fix.py::Fix::test_compliant_body_untouched
DoD-2 | AP2: non-compliant body fixed to template | engine/tests/test_ready_fix.py::Fix::test_noncompliant_body_is_fixed_to_template
DoD-3 | AP3: meaning kept, nothing invented | engine/tests/test_ready_fix.py::Guard::test_missing_fact_is_not_checked_not_invented
DoD-4 | AP4 and AP5: re-lint every fix, restamp only on clean lint | engine/tests/test_ready_fix.py::Fix::test_restamp_only_on_clean_lint
DoD-5 | AP6: 2 retries then escalate | engine/tests/test_ready_fix.py::Retry::test_two_retries_then_escalate
DoD-6 | AP7: escalation text and targets | engine/tests/test_ready_fix.py::Escalate::test_escalation_text_and_targets
DoD-7 | AP8: idempotent | engine/tests/test_ready_fix.py::Idem::test_second_run_writes_nothing
DoD-8 | AP9: compare-and-set | engine/tests/test_ready_fix.py::Cas::test_stale_sha_write_is_refused
DoD-9 | AP10: crash between rewrite and restamp | engine/tests/test_ready_fix.py::Crash::test_crash_between_rewrite_and_restamp_resumes_with_restamp_only
DoD-10 | AP11: lint decides | engine/tests/test_ready_fix.py::Retry::test_fixer_claim_ignored_lint_decides
DoD-11 | AP12: existing driver tests unchanged | engine/tests/test_p1_ready_driver.py
DoD-12 | AP13: original kept | engine/tests/test_ready_fix.py::History::test_original_kept_before_write

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head. Live wiring piece: NOT CHECKED until the tower side (open questions 3, 4, 5) is answered.

## Build plan

Piece a (S, pure, no I/O): engine/bifrost/ready_fix.py `fix_ticket(ticket, body, adapters, max_retries=2)` with injected `fixer(body, codes)`, `lint(body)`, `write_body(ticket, new, expect_sha)`, `keep(old)`, `restamp(ticket, sha)`, `escalate(ticket, text)`; AP1-AP11, AP13 tests with fakes. Touches: engine/bifrost/ready_fix.py (new, ~120 lines), engine/tests/test_ready_fix.py (new). Risk: low (no caller). ETA first draft PR: about 2 hours of build plus a read.
Piece b (S): the deterministic fixer (option a) in the same module or ready_fixer.py: headings, numbering, `| test:` format, size/risk normalisation; AP3 guards. Risk: medium (meaning change on rewrite): guarded by the byte-identical outside-section check and the lint. Touches ready_fixer.py, tests.
Piece c (M, live wiring, last): the `drive` routing (AP12) in ready_driver.py, the real adapters (ISSUEBODY read, Dum-E body edit op with CAS, stamp writer, notifier.notify to ESCALATE_TO with the alert_jarvis sender pattern), sweep.json action. Touches ready_driver.py, sweep.json, tools wiring. Risk: HIGH (live writes to real issues, no shadow): blocked on open questions 2 to 5; a kill switch (env flag read each sweep) is recommended even though shadow is not used.

## Five items

Size: M
Split: pieces a, b, c above (a and b are separate PRs; c waits for the tower answers)
Risk: data
Test cases:
1. a compliant body is untouched | test: engine/tests/test_ready_fix.py::Fix::test_compliant_body_untouched
2. a non-compliant body is fixed to the template | test: engine/tests/test_ready_fix.py::Fix::test_noncompliant_body_is_fixed_to_template
3. a missing fact is NOT CHECKED, never invented | test: engine/tests/test_ready_fix.py::Guard::test_missing_fact_is_not_checked_not_invented
4. restamp only after a clean re-lint | test: engine/tests/test_ready_fix.py::Fix::test_restamp_only_on_clean_lint
5. two retries then escalate | test: engine/tests/test_ready_fix.py::Retry::test_two_retries_then_escalate
6. a stale body sha write is refused | test: engine/tests/test_ready_fix.py::Cas::test_stale_sha_write_is_refused
7. a crash between rewrite and restamp resumes with the restamp only | test: engine/tests/test_ready_fix.py::Crash::test_crash_between_rewrite_and_restamp_resumes_with_restamp_only
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
