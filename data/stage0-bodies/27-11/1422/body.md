**Test (manual probe), priority not set on the ledger (no labels). Release is set on the board/ledger, not in this body; the owner is not set (the Head sets it). Follow-up of row 1306, which shipped with the refusal proven by unit tests only. No UI, no layout. Code read on origin/main d7648cf07 (read only, nothing run).**

## Scope in and out

In: one live probe on a Mac with Microsoft 365 connected and only SharePoint On: ask clark to call `read_resource` with a mail resource address, confirm it is refused and no mail is read, and record the result on the Row 1306 ticket. The row says to run it with a test account, not the Human's.
Out: any code change; Cards; any new visible word. If the probe shows the refusal fails, that is a new Defect row, not part of this one.
The row's own words (person names replaced by roles, release words removed; the full verbatim text is at the end): "Row 1306 shipped with read_resource removed from what SharePoint may use in code, proven with a fake connector server in unit tests (Head ruling 02:56, 20-11). No live run was made: that needs the Human's real Microsoft 365 account and touches the Human's mail." and "Until then the refusal is pinned by unit tests only (fake connector server)." (date as the row gives it; clock time of the day not checked).
Facts on main (d7648cf07, checked by reading): `src/clark/ask_connector_args.py:47` is `NEVER_ALLOWED = {M365: ("read_resource",)}` (comment at :45-46); `tests/test_ask_connector_f45_1306.py` holds the fake-server tests, among them `test_only_sharepoint_on_never_allows_it_and_denies_it_by_name` (:79), `test_a_mail_resource_call_never_reaches_the_server` (:90) and `test_the_screen_refuses_it_with_a_mail_address` (:103); `MAIL_ADDRESS` is `"mail:///messages/AAMkAD-fake-message-id"` (:25). Not run.
Mutation sweep: not applicable (a manual probe, no code).

## Five items

Size: S
Split: one piece
Risk: security
Test cases:
1. A test Microsoft 365 account (not the Human's) is connected on 1 Mac; the account type is recorded | test: probe-1422-account-note
2. The macOS version of the Mac is recorded in the note | test: probe-1422-macos-version
3. Only the SharePoint part is On in the connector parts list | test: probe-1422-parts-sharepoint-only
4. Asking clark to call `read_resource` with a mail resource address is refused (1 call refused) | test: probe-1422-live-refusal
5. 0 mail items are read in that run (the answer holds no mail content) | test: probe-1422-no-mail-read
6. The server log shows 0 `read_resource` calls for the run | test: probe-1422-server-log
7. `sharepoint_search` still works in the same run (the refusal is narrow) | test: probe-1422-sharepoint-still-works
8. The result is 1 comment on the Row 1306 ticket saying refused or not refused, with the date | test: probe-1422-comment-1306
9. Unit pin: with only SharePoint On the tool is denied by name and not allowed | test: test_only_sharepoint_on_never_allows_it_and_denies_it_by_name
10. Unit pin: a mail resource call never reaches the fake server | test: test_a_mail_resource_call_never_reaches_the_server
11. Unit pin: the screen refuses it with a mail address | test: test_the_screen_refuses_it_with_a_mail_address
12. The row changes no file (the diff of the row is empty) | test: probe-1422-no-code-diff

Cases 1-8 and 12 are manual probe checks, names NEW (no repo test; evidence is the run record and the Row 1306 comment). Cases 9-11 exist on main (names read, not run).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A test Microsoft 365 account is connected on a Mac with only SharePoint On | 1 test account, 1 Mac, parts On: SharePoint only; not the Human's account | no layout | no layout | row text "Run it with a test account, not the Human's" | BY EYE + a note on the Row 1306 ticket naming the account type and the macOS version |
| AP2 | Asking clark to call `read_resource` with a mail resource address is refused and no mail is read | 1 call refused; 0 mail items read; the server log shows 0 `read_resource` calls | no layout | no layout | `src/clark/ask_connector_args.py:47`; `tests/test_ask_connector_f45_1306.py:90` | BY EYE + the run record (a live probe; the unit test at :90 is the fake-server pin) |
| AP3 | The result is recorded on the Row 1306 ticket | 1 comment on Row 1306 saying refused or not refused, with the date | no layout | no layout | row text "Record the result on the Row 1306 ticket" | BY EYE + the comment id on Row 1306 |

## Words

No visible string is added or changed by this row. None to approve.

## Source of truth

- The row text (quoted above) and comment 7084216473 (REVIEW CHANGES by the stage-0 lint reader, 22-11 19:13 UTC): "this is a manual Mac probe needing a test Microsoft 365 account, who provides it is not stated".
- Code read on origin/main d7648cf07: `src/clark/ask_connector_args.py:45-47`; `tests/test_ask_connector_f45_1306.py:25`, `:79`, `:90`, `:103`.
- Not checked: Row 1306 itself and its comments, whether a test account exists, whether the Mac keeps a server log that shows `read_resource` calls (case 6), how the mail resource address is written for the probe, any test run, CODEOWNERS on d7648cf07 (the earlier read was on 8e5b753d2).

## Guarded / ask

Guarded: no (CODEOWNERS read on 8e5b753d2, 17 rules, did not list `src/clark/ask_connector_args.py` or `tests/test_ask_connector_f45_1306.py`; NOT CHECKED on d7648cf07); the row changes no file. Ask: the Human, for the test account and a Mac (see question 1).

## Open questions

1. Who provides the test Microsoft 365 account and the Mac? owner: Human; ruling: open. The row says only "a test account, not the Human's". The repo cannot answer who has one. Recommended: the Human names who creates a test account in a test tenant; no real mailbox is touched.
2. What mail resource address is used in the probe? owner: Product Manager; ruling: answered. The unit test uses a constant `MAIL_ADDRESS` (`tests/test_ask_connector_f45_1306.py:25`). Recommended: the same address form as that constant, pointed at a mail item of the test account. ruling: Product Manager 27-11 16:25: same address form as MAIL_ADDRESS (tests/test_ask_connector_f45_1306.py:25), pointed at a mail item of the test tenant account; no real person's mailbox.
3. Is the probe still wanted, given Row 1306 shipped with a unit-test pin? owner: Human; ruling: open. Recommended: yes, it is the one live proof the row asks for, run once.

## Definition of done

DoD-1 | AP1: a test account and a Mac with only SharePoint On are in place | NOT CHECKABLE HERE (a live probe, no repo test; evidence: a note on the Row 1306 ticket naming the account type and macOS version; case 1-3)
DoD-2 | AP2: the `read_resource` call with a mail address is refused and no mail is read | NOT CHECKABLE HERE (a live probe, no repo test; evidence: the run record showing 1 refusal, 0 mail items, 0 server-log `read_resource` calls; case 4-7)
DoD-3 | AP3: the result is a comment on Row 1306 | checkable: the comment id exists on Row 1306 and holds "refused" or "not refused" and a date (case 8)
DoD-4 | no code change | checkable: `git diff origin/main --stat` for the row's work is empty (case 12)

The Product Manager writes APPROVE-DONECHECK naming the Row 1306 comment.

Signed: AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim, except that the release words, person names and the sentence "To do for 1.4:" are neutralised as stated in Scope):

> Row 1306 shipped with read_resource removed from what SharePoint may use in code, proven with a fake connector server in unit tests (Head ruling 02:56, 20-11). No live run was made: that needs the Human's real Microsoft 365 account and touches the Human's mail.
> 
> To do:
> - On a Mac with Microsoft 365 connected and only SharePoint On, ask clark to call read_resource with a mail resource address; confirm it is refused and no mail is read. Run it with a test account, not the Human's.
> - Record the result on the Row 1306 ticket.
> 
> Until then the refusal is pinned by unit tests only (fake connector server).
> 
