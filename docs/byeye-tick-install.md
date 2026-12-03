# By-eye tick: the runner seam (G11, row 2010, N7c)

`tools/byeye_tick.py` lists the tickets at QA that still owe a by-eye look and hands each to a runner command YOU provide. `engine/bifrost/byeye_run.py` is the pure part. No model call and no GitHub call is in this repo: the tool ends at an outbox file. It is not scheduled (no cron line, no JOBS key).

## What the tool does

1. Reads the tickets at KV engine stage 3 (read-only) and the facts file (`--facts`, the same file as `tools/qa_tick.py`).
2. For each, `qa_feed.need_of` says whether a by-eye is needed (declared size and risk plus the git diff of the head). If it is, the PR facts file of `--gh-facts DIR` (`<ticket>-<head8>.json` of `tools/gh_facts_collect.py`) is read and `byeye.oks_of` says whether an ok already stands on this head. No need, or an ok already there: no order. A need or file that cannot be read: `NOT CHECKED: ticket <t>: ...`, no order.
3. Dry (the default) prints the orders as one json document and `byeye_tick orders=<n> ran=0 lines=0 not_checked=<n>`. It calls no runner and writes nothing, not even the outbox. A (ticket, head8) already in the outbox is not listed again.
4. `--run` hands each order to the runner and checks the answer. It needs `--runner-cmd PATH` and the switch file `--live-file FILE` (a regular file a person made). Without the switch file: `REFUSED: --run needs --live-file FILE and that file must exist`, exit 2, nothing started. Without the runner: `REFUSED: --run needs --runner-cmd PATH`. At most `--max-runs N` orders per pass (default 1, a flagged guess) and `--timeout` seconds each (default 600, a flagged guess).
5. An ok answer is checked with the rules of `byeye.py` (never the PR author, the row owner, a relay or bot login, a look-alike, a word for nobody, a name that is not login-shaped or is in two scripts) and its line is appended to `--outbox`, once per (ticket, head8).

## The order (one json line on the STDIN of the runner)

`{"ticket", "pr", "head", "head8", "widths": [1400, 900], "not_readers": [<the PR author>, <the row owner>], "line_form": "BYEYE <pr> <head8> OK (<Name>, widths 1400 900)"}`

## The answer (the FIRST line of the runner's stdout, at most 64 KiB, exit code 0)

`{"reader": "<login-shaped name>", "ok": true, "note": "..."}`. `ok` must be exactly `true` to make a line. `ok` false is reported as `no by-eye ok: <note>` and writes nothing (a failed look is a READ CHANGES or no line, never an outbox line). Any other answer, a timeout or an exit other than 0 is `NOT CHECKED: ticket <t>: ...`. A refused reader is `REFUSED: ticket <t>: reader <name>: <reason>`. Exit: 0 all done or nothing to do, 1 a REFUSED reader, 2 anything NOT CHECKED.

## The outbox

One json line per accepted look: `{"ticket", "pr", "head8", "body"}`. `body` is the FIRST line of the PR comment to post. The file is opened with O_APPEND and only if it is a regular file; a FIFO, a symlink or a folder is REFUSED.

## What the owner or relay must provide

Nothing of this is in the repo (NOT CHECKED): the row proves the seam with fakes only.

(a) An executable `--runner-cmd` that starts a fresh Sonnet reader (not the builder, not the PR author, not the row owner), has it look at the preview of the head at widths 1400 and 900, and prints one json line `{"reader": "<login-shaped name>", "ok": true|false, "note": "..."}`.
(b) A poster that takes the outbox lines and posts each `body` as the FIRST line of a PR comment (the relay, Dum-E; this tool never calls GitHub).
(c) A preview of the PR head that the reader can open.

LIMIT: that the reader is fresh and looked at both widths is the reader's word; the code checks the name only.
