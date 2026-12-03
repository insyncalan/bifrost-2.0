# Digest tick: command and operation (row 1933)

`tools/digest_tick.py` is the caller of `digest_send.send_digest`. It reads the KV read only, builds the pickup plan with `reentry_tick.plan`, runs the entry check of each queued ticket that is Ready for Build in the KV and has facts (whether or not the lead has a free slot), and prints or sends the digest lines. The words are the approved lines of rows 1803 and 1804 (`entry_check.digest_lines`, `pickup.digest_lines`); the tool adds none.

## The command

    python3 tools/digest_tick.py --queue QUEUE.json --facts FACTS.json --lead LEAD --have N [--limit 10] [--deadline TEXT] [--send] [--state-dir STATE]

- Without `--send` (the default) each message is printed and nothing is sent or written: no sender call, no outbox file, no folder made.
- With `--send` each line is one message to the head through `notifier.notify`, ticket id `digest`, followed by `--deadline`; `notifier._text` puts the ticket id before the deadline, so a message reads `<line> digest <deadline>`. A missing or blank `--deadline` is `REFUSED: --send needs a non-blank --deadline`, exit 2, nothing sent. The code has no default deadline text: the deadline words are NEEDS the coordinator.
- `--have` has no default. Without it the lead line is `lead-a: not checked: the Build count of this lead was not read` (lead name, colon, then the reason; no parentheses), and the run still exits 0 (it is the approved line, not a failure). The Build count of a lead is not read from the KV by this tool (`--lead` and `--have` are passed by the caller, as for `tools/reentry_tick.py`).
- The outbox is the notifier's database file in the state folder (default `~/wo/state`). A repeat of the same line on the same Dubai day is the notifier's duplicate: it goes out once.
- The sender is the send command of `engine/tower/daily_cut.py` (`python3 ~/wo/pipeline/wo.py send --from <sender> --lead <coordinator> --no-gh TEXT`, the sender and lead words being those fixed in that file). A failing send does not stop the other lines; it is printed as `NOT CHECKED: send of '<line>' failed` and the exit is 2. The failed line stays pending in the outbox, so the next run on the same Dubai day sends it again (lines already sent are duplicates). `notifier.notify` also escalates a failed send through `notifier._escalate` to the head and to the lead (`ESCALATE_TO`), each with the text `send failed (<coordinator>): <line> digest <deadline>` (the `why` is the coordinator).

## Lock, stop file and bad input files

- With `--send` the run takes a non-blocking flock on `STATE/digest-tick.lock`. A held lock prints `digest-tick busy: another run holds the lock, nothing done`, exit 0; the KV is not opened and nothing is sent. A lock path that is not a regular file or cannot be taken is `NOT CHECKED: ... (nothing done)`, exit 2. A dry run takes no lock.
- With the file `STATE/digest-tick.off`, `--send` prints `digest tick: stop file set, nothing sent`, exit 0, and opens and writes nothing. A dry run is not stopped.
- A `--queue` file that is not a json list, or a `--facts` file that is not a json object, is one `NOT CHECKED:` line (`the queue file must hold a json list (nothing sent)`, `the facts file must hold a json object (nothing sent)`), exit 2, nothing sent.

## Exit codes

0: every line printed or sent. 2: REFUSED; the KV or an input file could not be read (`not checked: <error>`, nothing sent); a NOT CHECKED line (a key that failed to read, a stage outside 0..8, a failed send). A busy lock and a stop-file run exit 0 (one line, nothing done). A lock that cannot be taken (not a regular file, or an error other than busy) and an input of the wrong type exit 2 (one `NOT CHECKED:` line, nothing sent).

## Install

The build installs no cron line and no tower job, and this tool has no `heartbeat.JOBS` entry. Putting it on the tower is a separate step after Jarvis gives the deadline words; this document gives the command only.

## NOT CHECKED

A run against the live KV; the live `wo.py` sender; the deadline text; which tower job feeds `--queue`, `--facts`, `--lead` and `--have`.
