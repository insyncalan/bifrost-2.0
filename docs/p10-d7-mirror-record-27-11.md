# P10 D7: the record of a board write (27-11)

Built (pure code, no board write, no GitHub call, no executor):
- Event kind BOARD_MIRRORED: the fact "the mirror wrote this board field of this ticket". Body: `field` (status or release), `value` (text), `written_ts` (whole seconds, when the board was written). The envelope's `source` says who wrote.
- Fold (`engine/bifrost/dume.py`, `_board_result`): kept in `ticket_state.state.board[field] = {value, written_ts, source}`. Refused: unknown field, no value, no whole written_ts, a ticket the ledger does not have. A result written earlier than the one kept is recorded in the event log and does not change the state. Replay gives the same state.
- View (`engine/tower/views_build.py`, board_status section): reads only `state.board`. A BOARD_SET order (drift.py) and any other event never fill it. No record: "not checked" with a reason.
- Tests: `engine/tests/test_p10_board_mirror.py` (9 tests).

Still missing for D7 to pass live (owner: the Head / Dum-E):
1. The mirror executor: reads BOARD_SET orders from the outbox, writes the board (project #3), reads it back, and only then sends BOARD_MIRRORED with the read-back value and time. Not built.
2. The collector or mirror must send BOARD_MIRRORED through the gateway (source e.g. `dume-mirror`); nothing sends it yet.
3. The state engine path (decide.mjs / machine.mjs) does not list BOARD_MIRRORED; only the gateway's stand-in fold (dume.fold) handles it. If the live gateway decides with the engine, the kind must be added there (NOT CHECKED).
4. done.json D7 has no command and was not edited: once 1 and 2 run, a command can name `test_p10_board_mirror` plus a live check of one real ticket.
5. A real ledger with real board writes was not read: 0/535 stays until the executor has written.
