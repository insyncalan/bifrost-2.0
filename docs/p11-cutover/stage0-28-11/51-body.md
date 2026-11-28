**Feature, priority not set on the ledger. Release: the ticket label reads v1.5 (51-orig.md, read 28-11; the board/ledger release is NOT CHECKED, so "none" and "v1.5" are not yet reconciled; v1.5 is the one checked, from the label); the owner is not set (the Head sets it). Client page, visible UI (client output). The client drafts an email to the project contact from the published page. Code read on clark origin/main ece39f7b9 (read only, nothing run). Status: ON HOLD for the client (see Open questions).**

## Scope in and out

In: on the published client page, the client can draft an email to the project contact about one item or a set of ticked items (BRD FR-94, FR-95). The same builder as the editor's (`src/clark/draft_email.py`), run inside the published page: no server, no model, nothing leaves the page but what the client copies. Actions: Copy for Outlook, Copy as text, Open in mail app (short emails only, `MAILTO_LIMIT` 2000). Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark.
Out: sending mail; any server or model call; editor Draft email (ticket 50, exists on main); any change to what publish includes beyond the contact address.
The ticket's own words (names replaced by roles): "The client can draft an email to the project contact about one item or a set of ticked items ... Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark." owner 28-10-2026 12:48: "client can use this functionality" and the same day (12:48) "Put this on hold for the client for now - editor only".
Facts on main (ece39f7b9, read): `src/clark/draft_email.py` (editor builder, `is_outside` at :209) exists; no `client_contact`, `client_email` module or `tests/test_client_email.py` file exists on main (0 matches in the file list). The client-page work sits on branch `origin/team-<named-lead>-51-client-email-r` (head 907a778e, the Product Manager's word; the commit exists in clark, `git cat-file -t` returns commit, and `git rev-parse origin/team-<named-lead>-51-client-email-r` returns 907a778e; the earlier head df0bfce8 is a commit on the same branch), NOT in main (`git merge-base --is-ancestor 907a778e origin/main` says not an ancestor). On that head 15 tests exist in `tests/test_client_email.py` (15 `def test_` lines counted by git grep; none run by me) and `tests/test_client_contact.py` exists too. The files are not on main. Not shipped, so no close.
Guarded: touches `src/clark/__main__.py` (listed in .github/CODEOWNERS, owner review) if the contact route is added there; schema and migration files NOT CHECKED against CODEOWNERS.

## Five items

Size: M
Split: one piece
Risk: visible UI
Test cases:
1. Publishing a page with a hidden row, an internal note and a team address, then drafting every kind of email, puts none of the three in any draft | test: test_no_kind_item_or_set_of_items_puts_a_hidden_row_an_internal_note_or_a_team_address_in_an_email
2. The client page offers Draft email for one item and for a set of ticked items | test: test_client_email_one_item_and_ticked_set
3. Copy for Outlook puts the HTML and text on the clipboard | test: test_client_email_copy_for_outlook
4. Copy as text puts the plain text on the clipboard | test: test_client_email_copy_as_text
5. Open in mail app is offered only when the encoded link is 2000 characters or fewer | test: test_client_email_mailto_limit
6. Only published rows and fields reach the draft (a non-published field is absent) | test: test_client_email_only_published_fields
7. A contact address on an own domain is refused by the client checks | test: test_client_contact_own_domain_refused
8. A subdomain of an own domain (mail.team.example.com for team.example.com) is refused | test: test_client_contact_subdomain_of_own_domain
9. The contact name holds no line break or hidden character | test: test_client_contact_name_no_line_break
10. The own-domain setting has a screen or a first-run prompt, so the guard is not empty by default | test: test_own_domains_has_a_screen
11. Drafting an email changes nothing in clark (no store write) | test: test_client_email_never_writes_to_the_store
12. The published file builds and passes the build check | test: test_build_page_check_with_client_email

Case 1 is a named test on the branch (`tests/test_client_email.py:255` on 907a778e, not on main, not run by me). Cases 2-12 carry NEW names; the other 14 tests in `tests/test_client_email.py` on the branch may already cover some of them, and which is NOT CHECKED (no run, no case-by-case read). The text "tests not written" is wrong for the branch: the tests exist there, only the names below are NEW.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Client page drafts an email for one or ticked items | 3 actions: Copy for Outlook, Copy as text, Open in mail app (mail app only at 2000 characters or fewer) | 1400 and 900 (the standard pair; other widths NOT CHECKED, the Product Manager names them) | NOT CHECKED (to set) | ticket text, BRD FR-94/95 | cases 2-5 |
| AP2 | No hidden row, internal note or team address in any draft | 0 of the 3 | no layout | no layout | ticket text | case 1 |
| AP3 | Contact address passes the client checks | 2 forms refused: the exact own domain and a subdomain of it; 1 more check: no line break or hidden character in the contact name | no layout | no layout | `src/clark/draft_email.py:209` (main) | cases 7-10 |
| AP4 | A draft never changes clark | 0 store writes | no layout | no layout | ticket text | case 11 |
| AP5 | The visible words (button names, empty-state lines) are approved before a build | 1 word list approved by the Product Manager | no layout | no layout | `## Words` below | none, because the approval is a comment |
| AP6 | The published page is checked by eye at the widths and themes the Product Manager names | screenshots at 1400 and 900 px, in the themes named | 1400 and 900 | NOT CHECKED (to set) | Product Manager names them | none, because it is by eye |
| AP7 | The hold of 28-10 is lifted by a owner comment on the ticket before any build | 1 owner comment on the ticket (id named in the PR) | no layout | no layout | Owner 28-10-2026 hold comment; Open questions 1 | none, because it is a comment |
| AP8 | The published file builds and passes the build check | 0 build check failures | no layout | no layout | ticket text | case 12 |

## Words

Button names: "Open in your mail app" is an existing word (NEW-WORDS.md:221; the ticket says Open in mail app, the approved word is the longer one). "Copy for Outlook" [marker: NEEDS-HEAD-LINT-TOKEN]. "Copy as text" is in NEW-WORDS.md (line 2042 cites it). The empty-state lines are not listed in the ticket; NOT CHECKED: the other words on the branch. The Product Manager approves the words before a build.

## Source of truth

- Ticket text and the 28-10 hold comment (owner), the 31-10 reader comment (MEDIUM: hold not lifted on the ticket; own_domains has no screen; LOW: exact-match domain, line breaks in name).
- Code read on origin/main ece39f7b9: `src/clark/draft_email.py` (header, `src/clark/draft_email.py:209` `is_outside`), `.github/CODEOWNERS`.
- Not checked: the branch code and tests, BRD FR-94/95, tickets 39, 43, 49, 50 state, any test run.

## Open questions

1. Is the hold of 28-10 lifted for the client? owner: owner; ruling: open. The ticket has no un-hold; the branch cites "the owner, 31-10-2026". Recommended: the owner writes one line on the ticket lifting or keeping the hold.
2. Answer on ticket 49 (a dependency named in the ticket): what is it and is it given? owner: owner; ruling: open. NOT CHECKED. Recommended: the owner or the Product Manager reads ticket 49 and writes what it gives on this ticket; until then the dependency stays open and NOT CHECKED.
3. Reader findings of 31-10 (own_domains screen, subdomain match, line break in name): fix in this ticket (cases 8-10) or file as Tech Debt? owner: Product Manager; ruling: fix in this ticket, binding after the hold lifts (Product Manager). Recommended: fix in this ticket, they guard client output.
4. Which AI lead holds it now (ticket named a named lead team)? owner: the Head; ruling: Head 06:27 28-11: Head names the lead team when the hold lifts; body keeps 'lead team'. Recommended: the Head names the lead team when he lifts the hold; the body keeps 'lead team' until then.

## Definition of done

DoD-1 | AP1: the client page drafts an email for one item and for ticked items, with Copy for Outlook, Copy as text and the mail-app limit | NOT CHECKABLE HERE (the file `tests/test_client_email.py` is on branch 907a778e, not main; these names are NEW, mapping to the branch tests NOT CHECKED: test_client_email_one_item_and_ticked_set, test_client_email_copy_for_outlook, test_client_email_copy_as_text, test_client_email_mailto_limit)
DoD-2 | AP2: no draft carries a hidden row, internal note or team address | tests/test_client_email.py::test_no_kind_item_or_set_of_items_puts_a_hidden_row_an_internal_note_or_a_team_address_in_an_email (on branch 907a778e line 255, not main; not run)
DoD-3 | AP3: the contact address passes the client checks | NOT CHECKABLE HERE (the file `tests/test_client_email.py` is on branch 907a778e, not main; these names are NEW, mapping to the branch tests NOT CHECKED: test_client_contact_own_domain_refused, test_client_contact_subdomain_of_own_domain, test_client_contact_name_no_line_break, test_own_domains_has_a_screen)
DoD-4 | AP4: a draft changes nothing in clark | NOT CHECKABLE HERE (the file is on branch 907a778e, not main; the name is NEW, mapping NOT CHECKED: test_client_email_never_writes_to_the_store)
DoD-5 | AP5: the words are approved | NOT CHECKABLE HERE (a Product Manager APPROVE comment naming the word list, no test file)
DoD-6 | AP6: by eye on the published page at the widths and themes the Product Manager names | NOT CHECKABLE HERE (UI; evidence: screenshots)
DoD-7 | AP7: the hold is lifted by a owner comment on the ticket | NOT CHECKABLE HERE (the comment exists, its id is named in the PR; no test file)
DoD-8 | AP8: the published file builds (`build_page --check` OK) | NOT CHECKABLE HERE (the file is on branch 907a778e, not main; the name is NEW, mapping NOT CHECKED: test_build_page_check_with_client_email)

Signed: Cap (AI lead)

## Original ticket text

> The client can draft an email to the project contact about one item or a set of ticked items (BRD FR-94, FR-95). The same builder as the editor's, run inside the published page: no server, no model, nothing leaves the page but what the client copies. Copy for Outlook, Copy as text, Open in mail app (short emails only). Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark.
>
> Done when: to be written at the readiness check (Team/04). It includes a test that publishes a page with a hidden row, an internal note and a team address, and finds none of them in any drafted email.
> Size: M. Review: Full (client output). Team: a named lead (owner, 28-10-2026: "team will be the two named leads"; the Head may rebalance).
> Depends on: #50 (the editor's Draft email), #39 (publish), #43 (client checks), and the owner's answer on #49.
> From: Owner, 28-10-2026: "client can use this functionality". Filed by Product Manager.
