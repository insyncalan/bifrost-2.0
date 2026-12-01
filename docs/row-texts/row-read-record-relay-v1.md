**Bug (Bifrost 2.0, Pipeline, release none, Row 1892): a stored read_record signed by a relay login counts as a read, and an owner or author written with `&`, `/`, `、`, an unclosed `(` or `,and` is not split into names (follow-up of row 1885 AP4 and the nits of PR #645).**

## Scope in and out

In: engine/bifrost/read_record.py (`read_record_patch`, `write_read_record`), tools/read_record_write.py (`one`), engine/bifrost/live_gates.py (the read_record path of the read gate, `_pieces`, `_SPLIT`, `_names`), tower-patch/stage7_read_record.patch (`rr_name`, `rr_counts` as a patch text in this repo), new tests.
Facts (read on main 38dadb05 + #645, 01-12-2026): `read_record_patch` checks that `by` is a plain login (`clean_name`), is not in NOT_READERS (repost markers), is not the row owner and not the PR author; it does NOT refuse a `by` that is a relay login (dume, insyncalan). A record `{by: dume, commenter: dume}` has `by == commenter`, the test the gate uses (`rr_counts`: "`by` and `commenter` valid names and EQUAL, not the owner"), so a relay login can be stored as the reader and counts. Row 1885 (#645) made a READ comment signed by a relay login not count on the comment path (live_gates `_read`), but the record path and the writer were out of that row (AP4 of row 1885 not met).
In: also the split of an owner or pr_author written as one text: `_SPLIT` (live_gates.py:91) splits only at `,` `;` and the word `and`; `&`, `/` and U+3001 keep two names as one; an unclosed `(` keeps the rest of the text in one piece (`Cap (x, Stark` gives one piece, Stark is not excluded); `Cap,and Stark` does not split (`and` needs a non-space before it).
Out: GitHub, NATS, the tower copies of the files (the patch text in tower-patch/ is in scope, the tower files themselves are Jarvis's: NOT CHECKED), the Built by source (row 1881), the stage numbers (row 1878).
Rule used: a name that is not a person is never a reader, owner or author; a text that cannot be read as names fails closed (NOT CHECKED), never as a pass.

## Numbered points

| AP1 | `read_record_patch` refuses a read whose `by` is a relay login (dume, insyncalan), in any case, fullwidth, zero-width or soft-hyphen spelling, with a REFUSED note naming the login | 0 records stored for a relay `by` | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Writer::test_relay_login_as_reader_is_refused |
| AP2 | a `by` that is a person name still stores (a relay ACCOUNT as the commenter with a person as `by` is the relay path and stays allowed) | stored | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Writer::test_person_by_relayed_by_the_relay_account_still_stores |
| AP3 | `tools/read_record_write.py` prints the REFUSED line and returns exit 1 for a relay-signed entry and writes nothing even with --apply | exit 1, 0 writes | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Tool::test_apply_writes_nothing_for_a_relay_signed_entry |
| AP4 | the read gate (live_gates) does not count a stored read_record whose `by` is a relay login, even when `by` equals `commenter` (a record written before this row) | read not counted, basis says why | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Gate::test_stored_record_by_a_relay_login_does_not_count |
| AP5 | the tower patch text (`rr_counts` in tower-patch/stage7_read_record.patch) has the same refusal and its own test file in tower-patch/ | patch test passes | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Patch::test_rr_counts_refuses_a_relay_by |
| AP6 | an owner or pr_author written as one text splits at `&`, `/`, U+3001 and `,and` into names, so a reader who is any listed name is excluded | 0 passes for a listed name | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Split::test_ampersand_slash_ideographic_comma_and_comma_and_split |
| AP7 | an unclosed `(` ends at the next separator instead of swallowing the rest, so `Cap (x, Stark` gives cap and stark | both excluded | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Split::test_unclosed_paren_does_not_swallow_the_next_name |
| AP8 | no regression: names that are plain, `Name (role)`, `A, B`, `A and B`, `A; B`, `Sandra`, `Andy`, `Anderson` give the same names as on main, and the main-vs-head table of the read gate has 0 differences outside the relay-signed and the new-separator inputs | 0 other differences | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Split::test_plain_names_unchanged |
| AP9 | cost stays linear: a 1 MB list of separators and 100k pieces take under 3 s | < 3 s | no layout | no layout | tests | engine/tests/test_read_record_relay_1892.py::Split::test_cost_is_linear |

## Words

None new. The refusal note reuses the existing REFUSED form: "REFUSED: 'dume' is a relay login, not a reader: a record signed by it is not stored".

## Source of truth

engine/bifrost/read_record.py (read_record_patch, clean_name, NOT_READERS), engine/bifrost/live_gates.py (RELAY_LOGINS, _SPLIT, _pieces, _names, the record path), tools/read_record_write.py, tower-patch/stage7_read_record.patch (rr_name, rr_counts), PR #645 (row 1885) and its READ comment (the gaps), PR #644 (the shared fold_text).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; engine, tools and tower-patch text files only).

## Open questions

1. Which separators are real: the PR bodies use `Built by: A, B` and `A and B`; `&`, `/` and U+3001 are guesses at what an owner may write. NOT CHECKED against real rows (the tower is unreachable).
2. Records already stored with a relay `by` in the live KV: none known; NOT CHECKED (no KV access from the QA box); the gate refusal (AP4) covers them.

## Definition of done

DoD-1 | AP1: a relay-login reader is refused | engine/tests/test_read_record_relay_1892.py::Writer::test_relay_login_as_reader_is_refused
DoD-2 | AP2: a person reader still stores | engine/tests/test_read_record_relay_1892.py::Writer::test_person_by_relayed_by_the_relay_account_still_stores
DoD-3 | AP3: the tool writes nothing for a relay-signed entry | engine/tests/test_read_record_relay_1892.py::Tool::test_apply_writes_nothing_for_a_relay_signed_entry
DoD-4 | AP4: the gate does not count a stored relay-signed record | engine/tests/test_read_record_relay_1892.py::Gate::test_stored_record_by_a_relay_login_does_not_count
DoD-5 | AP5: the patch text has the refusal | engine/tests/test_read_record_relay_1892.py::Patch::test_rr_counts_refuses_a_relay_by
DoD-6 | AP6: the new separators split | engine/tests/test_read_record_relay_1892.py::Split::test_ampersand_slash_ideographic_comma_and_comma_and_split
DoD-7 | AP7: an unclosed paren does not swallow the next name | engine/tests/test_read_record_relay_1892.py::Split::test_unclosed_paren_does_not_swallow_the_next_name
DoD-8 | AP8: plain names unchanged | engine/tests/test_read_record_relay_1892.py::Split::test_plain_names_unchanged
DoD-9 | AP9: linear cost | engine/tests/test_read_record_relay_1892.py::Split::test_cost_is_linear

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (writer, gate and patch text together; the separator part is small and shares the file)
Risk: data
Test cases:
1. a relay-login reader is refused by the writer | test: engine/tests/test_read_record_relay_1892.py::Writer::test_relay_login_as_reader_is_refused
2. a person reader relayed by the relay account still stores | test: engine/tests/test_read_record_relay_1892.py::Writer::test_person_by_relayed_by_the_relay_account_still_stores
3. the tool writes nothing for a relay-signed entry | test: engine/tests/test_read_record_relay_1892.py::Tool::test_apply_writes_nothing_for_a_relay_signed_entry
4. the gate does not count a stored relay-signed record | test: engine/tests/test_read_record_relay_1892.py::Gate::test_stored_record_by_a_relay_login_does_not_count
5. the patch text has the same refusal | test: engine/tests/test_read_record_relay_1892.py::Patch::test_rr_counts_refuses_a_relay_by
6. the new separators split owner and author texts | test: engine/tests/test_read_record_relay_1892.py::Split::test_ampersand_slash_ideographic_comma_and_comma_and_split
7. an unclosed paren does not swallow the next name | test: engine/tests/test_read_record_relay_1892.py::Split::test_unclosed_paren_does_not_swallow_the_next_name
8. plain names give the same names as before | test: engine/tests/test_read_record_relay_1892.py::Split::test_plain_names_unchanged
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
