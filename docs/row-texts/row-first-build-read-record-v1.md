**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N15b): 13 merged first-build PRs have no READ comment at all; one file in the repo lists them with the merged head and, per PR, the READ comment or the owner's waiver, and a test keeps that list honest (it never lets a PR count as read without a comment link or a waiver id).**

## Scope in and out

In: docs/first-build-read-record.md (new), engine/tests/test_g11_v1_first_build_read_record.py (new).
Facts (read on main c92ea03f, 03-12-2026, with `gh pr view N -R insyncalan/bifrost-2.0 --json state,headRefOid,mergedAt,comments,reviews`): the PRs #526, #531, #533, #534, #535, #541, #542, #544, #545, #546, #547, #549 and #587 are all MERGED (29-11 and 30-11) and each has 0 comments and 0 reviews, so none has a READ line. Author login of every one is `insyncalan` (a relay login, so the real author is NOT CHECKED here; the "Built by" source is row 1881). The last pushed heads: #526 7f99b145ee8b64e760bff3270650a6944cca2c32, #531 d6375a5b6344d8154a6c8c225c82140fc0c813c0, #533 d03f1dcf52340cbcfd83113970d2c889a71bcee4, #534 f58d9f32827911afd4c3feb569319b39c6bff8ab, #535 1fcbc54677763e91c85e935f9bac1260a482df18, #541 54ecb4070eec1bbab56a3e9a9e3b49e7f842f5e1, #542 24f88bfc2f34a4ae90db0281a91aec36554115b0, #544 03195ba5dfdaa7ed1ccc00311219d127b08e1e3b, #545 ce24010bcb094247d83fb44f4bbe239e3bf1fee9, #546 63cff0b8b681a6def3dfc4df7247ac4a7f05d0d0, #547 2ccbd48552ea4dc0de0deaab543f8c0f38ed1717, #549 c5bfd3b5a325aa5b500ae8bee7a088e3cb4f1a27, #587 2ff1b3c6718f2bfd8d0c5285d6ca269bad70c73b. The relay logins that never count as a reader are `dume` and `insyncalan` (engine/bifrost/gh_facts.py:200 BOT_LOGINS; engine/bifrost/live_gates.py:19 RELAY_LOGINS). The rule for a READ line: a reader named in the line, not the owner, not the PR author, the exact head (engine/bifrost/live_gates.py:104).
The exact PR list that STILL has no READ comment on 03-12-2026: #526 #531 #533 #534 #535 #541 #542 #544 #545 #546 #547 #549 #587 (13 of 13).
Out: posting any READ comment or waiver (a reader or the owner does that, not this row), any code change, any GitHub write by the builder, the live KV, reading the code of the 13 PRs.
Rule used: a merged PR with no READ comment is listed as NO READ until a comment link or an owner waiver with a WO id is written next to it; the row is done when the file and its test are on main, the 13 reads or waivers are the owner's separate work.

## Numbered points

| AP1 | docs/first-build-read-record.md has one table row per PR of the exact set #526 #531 #533 #534 #535 #541 #542 #544 #545 #546 #547 #549 #587, each with the full 40-hex head from the Facts, the merge date and a status cell | 13 rows, 13 distinct PR numbers, 13 heads of 40 hex | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_table_has_the_13_prs_with_full_heads |
| AP2 | a status cell is one of three forms: `NO READ`, `READ <reader> <url>`, `WAIVED <WO id> <reason>`; any other text fails the test | "other text refused" | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_status_cell_has_one_of_three_forms |
| AP3 | a `READ` cell needs a reader name that is not `dume` or `insyncalan` (any case, fullwidth or zero-width spelling) and a url of the form `https://github.com/insyncalan/bifrost-2.0/pull/<the row's PR number>#issuecomment-<digits>`; a url of another PR fails | 0 wrong urls pass | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_read_cell_needs_a_person_and_the_prs_own_comment_url |
| AP4 | a `WAIVED` cell needs a WO id of the form `WO-M<digits>` and a non-blank reason; a person name in place of the id fails | 0 waivers without an id pass | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_waiver_needs_a_wo_id |
| AP5 | the line `Still without a READ: ...` in the doc lists exactly the PRs whose cell says `NO READ`, in number order, and `none` when there are none; a hand-edited line that differs fails | "line equals the computed list" | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_still_without_a_read_line_equals_the_table |
| AP6 | on the first merge the file says `NO READ` for all 13 and the line lists all 13 (the state read on 03-12) | 13 NO READ | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_first_state_is_13_no_read |
| AP7 | hostile input: a missing, symlinked, folder, FIFO, 70 MB or non-UTF-8 file, or a table with a duplicated PR, a short head or a nested json cell, gives ONE NOT CHECKED reason from the parser helper (a ValueError with the reason), never a traceback; the test helper reads with lstat and O_NOFOLLOW| "O_NONBLOCK" | 1 reason per bad file | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Parser::test_bad_files_are_not_checked_not_a_traceback |
| AP8 | the test makes no network call and no `gh` call (the table is checked against the Facts text inside the test, not against GitHub) | 0 network calls | no layout | no layout | tests | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_no_network_is_used |

## Words

Printed words: none new in code. The doc has the table header `PR | merged head | merged | status`, the three status forms of AP2 and the line `Still without a READ: <list>`.

## Source of truth

`gh pr view` of the 13 PRs (Facts above), engine/bifrost/live_gates.py (the READ rule, RELAY_LOGINS), engine/bifrost/gh_facts.py (BOT_LOGINS), docs/row-texts of the READ record rows (the shape of a READ line).
First cited fact: engine/bifrost/gh_facts.py:200 (read on main).

## Guarded

GUARDED: not checked (a doc and a test file only; no .github/ file, no CODEOWNERS entry read).

## Open questions

1. Who reads the 13 (the owner decides: a non-author READ of each merged head, or a waiver with a WO id): NOT CHECKED, the owner's call. Owner: the coordinator. Ruling: pending.
2. The real author of each PR is NOT CHECKED (author login is the relay `insyncalan`; the Built by source is row 1881), so a reader who is also the builder cannot be excluded by this file. Owner: the coordinator. Ruling: pending.
3. Whether the merged head on main equals the last pushed head (a squash merge makes a new sha): NOT CHECKED; the table uses the last pushed head. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: 13 rows with full heads | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_table_has_the_13_prs_with_full_heads
DoD-2 | AP2: three status forms | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_status_cell_has_one_of_three_forms
DoD-3 | AP3: a READ cell needs a person and the PR's own comment url | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_read_cell_needs_a_person_and_the_prs_own_comment_url
DoD-4 | AP4: a waiver needs a WO id | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_waiver_needs_a_wo_id
DoD-5 | AP5: the still-without line equals the table | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_still_without_a_read_line_equals_the_table
DoD-6 | AP6: the first state is 13 NO READ | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_first_state_is_13_no_read
DoD-7 | AP7: bad files are NOT CHECKED | engine/tests/test_g11_v1_first_build_read_record.py::Parser::test_bad_files_are_not_checked_not_a_traceback
DoD-8 | AP8: no network | engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_no_network_is_used

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (one doc and one test file; no code changed)
Risk: none
Test cases:
1. the table has the 13 PRs with full heads | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_table_has_the_13_prs_with_full_heads
2. a status cell has one of three forms | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_status_cell_has_one_of_three_forms
3. a READ cell needs a person and the PR's own comment url | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_read_cell_needs_a_person_and_the_prs_own_comment_url
4. a waiver needs a WO id | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_waiver_needs_a_wo_id
5. the still-without line equals the table | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_still_without_a_read_line_equals_the_table
6. the first state is 13 NO READ | test: engine/tests/test_g11_v1_first_build_read_record.py::Doc::test_first_state_is_13_no_read
7. bad files are NOT CHECKED, not a traceback | test: engine/tests/test_g11_v1_first_build_read_record.py::Parser::test_bad_files_are_not_checked_not_a_traceback
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
