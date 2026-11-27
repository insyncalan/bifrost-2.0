ledger.epic_split (clark-plan row 1726). Built on a copy of the OLD box files (see "Not checked"); apply on the tower and re-run the tests there.

Apply (from the tower ~/wo root; dry run first):
  cd ~/wo
  patch -p1 --dry-run < /path/to/epic-split.patch && patch -p1 < /path/to/epic-split.patch
  patch -p1 --dry-run < /path/to/epic-split-consumer.patch && patch -p1 < /path/to/epic-split-consumer.patch   # only if the tower consumer is ~/wo/dume_consumer.py with execute_ledger()
Files: dume_queue.py (OPS, LEDGER_OPS, validate block), dume_cli.py (help + `dume ledger epic_split`), ledger_cmds.py (one branch in plan), ledger.py (command list), NEW ledger_epic_split.py, NEW tools/tests/test_ledger_epic_split.py; consumer patch: dume_consumer.py (one elif in execute_ledger).

Run the new tests (23 tests; the Consumer class (2) skips if dume_consumer is not importable):
  cd ~/wo && ~/wo-venv/bin/python -W ignore -m unittest -v tools.tests.test_ledger_epic_split
Neighbour tests (must stay as they were before the patch; run before and after and compare):
  cd ~/wo && ~/wo-venv/bin/python -m unittest tests.test_dume_one_door_22_11   # path of that file on the tower: not checked
  plus the whole-tree scanners (test_platform_source etc.) per the team rule for a new test file.

Use:  dume ledger epic_split ROW --title 'Epic - 3 Features <original description>' --parts 11,12,13 --by NAME [--key OPID]
Stored on the epic row: epic_split = {event: EPIC_SPLIT, epic, title, parts, by, ts} + one fix_log entry (cmd epic_split).
