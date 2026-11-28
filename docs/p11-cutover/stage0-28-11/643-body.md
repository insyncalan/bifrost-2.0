**Backlog (low), PARKED. AI sign-in by API key for ask clark: a Claude API key (direct Messages call) and an OpenAI API key. Priority low. Release is set on the board/ledger, not in this body; no owner is set. Stage 0 form written from the row's own text, its one comment and the repo; nothing is built. Code read on origin/main ece39f7b9 (read only, nothing run).**

## Scope in and out

Parked: the owner ruled on the row via the Specialist (comment 7075100567, 22-11 06:03 UTC): "Parked 22-11 (owner via AI lead, 09:58): clark does NOT store an API key in the keychain until the owner decides. No build. Stays Not started." Nobody builds this row until the owner decides.
In (when un-parked): a Claude API key (a new direct Messages API call; the row says there is no code for it) and an OpenAI API key for ask clark, both kept only in the keychain.
Out: the subscription sign-in routes (Claude command and ChatGPT command), which came first; any key stored anywhere but the keychain; Cards; any new visible word.
Facts on main (ece39f7b9, read): `src/clark/ai_providers.py:2-3` says "There is no key here, no keychain and no network call"; `ai_providers.py:4` names the API-key route as "a later item (#643)". `ai_connect.py:91-92` and `:308` and `ai_service.py:32` only treat an existing API-key login of the person's own command as "not signed in" (read by line; not a key route). So the row is NOT shipped and NOT superseded.
Epic/child: depends on the subscription release row #54 (shipped state not checked); related #53, #52. No children.
Mutation sweep: not run (parked, no build). If un-parked, key storage is secret-handling non-UI logic, so a sweep applies to the build.

## Five items

Size: M
Split: one piece
Risk: security
Test cases:
1. While parked, 0 API keys are stored in the keychain by clark | test: park-643-no-key-stored
2. While parked, the row has 0 PRs and 0 code changes | test: park-643-no-code-diff
3. Held: a Claude API key can be entered and is kept only in the keychain | test: test_api_key_claude_kept_in_keychain_only
4. Held: a Claude API key is used for 1 direct Messages API call | test: test_api_key_claude_direct_messages_call
5. Held: an OpenAI API key can be entered for ask clark and is kept only in the keychain | test: test_api_key_openai_kept_in_keychain_only
6. Held: a key is never written to a file, a log or the page text | test: test_api_key_never_in_file_log_or_page
7. Held: a wrong or revoked key gives a plain refusal and no crash | test: test_api_key_bad_key_refused
8. Held: the subscription routes still work unchanged beside the key route | test: test_subscription_routes_unchanged_with_key_route
9. Held: the row stays low priority and after the subscription release | test: park-643-priority-low-note
10. Held: the key-entry words are approved by the Head before the build | test: park-643-words-approved-note

Cases 1, 2, 9, 10 are manual checks (a ruling or a note, no repo test; evidence is the ledger/board value and the owner's comment). Cases 3-8 are NEW test names to write when un-parked (none exist on main; NOT CHECKED by run).

## Numbered points

Held: the points are the row's own statements and cannot be built or tested until the owner lifts the park.

| # | What | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | While parked, clark stores no API key in the keychain and nothing is built | 0 keys; 0 PRs | no layout | no layout | comment 7075100567; `src/clark/ai_providers.py:2-3` | cases 1, 2 |
| AP2 | Held: a Claude API key is given and used for a direct Messages call | 1 key, only in the keychain; 1 new direct call | no layout | no layout | row body, paragraph 2 | cases 3, 4, 6, 7 |
| AP3 | Held: an OpenAI API key is given for ask clark | 1 key, only in the keychain | no layout | no layout | row body, paragraph 2 | cases 5, 6, 7 |
| AP4 | Held: low priority, after the subscription release | priority low; depends on #54 | no layout | no layout | row body, last paragraph | case 9 |

## Words

No words are written by this row now. If un-parked, the key-entry words are new and go to the Head for approval before the build; none are drafted here.

## Source of truth

- The row text (the owner, 04-11-2026, on the #53 questions; time not checked) and comment 7075100567 (the park), both quoted below.
- `src/clark/ai_providers.py:1-5`, `ai_connect.py:91-92,308`, `ai_service.py:32` on origin/main ece39f7b9.
- Not checked: whether #54 is merged and released; the content of the other files that mention "api key" (`ai_codex.py`, `ask_claude.py`, `secret_screen.py`, Help content); any run.

## Guarded / ask

Guarded: no. CODEOWNERS on origin/main (read via git show): none of `ai_providers.py`, `ai_codex.py`, `ai_connect.py`, `ai_service.py`, `ask_claude.py`, `secret_screen.py` is listed. If a build starts, re-read CODEOWNERS then. No file is touched now. Tokens, secrets or keys handling needs the owner directly.

## Open questions

1. When, if ever, is the park lifted so a key may be stored in the keychain? owner: owner; ruling: open. Recommended: keep it parked.
2. If un-parked, which comes first, the Claude key or the OpenAI key, one PR or split? owner: Product Manager; ruling: Product Manager 28-11 06:27: wait, leave until question 1 (the park lift) is ruled.
3. Close as parked backlog, or keep open on the board? owner: the Head; ruling: Head 06:27 28-11: keep open, Not started, no release.

## Definition of done

DoD-1 | AP1: 0 keys stored by clark and 0 PRs while parked (`git log origin/main --oneline -S"keychain" -- src/clark/ai_providers.py` shows no key-store change, and the board shows Not started) | NOT CHECKABLE HERE (parked, no repo test; manual command check, names park-643-no-key-stored and park-643-no-code-diff)
DoD-2 | AP2: Claude API key route | NOT CHECKABLE HERE (parked; when un-parked: tests of cases 3, 4, 6, 7 pass)
DoD-3 | AP3: OpenAI API key route | NOT CHECKABLE HERE (parked; when un-parked: tests of cases 5, 6, 7 pass)
DoD-4 | AP4: row stays low priority (the board/ledger priority field reads low) | NOT CHECKABLE HERE (parked, no repo test; manual board read, name park-643-priority-low-note)

Signed: Cap (AI lead)

## Original ticket text

The live body (person names replaced by roles, the release number removed), every line prefixed with "> ":

> the owner, 04-11-2026, on the #53 questions: 'Start with login with subscription for Claude and OpenAI; the APIs can follow later. Create a backlog item for APIs as low priority.'
>
> The first AI release (#54) signs in through the Claude and ChatGPT subscriptions. This item is the later, optional route: a Claude API key (a new direct Messages API call; there is no code for it) and an OpenAI API key, both kept only in the keychain.
>
> **Priority:** low. **Depends on:** #54. **Related:** #53 (the review), #52. Filed by the Product Manager at the owner's instruction.
