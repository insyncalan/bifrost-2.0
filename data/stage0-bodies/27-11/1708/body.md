# Mac shard 8 fails the note-size test in test_ask_index_page_1366

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

**Why:** macOS shard failure in a release run (filed under the macOS rule: a Mac failure never blocks a release; board Release "Tech Debt - Priority", ledger release none).
**Source of truth:** the failing run https://github.com/insyncalan/clark/actions/runs/45826551655 (Tests, macOS full shards, head 2e706487; the branch name carries a release tag and is left out here), job "macos-latest · Python 3.x · shard 8/9" (job 139932158296); the failing assert is `tests/test_ask_index_page_1366.py:154` (read on origin/main), raised through `tests/test_server.py:1538` (`_call_with_900_pause`, defined at `tests/test_server.py:1535`); the macOS ruling (Alan 26-11 ~12:10, in the workspace CLAUDE.md).
**Scope IN:** the one test below on macOS shards; either make it pass on a macOS shard on main, or, if the row owner rules it a test fault, fix the test under R4.
**Scope OUT:** every other test; Ubuntu shards (the same file passed there in release gate run 45822339172, all shards green); any product change not needed to make this test pass; Cards frozen.
**Widths:** 1400 and 900 only (the test's own `WIDTHS = (1400, 900)` at `tests/test_ask_index_page_1366.py:22`); themes light and dark (`tests/test_ask_index_page_1366.py:138`). No phone widths.
**Owner / builder lead / reviewer (not the builder):** NOT KNOWN: needs the owner.
**Review tier:** NOT KNOWN: needs the owner.
**Guarded:** no. The test file `tests/test_ask_index_page_1366.py` and `tests/test_server.py` are not listed in `.github/CODEOWNERS` on origin/main. NOT KNOWN: whether the fix needs a src file (the cause is not read); re-check CODEOWNERS for that file.

## Facts
- Test: `tests/test_ask_index_page_1366.py`, `Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` (row 1371 AP6; defined at line 124).
- Error: `AssertionError: {'shared': 2, 'own': 1} != {'shared': 1, 'own': 1}`, from the last assert of the test (`tests/test_ask_index_page_1366.py:154`: the row height must not change with the width or the theme), raised through `tests/test_server.py:1538` (`_call_with_900_pause`).
- It failed twice: in the shard (84.7 s) and again alone on the re-run (41.5 s). The other 17 tests in the file passed.
- LIMIT: the cause is not read. Not checked: whether it fails on main's Mac shards or only on this head.

## Words
none: no visible text is added or changed by this ticket (a test failure, no wording change).

## Acceptance points
| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|-------------------|-------------|--------|--------|--------|------|
| AP1 | The note-size test passes on a macOS shard on main (or the owner rules it a test fault and the test is fixed under R4) | 1 distinct row height per folder list across the 4 cases (light and dark, 1400 and 900): `{"shared": 1, "own": 1}` (today on the Mac shard: `{"shared": 2, "own": 1}`); note 13px under a 14px folder name. No mock-up: test failure, no visual change | 1400 and 900 | light and dark | `tests/test_ask_index_page_1366.py:154` | `tests/test_ask_index_page_1366.py::Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` |

## Definition of done
DoD-1 | `tests/test_ask_index_page_1366.py` `Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` passes on a macOS shard run on main (the shard job log shows the test OK), or the row owner has ruled it a test fault in a comment on this ticket and the test is fixed under R4 | tests/test_ask_index_page_1366.py::Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits
- [ ] The other 17 tests in the same file still pass on the same macOS shard run (not a point of its own: a check on the same run).

## Open questions (must be empty before Ready)
- owner: NOT KNOWN: needs the owner. Who is the row owner, the builder lead and the reviewer, and which review tier applies?
- owner: NOT KNOWN: needs the owner. Does the test also fail on main's Mac shards, or only on the release head?
