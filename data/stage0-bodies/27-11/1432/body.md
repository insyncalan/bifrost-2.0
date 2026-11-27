**Defect-follow-up / Tech Debt (ask rules text), no priority label on the ticket, row 1432, follow-up of row 1293 line 4. Say in rule 7 of the model rules text that current_title is required. Not a UI row: widths and themes do not apply. The ledger shows no owner and no labels: the owner is not set. Stage 0.**

Code read on origin/main 1e167e32 (`git -C ... show|grep`, nothing run).

## Scope in and out

In: (1) add the approved words to rule 7 of the model rules text; (2) move the sha256 pin with it. Source: the ticket body ("To do", quoted below) and the Head's word approval in NEW-WORDS line 1950.
Out: the server refusal (already built, see facts); any other rule; the page; any other file's wording.
Facts on main: `src/clark/ask.py:67` is rule 7 and holds "Copy current_title and current_owner exactly as the passages show them now; if they do not match the saved item, the change is refused." (the ticket cites `ask.py:50`: drifted, now `:67`; `RULES = """` starts at `:60`). The pin is `tests/test_ask_request.py:28` (the ticket cites `:27`: drifted by one), holding sha256 `3b7013bf21a271888da7b46121fc70274791101aa5cf9ddffd4263d83aeec0f7`, with a line-count check of 14 and the needle checks on `:25-26` beside it. I computed (read-only, in a scratch script, not in the repo) the hash of the RULES text with the one clause added at the one place the old sentence occurs: `2ae12bfefd7bad25286b2d3889a010eb1b4b47f974e08a16c85ab68bcb6392d9`, still 14 lines; the FDE re-computes it from the built text. `git grep "show them now"` finds the sentence only in `ask.py:67`. The refusal is built: `src/clark/ask_apply.py:265` raises `Refusal("no_title", NOT_A_CHANGE)` and `tests/test_ask_apply_title_1293.py:27-33` test an empty, blank and markup-only title and a missing one. The ticket's PR 2063 head 8aebe0a4 exists in the repo copy and is an ancestor of origin/main.
Size: 2 files, a few lines.
Mutation sweep: the ticket says "two reads and a mutation sweep"; see Guarded and open question 1.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Rule 7 tells the model that current_title must be present. | rule 7 reads "Copy current_title and current_owner exactly as the passages show them now; current_title is required; if they do not match the saved item, the change is refused." | no layout | no layout | `ask.py:67`; NEW-WORDS line 1950 | NEW (to write): tests/test_ask_request.py::Build::test_rule_7_says_current_title_is_required (asserts the sentence is in `ask.RULES`) |
| AP2 | The hash pin moves with the text, so the pin test passes on the new text and fails on any other change. | the sha256 on `test_ask_request.py:28` becomes the hash of the new RULES text (64 hex characters; my computed value 2ae12bfe...92d9, to be re-computed by the FDE); the line count stays 14 | no layout | no layout | `tests/test_ask_request.py:28`; `ask.py:60-67` | tests/test_ask_request.py::Build::test_the_rules_text_is_fixed (BUILT, read: it asserts the 14 lines and the sha256; its pin value changes) |
| AP3 | Nothing else in the rules text changes. | the old and new RULES differ by exactly the 1 clause "current_title is required; " (26 characters) | no layout | no layout | `ask.py:60-67` | NEW (to write): tests/test_ask_request.py::Build::test_rule_7_differs_from_the_old_text_by_the_one_clause |
| AP4 | The server refusal for a missing, blank or markup-only title stays as built. | code `no_title`, text NOT_A_CHANGE, 0 changes to `ask_apply.py` | no layout | no layout | `ask_apply.py:265`; `tests/test_ask_apply_title_1293.py:27-33` | tests/test_ask_apply_title_1293.py::test_a_change_with_an_empty_or_blank_title_is_refused (BUILT, read; stays) |

## Words

One string, already approved in NEW-WORDS line 1950 (the Head, rule 7 text for row 1432): "Copy current_title and current_owner exactly as the passages show them now; current_title is required; if they do not match the saved item, the change is refused." The ticket's own sentence says only to add "required" to the existing sentence; the approved form puts it as the clause "current_title is required". The build uses the approved form. The text is read by the model, not shown to a person.

## Source of truth

- The ticket body (below) and NEW-WORDS line 1950.
- Code on origin/main 1e167e32: `ask.py:60-67`, `test_ask_request.py:25-28`, `ask_apply.py:265`, `test_ask_apply_title_1293.py:27-33`.
- Not checked: any test run; whether another test pins the rules text indirectly (a `git grep "ask.RULES"` shows `tests/test_ai_codex.py` and others use it as an input only, not read for a pin).

## Guarded / ask

Guarded by CODEOWNERS: no. `.github/CODEOWNERS` on origin/main 1e167e32 (read in full) does not list `src/clark/ask.py` or `tests/test_ask_request.py`. The ticket itself says "This is a guarded ask path: two reads and a mutation sweep": that is the ticket's ruling, not the CODEOWNERS file; reads owed: two (the ticket's words), mutation line: see open question 1.

## Open questions

1. Is a mutation sweep owed on a text change? owner: Head; ruling: NO sweep owed, text change: PR line mutation sweep: not run (wording, Alan 19-11) (source: Head Jarvis 27-11 16:34, from Alan 19-11 ~15:20 mutation rule). Recommended: two reads as the ticket says, and one hostile check (the pin test fails when the clause is removed) instead of a full sweep.
2. Is the approved NEW-WORDS form ("current_title is required" as its own clause) the one to build, and not the ticket's "add required to the sentence"? owner: Product Manager; ruling: build the approved NEW-WORDS form, "Copy current_title and current_owner exactly as the passages show them now; current_title is required; if they do not match the saved item, the change is refused.", not the ticket's "add required to the sentence" (source: Romanoff PM comment 7128568728, 24-11; NEW-WORDS.md:1950). Recommended: the NEW-WORDS line 1950 form, because it is the approved text.

## Definition of done

DoD-1 | AP1: rule 7 says current_title is required | tests/test_ask_request.py::Build::test_rule_7_says_current_title_is_required (NEW)
DoD-2 | AP2: the pin test passes on the new text | tests/test_ask_request.py::Build::test_the_rules_text_is_fixed (BUILT; the pin value moves)
DoD-3 | AP3: the rules differ by the one clause only | tests/test_ask_request.py::Build::test_rule_7_differs_from_the_old_text_by_the_one_clause (NEW)
DoD-4 | AP4: the refusal is unchanged | tests/test_ask_apply_title_1293.py::test_a_change_with_an_empty_or_blank_title_is_refused (BUILT)

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes the done-check naming the merged head.

Signed: Wanda (AI lead)

## Standing note

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Original ticket text

The live body, every line below prefixed with "> " (verbatim, except that release numbers were removed on review 27-11):

> Row 1293 line 4 shipped with the server refusing a change whose current_title is missing, blank or markup-only (code no_title, existing NOT_A_CHANGE wording), as in PR 2063 (clark repo, head 8aebe0a4). The model rules text in src/clark/ask.py is unchanged (Jarvis ruling 03:47, 20-11): it is hash-pinned in tests/test_ask_request.py, so changing it is a deliberate edit.
>
> To do:
> - In rule 7 of the model rules text (src/clark/ask.py:50), add "required" to the sentence "Copy current_title and current_owner exactly as the passages show them now" so the model knows current_title must be present.
> - Move the hash pin with it: the sha256 line in tests/test_ask_request.py:27 (`hashlib.sha256(ask.RULES...)`).
> - This is a guarded ask path: two reads and a mutation sweep.
>
> Until then the server refuses a change with no title, so a model that omits it gets the refusal.
>
