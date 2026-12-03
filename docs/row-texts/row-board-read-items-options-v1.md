**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N4): a new tool tools/board_read.py makes the STATE/items.json (from the one Dum-E READ op project.items.list) and the STATE/board-options.json (from a --fields FILE a person gives) that the Ready move (tools/ready_fix_tick.py), the board tick and the merge tick read; dry by default, with its install doc, cron line and heartbeat key.**

## Scope in and out

In: tools/board_read.py (new), docs/board-read-install.md (new), engine/bifrost/heartbeat.py (one JOBS key), the two doc lines that say "made by whoever reads the board" (docs/board-tick-install.md:20, docs/merge-tick-install.md:20), the pins named in AP10, new tests.
Facts (read on main c92ea03f, 03-12-2026):
- tools/ready_fix_tick.py:49-66 (`make_move`): the move to Ready needs `--board-json` (default STATE/items.json, :315), `--status-field` and `--options` (default STATE/board-options.json, :316) and reads `{"status": {"1 Ready for Build": "<option id>"}}`; a missing or unreadable file is `NotWired` = NOT CHECKED, nothing sent (:56-61). Nothing in the repo writes either file: docs/board-tick-install.md:20 and docs/merge-tick-install.md:20 say "made by whoever reads the board".
- tools/shadow_daily.py:62-75 (`read_board_live`) is the only live board read: Dum-E READ `project.items.list {project: 3}` through `engine/tower/dume_client.send` (requester "shadow", a key per run, ok only on done or noop, :68-70), then `python ~/wo/dume_store.py get project.items.3` (:71), the document's `body` is the JSON list of items (:73); it returns only the folded map, not the list. `board_from_items` (:41-59) accepts only Issues of insyncalan/clark-plan and returns None for an item with no int number or no text Status.
- tools/board_apply.py:item_ids (:34-43) maps a ticket to its card id; tools/board_tick.py:55-60 and :115-118 read items.json and board-options.json (`--send` only) and refuse a file older than `--max-board-age-min` (default 90, mtime).
- Per the coordinator's ruling (WO-M42360, 03-12 04:35), not read here: the Dum-E op `project.fields.list` does not exist (the tower dume_queue.py has only project.items.list, project.field.set, project.item.add, project.item.unarchive; it is a tower file, not in this repo). So the Status field and its option ids are read only from a file given by `--fields FILE`, and the tool's only Dum-E READ is `project.items.list`.
- Layout read in the repo: the options file the readers take is `{"status": {"<option name>": "<option id>"}}` (tools/ready_fix_tick.py:56-61, :299; tools/board_tick.py:40, :116-121; tools/merge_tick_run.py:164, :185), with an optional `{"team": {builder: option id}}` map (tools/board_tick.py:44, :106); the Status field id is NOT in that file, it is `--status-field` typed by a person. The Dum-E `project.field.set` payload is `{project: 3, item_id: str, field_id: int, value: option id}` (engine/bifrost/board_writer.py:30-31, value is the option id never the text, :3). The layout of the `--fields FILE` (`{"field_id": <int>, "options": {"<name>": "<option id>"}}`) is the coordinator's shape; no producer or sample of it exists in this repo: NOT CHECKED against a real saved file.
- tools/shadow_daily.py:91-96 `load_json` is a plain open and json.load (no size cap, no FIFO guard); the safe reader pieces on main are tools/exit_tick.py:208 `open_regular` (lstat, O_NOFOLLOW, O_NONBLOCK, fstat) and tools/exit_tick_run.py:41 (None unless regular).
- engine/bifrost/board_writer.py:payload (:30) is the write the Ready move sends; this row never calls it.
- engine/bifrost/heartbeat.py:17-43 JOBS has 23 keys (24 after NEW-N3a, 25 after NEW-N3b: the builder sets the count to the merged main's count plus 1).
Out: any Dum-E write op, the board write itself, any Dum-E read of the project fields (the op does not exist, per the ruling), the Status field id as a flag (it stays `--status-field` typed by a person; this tool only prints the id it read from the fields file), the Release and Team option maps, the live KV, the tower crontab, turning the Ready tick live (NOT CHECKED).
Rule used: a read that is not shown complete and fresh, or a fields file that is missing, malformed or oversize, is NOT CHECKED (never a guessed option id) and the old file is kept; a file this tool wrote is read back by the same readers the tick uses before it counts as made.

## Numbered points

| AP1 | the only Dum-E op this tool sends is the READ op `project.items.list {"project": 3}` (fresh key `board-read:<kind>:<epoch seconds>` per run, requester `board-read`, ok only on "done"; "noop", queued, error or a raise is NOT CHECKED); the store copy is read with `dume_store.py get project.items.3` (an argv list, no shell, timeout 120); a fake client that records ops sees nothing else | "ops = the one read" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Reads::test_only_read_ops_are_sent |
| AP2 | the items list is the store document's `body` parsed as a JSON list and is accepted only when `shadow_daily.board_from_items` is not None, `board_apply.item_ids` is not empty and no ticket has two cards (listed NOT CHECKED, the duplicate cards are named); the list is written as it came (every field kept) | "file = the list" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Items::test_items_are_validated_by_the_readers_and_kept_whole |
| AP3 | freshness: the store document must carry a number `fetched_at` not before the second this run sent the read (minus 1 s); a document with no `fetched_at`, an older one or a future one is `NOT CHECKED: the store copy of project.items.3 is not shown fresh`, nothing written | "stale copy refused" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Items::test_a_store_copy_not_shown_fresh_is_not_checked |
| AP4 | hostile store output: stdout over 64 MB, bad UTF-8, NaN or Infinity, a `body` that is not a string, a list nested over 100 deep or a list of over 200000 items, a subprocess that times out or exits non-zero is NOT CHECKED, exit 2, never a traceback; KeyboardInterrupt and SystemExit propagate | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Items::test_hostile_store_output_is_not_checked |
| AP5 | `--fields FILE` is read with the safe reader (`open_regular`, size cap 1 MB, no nesting bomb, NaN, bad UTF-8: one `NOT CHECKED` line, exit 2); the file holds `{"field_id": <int>, "options": {"<name>": "<option id>"}}` (the layout is the coordinator's; the options map must hold "1 Ready for Build", every id a non-empty text of at most 64 characters, field_id a positive int); a missing, malformed or oversize file, or no `--fields` given, is `NOT CHECKED: board options: <why>`, never a guessed option id; board-options.json is written only from that file, as `{"status": {name: id}}`, atomically; the field id is printed as `board-read status-field <id>` (never written to a file, never passed on); items.json is still made when options are NOT CHECKED | "options file from the fields file only" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Options::test_options_from_the_fields_file_and_refusals |
| AP6 | dry is the default: nothing is written; with `--write` both files go out by temp file in the same folder then os.replace, mode 0600, the items file first; a target that exists and is not a regular file (link, folder, FIFO) is `REFUSED` (exit 2) dry or not; a run that is NOT CHECKED never replaces a good file and never touches its mtime | "files as stated" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_keeps_a_good_file |
| AP7 | the made files work for their readers: `ready_fix_tick.make_move` finds the card of a ticket and sends ONE `project.field.set` with the option id of "1 Ready for Build" (fake dume); `board_tick` reads the same items file (no "missing or not readable" line); `merge_tick_run` reads the same `board-options.json` | "all three read the files" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Readers::test_ready_move_board_tick_and_merge_tick_read_the_made_files |
| AP8 | one line `board-read items=<n> cards=<n> options=<n> written=<path,path or -> not_checked=<n>` after one `NOT CHECKED: <why>` line per refusal; every line escaped (`exit_tick.safe_line`); exit 0 = both files made (or dry and both good), 2 = anything NOT CHECKED, REFUSED or a bad argument; any other crash is `NOT CHECKED: board_read crashed (<Class>), nothing more done` exit 2 | "lines and codes as stated" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback |
| AP9 | `--print-cron --state-dir STATE [--fields FILE] [--python P] [--checkout D] [--logs-dir D]` prints a `mkdir -p` comment and ONE line `2-57/5 * * * * flock -n STATE/board-read.cron.lock timeout -k 10 300 PYTHON CHECKOUT/tools/board_read.py --state-dir STATE [--fields FILE] >> LOGS/board-read.out 2>&1` (offset 2 minutes: the items file is fresh when the :00/:05 Ready tick runs); the line never carries `--write` (a person types it after reading dry output); nothing is installed | one line, no --write | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Cron::test_print_cron_one_line_without_write |
| AP10 | JOBS gets `"board_read": dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes")`; the tool ends with `sys.exit(heartbeat.run("board_read", main, os.environ.get("BIFROST_HEARTBEATS")))`; existing-test edit needs a grant: engine/tests/test_g11_heartbeat_jobs.py:31 and :40 and engine/tests/test_g11_heartbeat_jobs_entry.py:46, :65 and :49 (the key set) (key count and key set, +1), engine/tests/test_g11_row_state_stores.py STATE_WRITERS (add "tools/board_read.py": "the board items file and the board options file made from two Dum-E reads (a producer output for the ready, board and merge ticks, not row state); the tool still reads project.items.list, so the allow rule for the requester board-read is still NOT CHECKED (Open question 2)") | "key, wrapper, pins" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper |
| AP11 | docs/board-read-install.md has the sections (what one run does, the state folder: items.json, board-options.json, the fields file (who gives it), board-read.cron.lock, logs/; the two shapes; install by hand with the AP9 line; dry first and the 3 clean dry runs before `--write`; exit codes; NOT CHECKED) and exactly one cron line; docs/board-tick-install.md:20 and docs/merge-tick-install.md:20 say "made by `tools/board_read.py --write` (or by hand, read the same way)" in place of "made by whoever reads the board" | "doc lines changed" | no layout | no layout | tests | engine/tests/test_g11_v1_n4_board_read.py::Doc::test_install_doc_and_the_two_pointers |

## Words

New printed words, listed in full:
- `board-read items=<n> cards=<n> options=<n> written=<path,path or -> not_checked=<n>`
- `board-read status-field <id>`
- `--fields FILE` (new flag: the Status field id and option ids; the usage text names it)
- `NOT CHECKED: the store copy of project.items.3 is not shown fresh`
- `NOT CHECKED: board items: <why>` (why: `not a list`, `an item breaks the shape`, `no card of a plan ticket`, `ticket <t> has two cards`)
- `NOT CHECKED: board options: <why>` (why: `no --fields file given`, `fields file not readable`, `fields file too big or not json`, `field_id is not a positive int`, `no option named "1 Ready for Build" (NEEDS JARVIS)`, `an option name or id is not text`)
- `NOT CHECKED: board_read crashed (<Class>), nothing more done`
- `REFUSED: <path> exists and is not a regular file`

## Source of truth

tools/ready_fix_tick.py (:49-66, :297-316), tools/shadow_daily.py (:41-75), tools/board_apply.py (:34-43), tools/board_tick.py (items and options reading), tools/merge_tick_run.py (options file), engine/tower/dume_client.py (send, ok), engine/bifrost/heartbeat.py, docs/board-tick-install.md, docs/merge-tick-install.md, docs/ready-tick-install.md.
First cited fact: docs/board-tick-install.md:20 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The builder changes only tools/, docs/, engine/bifrost/heartbeat.py and engine/tests/; nothing under .github/.

## Open questions

1. NOT CHECKED: whether the store copy `project.items.3` carries `fetched_at` (AP3 fails closed without it; if it does not, the lead rules a different freshness proof, for example the mtime of the copy). Owner: the coordinator. Ruling: pending.
2. NOT CHECKED: the allow rule (the tool sends project.items.list as requester `board-read`) of Dum-E for the requester `board-read` (the same open point as the `shadow` requester in tools/shadow_daily.py). Owner: the coordinator. Ruling: pending.
3. A second tool also reads the board (the tower board cache job, docs/row-state-stores.md:21); two writers of one file are not wanted: this tool writes only STATE/items.json and STATE/board-options.json. Owner: the coordinator. Ruling: pending.
4. Who produces the --fields FILE: a person copies it from the board once (it changes rarely), or a later row (NOT CHECKED, ruling needed); the layout of the file is not verified against a real file. Owner: the coordinator.
5. Not run against the live Dum-E, KV or the tower crontab (NOT CHECKED). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: only read ops are sent | engine/tests/test_g11_v1_n4_board_read.py::Reads::test_only_read_ops_are_sent
DoD-2 | AP2: items validated by the readers and kept whole | engine/tests/test_g11_v1_n4_board_read.py::Items::test_items_are_validated_by_the_readers_and_kept_whole
DoD-3 | AP3: a store copy not shown fresh is NOT CHECKED | engine/tests/test_g11_v1_n4_board_read.py::Items::test_a_store_copy_not_shown_fresh_is_not_checked
DoD-4 | AP4: hostile store output | engine/tests/test_g11_v1_n4_board_read.py::Items::test_hostile_store_output_is_not_checked
DoD-5 | AP5: options from the --fields FILE | engine/tests/test_g11_v1_n4_board_read.py::Options::test_options_from_the_fields_file_and_refusals
DoD-6 | AP6: dry and atomic write | engine/tests/test_g11_v1_n4_board_read.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_keeps_a_good_file
DoD-7 | AP7: the three readers read the made files | engine/tests/test_g11_v1_n4_board_read.py::Readers::test_ready_move_board_tick_and_merge_tick_read_the_made_files
DoD-8 | AP8: lines and exit codes | engine/tests/test_g11_v1_n4_board_read.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback
DoD-9 | AP9: one cron line without --write | engine/tests/test_g11_v1_n4_board_read.py::Cron::test_print_cron_one_line_without_write
DoD-10 | AP10: JOBS key and heartbeat wrapper | engine/tests/test_g11_v1_n4_board_read.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
DoD-11 | AP11: the doc and the two pointers | engine/tests/test_g11_v1_n4_board_read.py::Doc::test_install_doc_and_the_two_pointers

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one tool, one doc, about 360 changed lines with tests); the Ready tick going live (BIFROST_READY_FIX_LIVE, the requester) is an owner step, not in this row
Risk: data
Test cases:
1. only read ops are sent | test: engine/tests/test_g11_v1_n4_board_read.py::Reads::test_only_read_ops_are_sent
2. items validated by the readers and kept whole | test: engine/tests/test_g11_v1_n4_board_read.py::Items::test_items_are_validated_by_the_readers_and_kept_whole
3. a store copy not shown fresh is NOT CHECKED | test: engine/tests/test_g11_v1_n4_board_read.py::Items::test_a_store_copy_not_shown_fresh_is_not_checked
4. hostile store output is NOT CHECKED | test: engine/tests/test_g11_v1_n4_board_read.py::Items::test_hostile_store_output_is_not_checked
5. options from the --fields FILE, refusals | test: engine/tests/test_g11_v1_n4_board_read.py::Options::test_options_from_the_fields_file_and_refusals
6. dry writes nothing, write is atomic, a good file is kept | test: engine/tests/test_g11_v1_n4_board_read.py::Write::test_dry_writes_nothing_and_write_is_atomic_and_keeps_a_good_file
7. the ready move, board tick and merge tick read the made files | test: engine/tests/test_g11_v1_n4_board_read.py::Readers::test_ready_move_board_tick_and_merge_tick_read_the_made_files
8. summary, exit codes, no traceback | test: engine/tests/test_g11_v1_n4_board_read.py::Lines::test_summary_exit_codes_and_a_crash_is_not_a_traceback
9. print-cron prints one line without --write | test: engine/tests/test_g11_v1_n4_board_read.py::Cron::test_print_cron_one_line_without_write
10. JOBS key and heartbeat wrapper | test: engine/tests/test_g11_v1_n4_board_read.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
