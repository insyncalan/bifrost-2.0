**Defect, LOW (the row's own words: "Why it is LOW: these need someone to hide a name on purpose; the real tree has none"). Public-copy tool, a CODEOWNERS-guarded file. Row 151, ledger stage 0, owner not set, labels empty. Release is set on the board/ledger, not in this body. Code read on clark origin/main ece39f7b9 (`git show`, nothing run). The Product Manager's NOT READY check of 20-11 (comment 7048416086) is answered below; the Product Manager ruled Q1 to Q4 on 24-11 (comment 7128582470). Not an epic; no child rows named in the ticket (not checked on the board).**

## Five items

Size: L
Split: two pieces, if the Head agrees (question 5): PR A encodings (AP1 to AP6, AP11); PR B depth, kinds, wording and speed (AP8, AP10, AP12). AP7 is built; AP9 is a dry run by the FDE.
Risk: security
Test cases:
1. A name in base64 (any of the 4 alignments, also base64url) is refused by file number, the word never printed | test: test_a_name_in_base64_is_refused_by_file_number_only
2. A name in hex (spaces, colons, \x) is refused the same way | test: test_a_name_in_hex_is_refused_by_file_number_only
3. A name in ROT13 (names of 5 letters or more) is refused the same way | test: test_a_name_in_rot13_is_refused_by_file_number_only
4. A reversed name (5 letters or more) is refused the same way | test: test_a_reversed_name_is_refused_by_file_number_only
5. A name with a Cyrillic look-alike letter is refused the same way | test: test_a_name_with_a_look_alike_letter_is_refused_by_file_number_only
6. A name with a combining accent is refused the same way | test: test_a_name_with_a_combining_accent_is_refused_by_file_number_only
7. A name of 5 letters or more inside a longer word is refused; a 4-letter name stays whole-word only (exists on main, read, not run) | test: test_the_long_names_are_found_inside_a_longer_word_and_the_short_ones_are_not
8. A name in 4 layers of entities is found and a 5th layer is refused with its own kind | test: test_a_name_in_four_layers_of_entities_is_found_and_a_fifth_is_refused
9. A hidden copy prints its own kind with a next step, 0 occurrences of the word | test: test_a_hidden_copy_has_its_own_kind_with_a_next_step
10. A name in 76-character base64 lines is found at any line break (4 positions) | test: test_a_name_in_wrapped_base64_is_found_at_any_line_break
11. 0 refusals in 25 random base64 files of 1 MB and in the 5 MB file | test: test_random_data_is_not_refused_by_chance
12. The guard grows under GROWTH_LIMIT 6.5 on 5 MB input | test: test_the_hidden_name_forms_are_quick_on_a_five_megabyte_file
13. The real tree still passes the guard (dry run by the FDE on the merge, not a repo test) | test: real-dry-run-0-refusals

## Scope in and out

In: make the public-copy guard (`dev/tools/publish_public.py`, `guard_kinds` at `:1191`, `_forms_of` at `:1160`) refuse a listed name hidden in each form the ticket lists, by file number and never printing the word: base64, hex, ROT13, written reversed, a Cyrillic look-alike letter, a combining accent, a longer word that contains it, and four-layer entities; the real tree still passes; a 5 MB file stays fast. The Product Manager's plain-words read of the earlier PR (comment 6492015192, 29-10) and the second reader's attack read (comment 6492624699, 29-10) are carried in as AP10 to AP12, because the NOT READY check says those findings are unresolved.
Out: stacked disguises (a form inside another form: ROT13 of reversed, base64 of base64 and so on), base32, base85, gzip, UTF-16 base64, leetspeak, split names, character codes. The second reader listed these as "Not caught (not claimed, listed so they are known)" and the ticket lists single forms only; they are not APs here. Not touched: the scrub, the secret scan, the zip reader.

What the 20-11 NOT READY check (Product Manager, STAMP 20-11-2026 23:15 Dubai, main 88a44534) said, and where each line stands now on main ece39f7b9 (read, not run):
- "_forms_of decodes UTF-8 and NULs and adds spellings only": still true. `_forms_of` (`publish_public.py:1160-1166`) decodes UTF-8, the UTF-16 forms from `text_forms` (`:454`) and the NUL-stripped form, then `_spellings` (`:1148`) adds entity, percent and escape decoding, NFKC, format-character removal and tag removal. No base64, hex, ROT13, reversed, look-alike or combining-mark reading exists (`grep` for `b64decode` finds only `base64_kinds` at `:475`, the secret scan; no confusable table is imported). So AP1 to AP6 are all still to build, except AP7 (below).
- "no entity-depth cap (no DEEP_KIND on main)": still true. `_decoded` (`:1135`) loops `for _ in range(3)` (`:1138`): three layers are read, a fourth stays encoded, and nothing refuses a deeper wrap. `grep -n DEEP` finds no such name.
- "no test pinning the disguised-name forms of this ticket": still true. In `tests/test_publish_public.py` the base64 tests (`:927-941`) pin a private key and a token only; a search for Cyrillic code points, `rot13` use on a candidate and `[::-1]` found none; the entity test is `test_entities_percent_encoding_and_escapes` (`:2209`, up to two layers: `"&amp;#%d;%s"` and `"%%25%02X%s"`).
- "PR 142's review findings are unresolved": the PR commit `92b89f2` is not an object in this repo copy (`git cat-file -e` fails) and main holds none of the PR's kinds or wording; whether PR 142 is open, closed or merged is not checked (no GitHub read).
- A longer word that contains the name is partly built since: `_LONG_NAME = 5` (`:659`) and `_PERSON_ANY` (`:662`) find a name of 5 letters or more inside a longer word; `tests/test_publish_public.py:2225` `test_the_long_names_are_found_inside_a_longer_word_and_the_short_ones_are_not` asserts that for the listed long names and asserts that a 4-letter name followed by `x` or `2` stays set(). See AP7 and question 2.
- The full lines of the check, `comms/pipeline/dc-151-20-11.md`, are not on this box: not read.

Facts: file size cap `MAX_BYTES = 5 * 1024 * 1024` (`:86`). The existing time test for this file is `tests/test_publish_public_slow.py:20` `grows_slowly`, which calls `assert_growth` (`tests/_growth.py`: step 4, `GROWTH_LIMIT = 6.5`, `ABSOLUTE_CAP = 400` CPU seconds), judged by growth and not by wall clock. The second reader's measures on the PR (comment 6492624699, not re-run): 5 MB random base64 in one run 3.5 s (1.2 s before), 76-character lines 3.7 s.
Size: 12 points; if the diff is over 5 test files or about 400 lines the Head splits it (question 5).
Mutation sweep: owed (see Guarded). Priority and kind: the row is LOW and says nothing about being parked.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A listed name written base64-encoded in a file is refused by file number, the word never printed (also base64url and a name starting at any of the 4 alignments of the run). | 1 finding of the form `file #N: ...` for a file holding the name in base64; 0 occurrences of the word or of the encoded text in the output | no layout | no layout | ticket "Fix idea"; `publish_public.py:1160-1166`; comment 6492624699 (caught list) | NEW (to write): tests/test_publish_public.py::test_a_name_in_base64_is_refused_by_file_number_only |
| AP2 | A listed name written in hex is refused the same way (hex with spaces or colons, `\x` escapes as the second reader tried them). | 1 finding for a file holding the name as 2-digit hex bytes; 0 occurrences of the word in the output | no layout | no layout | ticket; `publish_public.py:1132` (the `\x` escape already decoded); comment 6492624699 | NEW (to write): tests/test_publish_public.py::test_a_name_in_hex_is_refused_by_file_number_only |
| AP3 | A listed name written ROT13 is refused the same way. | 1 finding for a file holding the name ROT13-encoded; 0 occurrences of the word in the output | no layout | no layout | ticket; `publish_public.py:1160-1166`; the tool already keeps its own words ROT13 (`:555-559`), and `:71-72` list two hand-over file names in ROT13: the new read is not checked against them | NEW (to write): tests/test_publish_public.py::test_a_name_in_rot13_is_refused_by_file_number_only |
| AP4 | A listed name written reversed is refused the same way. | 1 finding for a file holding the name reversed; 0 occurrences of the word in the output | no layout | no layout | ticket; `publish_public.py:1160-1166` | NEW (to write): tests/test_publish_public.py::test_a_reversed_name_is_refused_by_file_number_only |
| AP5 | A listed name spelled with a Cyrillic look-alike letter is refused the same way. | 1 finding for a file holding the name with 1 Latin letter replaced by its Cyrillic look-alike (U+0430 for a); 0 occurrences of the word in the output | no layout | no layout | ticket "compare folded look-alikes (the tool already has a confusables skeleton elsewhere in the repo)"; `src/clark/confusables.py:62` `skeleton`; `publish_public.py:1148-1157` (NFKC only) | NEW (to write): tests/test_publish_public.py::test_a_name_with_a_look_alike_letter_is_refused_by_file_number_only |
| AP6 | A listed name with a combining accent on one letter is refused the same way. | 1 finding for a file holding the name with U+0301 after 1 letter; 0 occurrences of the word in the output | no layout | no layout | ticket; `publish_public.py:1155` (only category Cf is removed, not marks); `src/clark/confusables.py:5` (the skeleton removes combining marks) | NEW (to write): tests/test_publish_public.py::test_a_name_with_a_combining_accent_is_refused_by_file_number_only |
| AP7 | A listed name that is part of a longer word is refused (the name followed by a letter). Built for names of 5 letters or more; for a 4-letter name main pins the opposite (question 2). | for names of 5 letters or more: refused in `<Name>Bot`, `<Name>2`, `x<name>y`, `my_<name>_id` (already asserted); for a 4-letter name: ruling open (question 2) | no layout | no layout | `publish_public.py:658-662`; `tests/test_publish_public.py:2225-2232` | tests/test_publish_public.py::test_the_long_names_are_found_inside_a_longer_word_and_the_short_ones_are_not (exists, read at ece39f7b9: name and assertions; not run) |
| AP8 | A name wrapped in four layers of HTML entities is refused; a wrap deeper than 4 layers is refused as too deeply encoded, with its own kind and without printing the word. | a name in 4 layers is found (today 3 layers are read, `:1138`); a 5-layer wrap gives 1 finding of its own kind, never the word | no layout | no layout | ticket "cap the entity depth"; `publish_public.py:1135-1145`; comment 6492624699 ("more than four layers is refused with its own kind"; the PR's value, not read on main) | NEW (to write): tests/test_publish_public.py::test_a_name_in_four_layers_of_entities_is_found_and_a_fifth_is_refused |
| AP9 | The real tree still passes the guard, and a plain text, a font or an image is not refused for chance matches. | the real dry run reports 0 refusals for this check; the real dry run is run by the FDE on the merge, not on this box | no layout | no layout | ticket "Done when: the real tree still passes"; `tests/test_publish_public.py:672` `test_the_real_name_guard_is_the_one_used_by_default` (name read only) | NOT CHECKABLE HERE (a dry run on the real tree, which this box cannot run) |
| AP10 | Hidden copies get their own refusal kind with a next step, so a person who finds nothing by searching the name knows why (Product Manager's plain-words finding 1 and 2, the second and third lines of the kinds). | a hidden copy prints 1 line `file #N: <new kind>` with the next step; the deeper-than-4 kind (AP8) also names the next step; 0 occurrences of the word | no layout | no layout | comment 6492015192 items 1 and 2 (29-10); `publish_public.py:1203-1210` (every kind is "a person's name" today) | NEW (to write): tests/test_publish_public.py::test_a_hidden_copy_has_its_own_kind_with_a_next_step |
| AP11 | Base64 broken over lines (76-character lines, as `base64` and e-mail write it) is read as one run, so a name that falls across a line break is found (second reader finding 1, "worth fixing"). | a name in 76-character base64 lines is found whatever the position of the break (checked at 4 break positions); 0 occurrences of the word in the output | no layout | no layout | comment 6492624699 finding 1; `publish_public.py:475` shows the secret scan decodes per run | NEW (to write): tests/test_publish_public.py::test_a_name_in_wrapped_base64_is_found_at_any_line_break |
| AP12 | Big random data (an embedded font or image of 1 MB or more) is not refused by chance (second reader finding 2) and the guard stays fast on a 5 MB file. | 0 refusals in 25 random base64 files of 1 MB and 0 in the 5 MB file (the second reader saw 6 of 25 and the 5 MB file refused on the PR); the growth of the guard on 5 MB input stays under `GROWTH_LIMIT = 6.5` (`tests/_growth.py`) | no layout | no layout | comment 6492624699 findings 2 and 3; `tests/test_publish_public_slow.py:20`; `publish_public.py:86` | NEW (to write): tests/test_publish_public_slow.py::test_the_hidden_name_forms_are_quick_on_a_five_megabyte_file and tests/test_publish_public.py::test_random_data_is_not_refused_by_chance |

## Words

The refusal texts are printed by the tool to the person who publishes. The Product Manager's wording suggestions (comment 6492015192, 29-10) are the only candidates; none is in NEW-WORDS yet; the Head approved them 28-11 05:52 (below) and W1 and W2 must be registered in NEW-WORDS before the build:
- W1 APPROVED (Head 28-11 05:52), register in NEW-WORDS before the build: "a person's name written in disguise (encoded, reversed or with look-alike letters). Search the file for odd-looking text and replace it with neutral wording" [marker: NEEDS-HEAD-LINT-TOKEN]
- W2 APPROVED (Head 28-11 05:52), register in NEW-WORDS before the build: "text hidden under more than four layers of encoding, so it can't be checked. Replace it with plain text." [marker: NEEDS-HEAD-LINT-TOKEN]
- W3 (reworded by the Head 28-11 05:52): "If a search for the name finds nothing, the name may still be hidden: read the file around any odd-looking text." [marker: NEEDS-HEAD-LINT-TOKEN] APPROVED (a line for `docs/publishing-the-public-copy.md`, When a check refuses)

## Source of truth

- The row's live body (kept below) and the ledger comments 6492015192 and 6493127045 (Product Manager plain-words read, 29-10), 6492624699 (second reader attack read, 29-10), 7048416086 (NOT READY check, 20-11, 23:15 Dubai).
- Code on origin/main ece39f7b9: `dev/tools/publish_public.py:86`, `:454`, `:475`, `:555-559`, `:658-662`, `:1132-1166`, `:1191-1230`; `tests/test_publish_public.py:672`, `:927-941`, `:1829-1842`, `:2209`, `:2225`; `tests/test_publish_public_slow.py:20-35`; `tests/_growth.py`; `src/clark/confusables.py:62`; `docs/publishing-the-public-copy.md` ("The guard" paragraph, line 48).
- Not checked: any run; the real dry run; the PR 142 state and head; `comms/pipeline/dc-151-20-11.md`; the measured times (they are the second reader's, not re-run); every test above except those marked exists is a proposal.

## Guarded / ask

Guarded: yes. `.github/CODEOWNERS` on origin/main ece39f7b9 lists `/dev/tools/publish_public.py`, `/tests/test_publish_public.py` and `/tests/test_publish_public_slow.py` (all three owned by the Human's account). Owed: two named reads (two non-author readers of the diff, an FDE and a second reader) and a mutation sweep: one hostile test per AP at most and one killer round (the Human 23-11 21:15: mutation on guarded files and non-UI new logic). No UI: Classic and Cards do not apply.

## Open questions

1. Are stacked disguises out of scope? owner: Product Manager; ruling: answered by the row: the ticket lists single forms only, and the second reader names stacked forms as not claimed (comment 6492624699); stacked forms stay out (Scope). Recommended: keep stacked disguises out of scope (single forms only); the second reader named them as not claimed.
2. Short names inside a longer word: main pins a 4-letter name as a whole word only (`publish_public.py:658` comment; `tests/test_publish_public.py:2232` asserts set() for `%sx` and `%s2`), the ticket says "a longer word that contains it". owner: Product Manager; ruling: ANSWERED by the Product Manager 24-11 (comment 7128582470): keep 4-letter names whole-word only; AP7 stays "5 letters or more" and is built. Recommended: keep 4-letter names whole-word only because everyday words contain them, and mark AP7 as built.
3. Where does the look-alike table live: import `src/clark/confusables.py` (it needs `clark.edit_ai`) or a small table inside the tool, which says "Standard library only" (`publish_public.py:30`)? owner: Product Manager; ruling: ANSWERED 24-11: a small table inside the tool. Recommended: a small table inside the tool, so the tool stays standalone.
4. How are chance refusals on big random data stopped (AP12): names of 5 letters or more only in the reversed and ROT13 forms, or skip a line that is one long run without spaces? owner: Product Manager; ruling: ANSWERED 24-11: names of 5 letters or more only in the reversed and ROT13 forms; a 4-letter name in ROT13 is not found, accepted. Recommended: the first (the second reader's own first suggestion; `_LONG_NAME` at `:659` exists), at the cost that a 4-letter name ROT13-encoded is not found.
5. Does this need a split (12 points, one guarded file and two guarded test files)? owner: Head; ruling: Head 28-11 05:51: split, PR A = AP1 to AP6 and AP11; PR B = AP8, AP10 and AP12.
6. Do the words under Words need approval before the build? owner: Head; ruling: Head 28-11 05:52: W1 APPROVED as written. W2 APPROVED as written. W3 REWORDED. W1 and W2 are tool texts and must be registered in NEW-WORDS before the build. Recommended: approve the three lines before the build (the Head did, 28-11 05:52; W1 and W2 go into NEW-WORDS first).
7. Does this row continue PR 142 or restart from main? owner: Head; ruling: Head 28-11 05:51: restart from main, not PR 142.

## Definition of done

DoD-1 | AP1: a name in base64 is refused by file number | tests/test_publish_public.py::test_a_name_in_base64_is_refused_by_file_number_only
DoD-2 | AP2: a name in hex is refused | tests/test_publish_public.py::test_a_name_in_hex_is_refused_by_file_number_only
DoD-3 | AP3: a name in ROT13 is refused | tests/test_publish_public.py::test_a_name_in_rot13_is_refused_by_file_number_only
DoD-4 | AP4: a reversed name is refused | tests/test_publish_public.py::test_a_reversed_name_is_refused_by_file_number_only
DoD-5 | AP5: a name with a look-alike letter is refused | tests/test_publish_public.py::test_a_name_with_a_look_alike_letter_is_refused_by_file_number_only
DoD-6 | AP6: a name with a combining accent is refused | tests/test_publish_public.py::test_a_name_with_a_combining_accent_is_refused_by_file_number_only
DoD-7 | AP7: a name inside a longer word is refused (5 letters or more) | tests/test_publish_public.py::test_the_long_names_are_found_inside_a_longer_word_and_the_short_ones_are_not
DoD-8 | AP8: four layers are found and a fifth is refused | tests/test_publish_public.py::test_a_name_in_four_layers_of_entities_is_found_and_a_fifth_is_refused
DoD-9 | AP9: the real tree still passes | NOT CHECKABLE HERE (a dry run on the real tree, which this box cannot run)
DoD-10 | AP10: a hidden copy has its own kind and a next step | tests/test_publish_public.py::test_a_hidden_copy_has_its_own_kind_with_a_next_step
DoD-11 | AP11: wrapped base64 is read as one run | tests/test_publish_public.py::test_a_name_in_wrapped_base64_is_found_at_any_line_break
DoD-12 | AP12: no chance refusals on big random data; a 5 MB file stays fast | tests/test_publish_public_slow.py::test_the_hidden_name_forms_are_quick_on_a_five_megabyte_file

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head; two non-author reads and the mutation sweep are done before the merge; the Product Manager writes APPROVE-DONECHECK naming the merged head.

Signed: AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Found by the black-box planter on PR #126 (Head 10:21 on #8). Pre-existing, not caused by the lead allow-list change. A listed name passes the guard anywhere in a file when it is: base64, hex or ROT13 encoded, written reversed, spelled with a Cyrillic look-alike or a combining accent, part of a longer word (for example the name followed by a letter), or wrapped in four layers of HTML entities. Everything else held (new paths, case, symlinks, ./ and //, zip, zero-width characters, a 4.9 MB stall: all refused or fast).
>
> **Why it is LOW:** these need someone to hide a name on purpose; the real tree has none (the real dry run passes). **Fix idea:** decode the common encodings in the guard's forms (_forms_of), compare folded look-alikes (the tool already has a confusables skeleton elsewhere in the repo), count a name inside a longer word, and cap the entity depth; each with a planted test and a time bound.
> **Done when:** each case above is refused by file number (never printing the word); the real tree still passes; the whole guard stays fast on a 5 MB file.
> **Review:** Full (guarded tool): fresh code reader + AI lead. **Raised by:** a team, from the planter's report.
