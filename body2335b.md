Built by: Parker
Closes clark-plan #2335

# Row 2335: a poller cursor above the newest real event id is a named stop `ahead`

HEAD: 12f9267dc1c700af49113dd271f8fe5f007b840f (1 commit on main 6f6a6b28). DRAFT until 2 non-builder reads and the per-head WO-GRANT (guarded: /engine/bifrost/). Ruling: Romanoff WO-M69052 (named stop, no silent clamp).

## What changed (5 files)
- `engine/bifrost/poller.py` `poll_once`: when last_id is above the newest id of page 1: status `ahead` (text AHEAD_LINE), 0 events, state untouched. With reset=True: status `reset`, last_id = max(ids), etag saved.
- `engine/bifrost/feed.py`: `ahead` is a named stop like `gap` (state not saved).
- `tools/feed_events.py`: gap_gate prints the ahead line, exit 2; reset on an ahead cursor logs once (existing path) and prints that no id lies between; both --kv --apply paths and the dry path.
- `tools/poll_events.py`: `ahead` maps to exit 2.
- `engine/tests/test_defect_ahead_cursor_poller.py`: new, 7 tests (the name the ticket DoD gives). No existing test line changed.

## Per-AP (from engine/, `PYTHONPATH=.:tests python3 -m unittest tests.<module>`, head 12f9267dc1c700af49113dd271f8fe5f007b840f)
| AP | Test | Output |
|---|---|---|
| AP1 | test_a_cursor_above_the_newest_id_is_a_named_stop (poller) + test_the_callers_exit_2... (state bytes equal, 0 created) | ok |
| AP2 | test_reset_cursor_moves_an_ahead_cursor_to_the_newest_id (both paths, 1 log line) + test_the_reset_moves_an_ahead_cursor... (poller) | ok |
| AP3 | test_a_cursor_at_or_below_the_newest_id_is_unchanged | ok (pin, passes before and after) |
| AP4 | test_defect_2237 (23 tests, existing, unchanged) + test_a_real_gap_is_still_a_gap | ok |
| AP5 | test_an_empty_200_a_304_and_priming_are_unchanged | ok (pin, passes before and after) |
| AP6 | test_the_callers_exit_2_and_print_the_ahead_line (feed_events apply + live, poll_events) | ok |
Also run, all OK: test_poller_413 (20), test_w9_4b_poller (14), test_g11_feed_intake (39). Changed code: `Ran 7 tests ... OK`.

## Red first (same test file, code files at main 6f6a6b28)
`Ran 7 tests, FAILED (failures=4, errors=1)`: FAIL a_cursor_above_the_newest_id_is_a_named_stop, the_reset_moves_an_ahead_cursor (poller), reset_cursor_moves_an_ahead_cursor (apply and live); ERROR the_callers_exit_2_and_print_the_ahead_line (no AHEAD_LINE yet). Pass before and after (pins): at_or_below_unchanged, real_gap_is_still_a_gap, empty_200_304_and_priming.

## Local checks
ci_scan: `python3 tools/ci_scan.py --repo . --base 6f6a6b28 --head HEAD` -> "clean", rc 0 on this head. (First head 2bbc5651 was refused: author and committer noreply@clark.local. Re-authored as noreply@users.noreply.github.com, force-pushed.) engine/bifrost/poller.py is not in frozen_shas.json (grep: 0 hits for poller, feed, feed_events, poll_events).

## NOT CHECKED
Bifrost CI on this head; full engine suite; how the live cursor got above the ids (ticket says NOT CHECKED); the live state file (Wanda lowers it by hand).
