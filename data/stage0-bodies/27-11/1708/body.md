# Mac shard 8 fails the note-size test in test_ask_index_page_1366

**Why:** macOS shard failure in a release run (filed under the macOS rule: a Mac failure never blocks a release; board Release "Tech Debt - Priority", ledger release none).
**Source of truth:** the failing run https://github.com/insyncalan/clark/actions/runs/45826551655 (Tests, macOS full shards, head 2e706487; the branch name carries a release tag and is left out here), job "macos-latest · Python 3.x · shard 8/9" (job 139932158296); the macOS ruling (Alan 26-11 ~12:10, in the workspace CLAUDE.md).
**Scope IN:** the one test below on macOS shards; either make it pass on a macOS shard on main, or, if the row owner rules it a test fault, fix the test under R4.
**Scope OUT:** every other test; Ubuntu shards (the same file passed there in release gate run 45822339172, all shards green); any product change not needed to make this test pass; Cards frozen.
**Widths:** NOT KNOWN: which widths the test covers (test body not read). No phone widths.
**Owner / builder lead / reviewer (not the builder):** NOT KNOWN: needs the owner.
**Review tier:** NOT KNOWN: needs the owner.

## Facts
- Test: `tests/test_ask_index_page_1366.py`, `Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` (row 1371 AP6).
- Error: `AssertionError: {'shared': 2, 'own': 1} != {'shared': 1, 'own': 1}`, raised through tests/test_server.py:1538 (`_call_with_900_pause`).
- It failed twice: in the shard (84.7 s) and again alone on the re-run (41.5 s). The other 17 tests in the file passed.
- LIMIT: the cause is not read. Not checked: whether it fails on main's Mac shards or only on this head.

## Acceptance points
| AP | Point (one observable result) | Width | Mock-up value + source mock-up folder | Code reference | Test name or BY EYE |
|----|-------------------------------|-------|------|------|------|
| AP1 | The note-size test passes on a macOS shard on main (or the owner rules it a test fault and the test is fixed under R4) | NOT KNOWN | None: test failure, no visual change, no mock-up | `tests/test_ask_index_page_1366.py` | `Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` |

## Definition of done
- [ ] 1. `tests/test_ask_index_page_1366.py` `Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits` passes on a macOS shard run on main (check: the shard job log shows the test OK), or the row owner has ruled it a test fault in a comment on this ticket and the test is fixed under R4.
- [ ] 2. The other 17 tests in the same file still pass on the same macOS shard run.

## Open questions (must be empty before Ready)
- NOT KNOWN: owner, review tier and widths (see above).

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.
