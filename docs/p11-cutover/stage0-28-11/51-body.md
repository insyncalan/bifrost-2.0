**Feature, priority not set on the ledger. Release is set on the board/ledger, not in this body; the owner is not set (the Head sets it). Client page, visible UI (client output). The client drafts an email to the project contact from the published page. Code read on clark origin/main ece39f7b9 (read only, nothing run). Status: ON HOLD for the client (see Open questions).**

## Scope in and out

In: on the published client page, the client can draft an email to the project contact about one item or a set of ticked items (BRD FR-94, FR-95). The same builder as the editor's (`src/clark/draft_email.py`), run inside the published page: no server, no model, nothing leaves the page but what the client copies. Actions: Copy for Outlook, Copy as text, Open in mail app (short emails only, `MAILTO_LIMIT` 2000). Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark.
Out: sending mail; any server or model call; editor Draft email (ticket 50, exists on main); any change to what publish includes beyond the contact address.
The ticket's own words (names replaced by roles): "The client can draft an email to the project contact about one item or a set of ticked items ... Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark." Human 28-10-2026: "client can use this functionality" and the same day "Put this on hold for the client for now - editor only".
Facts on main (ece39f7b9, read): `src/clark/draft_email.py` (editor builder, `is_outside` at :209) exists; no `client_contact`, `client_email` module or `tests/test_client_email.py` file exists on main (0 matches in the file list). The client-page work sits on branch `origin/team-lang-51-client-email-r` (head df0bfce8), NOT in main (merge-base check: not an ancestor of main). Not shipped, so no close.
Guarded: touches `src/clark/__main__.py` (listed in .github/CODEOWNERS, Human review) if the contact route is added there; schema and migration files NOT CHECKED against CODEOWNERS.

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

Cases 1 is a named test on the branch (read by the reader 31-10, not on main, not run by me). Cases 2-12 are NEW names, except where the branch already has a test of the same meaning (NOT CHECKED which).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Client page drafts an email for one or ticked items | 3 actions: Copy for Outlook, Copy as text, Open in mail app | NOT CHECKED (to set) | NOT CHECKED (to set) | ticket text, BRD FR-94/95 | cases 2-5 |
| AP2 | No hidden row, internal note or team address in any draft | 0 of the 3 | n/a | n/a | ticket text | case 1 |
| AP3 | Contact address passes the client checks | exact domain and subdomain refused | n/a | n/a | `draft_email.py:209` (main) | cases 7-10 |
| AP4 | A draft never changes clark | 0 store writes | n/a | n/a | ticket text | case 11 |

## Words

The visible words (button names, empty-state lines) are not listed in the ticket. NOT CHECKED: the words on the branch. The Product Manager approves the words before a build.

## Source of truth

- Ticket text and the 28-10 hold comment (Human), the 31-10 reader comment (MEDIUM: hold not lifted on the ticket; own_domains has no screen; LOW: exact-match domain, line breaks in name).
- Code read on origin/main ece39f7b9: `src/clark/draft_email.py` (header, `is_outside` :209), `.github/CODEOWNERS`.
- Not checked: the branch code and tests, BRD FR-94/95, tickets 39, 43, 49, 50 state, any test run.

## Open questions

1. Is the hold of 28-10 lifted for the client? owner: Human. The ticket has no un-hold; the branch cites "the owner, 31-10-2026". Recommended: the Human writes one line on the ticket lifting or keeping the hold.
2. Answer on ticket 49 (a dependency named in the ticket): what is it and is it given? owner: Human. NOT CHECKED. Recommended: the Human or the Product Manager reads ticket 49 and writes what it gives on this ticket; until then the dependency stays open and NOT CHECKED.
3. Reader findings of 31-10 (own_domains screen, subdomain match, line break in name): fix in this ticket (cases 8-10) or file as Tech Debt? owner: Product Manager. Recommended: fix in this ticket, they guard client output.
4. Which AI lead holds it now (ticket named the named lead team)? owner: Head. Recommended: the Head names the lead team when he lifts the hold; the body keeps 'lead team' until then.

## Definition of done

DoD-1 | the hold is lifted by a Human comment on the ticket | check: the comment exists (id named in the PR)
DoD-2 | cases 1-12 pass | `python3 dev/run_tests.py` for the named tests, all green
DoD-3 | no draft carries a hidden row, internal note or team address | case 1 test green
DoD-4 | the published file builds | `build_page --check` OK
DoD-5 | the words are approved | Product Manager APPROVE naming the word list
DoD-6 | by eye on the published page at the widths and themes the Product Manager names | NOT CHECKABLE HERE (UI; evidence: screenshots)

Signed: AI lead

## Original ticket text

> The client can draft an email to the project contact about one item or a set of ticked items (BRD FR-94, FR-95). The same builder as the editor's, run inside the published page: no server, no model, nothing leaves the page but what the client copies. Copy for Outlook, Copy as text, Open in mail app (short emails only). Only published rows and fields; the contact address goes through the client checks. A draft email never carries a change into clark.
>
> Done when: to be written at the readiness check (Team/04). It includes a test that publishes a page with a hidden row, an internal note and a team address, and finds none of them in any drafted email.
> Size: M. Review: Full (client output). Team: lead team (Human, 28-10-2026: "team will be the two named leads"; Head may rebalance).
> Depends on: #50 (the editor's Draft email), #39 (publish), #43 (client checks), and the Human's answer on #49.
> From: Human, 28-10-2026: "client can use this functionality". Filed by Product Manager.
