# Pickup tick: install and operate (row 1925)

`tools/pickup_tick_run.py` is the scheduled caller of `tools/pickup_path.py --kv`. It changes neither pickup_path nor the KV. It only builds the one command, runs it under a lock, prints what it printed and logs the run. pickup_path opens the KV and the Dum-E client (tower python only), so a GitHub workflow cannot run it: the caller is the tower cron.

## What one run does

1. Takes the lock `pickup-tick.lock` in `--state-dir`. A held lock: `pickup-tick-run busy: another run holds the lock, nothing done`, exit 0, nothing started, no log line.
2. The stop file `STATE/pickup-tick.stop`: when it exists the run prints `pickup-tick-run stopped: <path> is present, nothing run`, logs one line with mode `stopped`, exits 0 and starts nothing, dry or live. Create it to stop the schedule, delete it to go on.
3. With `--apply` only: a blank or missing `--quote` is `REFUSED: --apply needs --quote`; that is `exit 2`, starts nothing and logs nothing. There is no dry-run count any more (row 2132, Alan 06-12 22:07 via Wanda: "No dry count of 3 any more"): a live run may be the first run. A row that passes is moved; a row that fails or is skipped is pushed back on its own (it stays at stage 1 with its reason in the pickup_path report) and never holds up the other rows. The hold file, the stop file and the `--quote` refusal stay.
4. The tickets are the JSON list in the `--queue` file. An unreadable, empty or malformed queue is `NOT CHECKED: pickup_path did not run (<reason>)`, exit 2.
5. Runs ONE command, timeout 600 s: `PYTHON CHECKOUT/tools/pickup_path.py TICKETS --kv --quote WORDS --repo CHECKOUT` plus each input file flag that was given (`--queue`, `--claims`, `--deps`, `--files`, `--bodies`, `--ready-hash`, `--stamps`, `--adds`, `--on-main`, `--open-prs`, `--repos`, `--heads`, `--merged-prs`). `--apply` is added only when this tool got the explicit `--apply` flag. Who builds the input files is another row (ruling Q1): this tool only passes the paths on.
6. Prints every line pickup_path printed, unchanged, then the run line and appends one JSON line to `STATE/pickup-tick-runs.jsonl`.

Run line: `pickup-tick-run <date time Dubai> mode=<dry|live> tickets=<n> picked=<n> skipped=<n> exit=<code>`. tickets = rows in the one JSON document pickup_path prints, picked = rows with action `pick`, skipped = rows with action `skip`. A count that cannot be read prints `-`.

A command that raises, exits with a code other than 0, 1, 2, or prints nothing is `NOT CHECKED: pickup_path did not run (<reason>)`, exit 2. It is never reported as no change.

Exit codes: pickup_path's own (0 every ticket passed, 1 a ticket failed or was skipped, 2 not checked); 2 for REFUSED and for anything else.

## The digest (row 1970)

With `--plan FILE --digest-deadline TEXT` the run makes ONE `digest_send.send_digest` call after the run line, with the pickup plan in FILE (JSON `{"entries": [[lead, ticket]], "shortfall": [[lead, have, short, why]]}`; another row makes it). The words are the lines of `pickup.digest_lines`, not new ones. Dry is the default: nothing is sent, no outbox row is written, and each message is printed. With `--apply` each line goes out through `notifier.notify` with ticket id `digest`, and a live send needs three things that a person provides: `--apply` in the crontab line, a sender module that exists on the tower (`--sender MODULE:FUNC`, a function `sender(to, text, key)` that raises on failure) and an outbox path (`--outbox FILE`, an sqlite file that `notifier.open_outbox` opens or makes). `--sender` and `--outbox` are read only with `--apply` and `--plan`; without `--apply` the module is not imported and the file is not opened. The tower sender is written by a person: the repo ships no sender and the tool names none, and the live digest stays off until a person types `--apply --sender --outbox` into the crontab line. The module must be importable by the cron python (set `PYTHONPATH` in the line; not checked on the tower), and importing it runs its code, so only a person types it. A sender or connection handed in by the caller wins over the options. Nothing is sent, no outbox row is written, and the pickup run's exit code and log line stay the same in these cases, each one line: `NOT CHECKED: digest not sent (a live send needs con and sender)` (neither the options nor a handed-in sender and connection); `NOT CHECKED: digest not sent (a live send needs --sender and --outbox)` (one option without the other); `NOT CHECKED: digest not sent (sender not loadable: <reason>)` (a spec that is not one module path, a colon and one name, a module that cannot be imported, a name that is missing or not callable; the reason is a fixed word or the exception class name); `NOT CHECKED: digest not sent (outbox not usable: <ErrorName>)` (a link, FIFO, folder or device at the path, or a file sqlite cannot open; a missing path is made). A plan file that cannot be read or has the wrong shape prints `NOT CHECKED: digest not sent (<reason>)` and sends nothing. The digest never changes the exit code or the log line of the pickup run. Without `--plan` there is no digest and no new output. A repeat of the same line on the same day is the notifier's duplicate, so a 5-minute schedule sends a line once a day. NOT CHECKED: which sender the tower uses, the tower cron line with `--plan`. `--print-cron` copies `--sender` and `--outbox` into the line when given and never `--apply`.

## Dry first

Without `--apply` the run is dry: pickup_path writes nothing and orders no branch. Clean dry run = run line `exit=0` and no `NOT CHECKED` or `REFUSED` line. The log line of a dry run carries `"clean": true` only then. pickup_path itself needs a non-blank `--quote` even when dry (exit 2 otherwise), so the cron line carries the quote.

No dry-run count (row 2132): the tool does not read the run log before a live run. A dry run first is still a good habit, not a rule. The log line of a live run carries `"clean": false`; nothing reads that flag.

The live step needs the pickup words, relayed with their time, as `--quote`. While the pickup pause stands (ruling Q2) the schedule stays dry; no pause check is built into the tool.

## Install (by hand; the tool installs nothing)

    python3 tools/pickup_tick_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT --queue QUEUE.json --quote WORDS [input file flags] [--plan PLAN.json --digest-deadline TEXT] [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (run it once by hand; the default is `STATE/logs`) and one crontab line that runs every 5 minutes:

    */5 * * * * flock -n STATE/pickup-tick.cron.lock timeout -k 10 600 PYTHON CHECKOUT/tools/pickup_tick_run.py --state-dir STATE --checkout CHECKOUT --quote WORDS ... >> LOGS/pickup-tick.out 2>&1

`--plan` (made absolute) and `--digest-deadline` are in the line only when given, each quoted for the shell. The printed line never carries `--apply`. Going live is typing `--apply` into the crontab line by a person, after the quote exists. Read the log with `tail -n 5 STATE/pickup-tick-runs.jsonl`.

## The queue file (row 1962)

Who makes the queue file: `tools/pickup_queue.py`. It lists the tickets of the KV rows that are ready to be picked (the rule is `engine_view` of `engine/bifrost/kv_ledger.py`, the same one `pickup_path --kv` uses; there is no second rule) and writes them as one JSON list that `--queue` reads. Order: a ticket with a well-formed `stopped` field first (oldest stop first), then the rest by the row field `p` (P0 first), then the row field `rank` (lower first), then ticket number (row 2045). A row with no p sorts after P3 and the dry output prints `NOT CHECKED: ticket <t> has no p, sorted after P3` for it; the exit code does not change. Rows with no p and no rank keep the old order (stopped first, then ticket number). It only reads the KV (tower python, `kv_ledger.open_live`); it writes no KV field, starts no process and installs no crontab line.

The command (dry is the default: it prints the list and one summary line and writes nothing):

    python3 tools/pickup_queue.py
    python3 tools/pickup_queue.py --write QUEUE.json

`--write` is the only thing that writes a file. A relative path is made absolute first (the summary line names the absolute path). The write is atomic (temp file in the same folder, fsync, rename). A link, FIFO, folder, device or dangling link in the target's place is refused and never hangs. A KV that cannot be read, a wrong answer shape, no ready row, or a write that fails is `NOT CHECKED: pickup_queue did not run (<reason>)`, exit 2, and an existing file stays as it was. A key whose read failed is NOT CHECKED (ticket AP4: NOT CHECKED = exit 2): it is named in its own NOT CHECKED line, the run exits 2, and the keys that read fine are still listed (printed). With `--write` and a failed key nothing is written: an existing queue file stays byte for byte and the good tickets are only printed (AP4: on NOT CHECKED the existing file is left as it was). All keys failed: exit 2, nothing listed.

The exit files still have no producer: `exit-tickets.json` and `exit-facts.json` of `tools/exit_tick_run.py` are made by hand until the Ready for QA signal source is named (row 1962, Open question 1). This tool does not make them.

NOT CHECKED: a run against the live KV; which KV stage and sub-state the live `engine_view` calls ready; who runs this tool on the tower and when (no crontab line is given here).

## NOT CHECKED

Not run against the live KV or Dum-E. The tower crontab, its timezone and its python (the one that opens the KV) are not checked. Who feeds the queue and input files on the tower is not checked (another row). No heartbeat entry exists for this job (it needs an entry in `engine/bifrost/heartbeat.py`, another file).

Files: the lock, the run log, the queue and the stop file are each checked with lstat; a link, a FIFO or a folder in their place is refused, never opened blocking and never followed (open with O_NONBLOCK and O_NOFOLLOW, then a regular-file check on the open file). A lock or queue that is refused, output nested too deep to read: `NOT CHECKED: pickup_path did not run (<reason>)`, the run line, exit 2. A run log that cannot be written: `NOT CHECKED: run log <path> not written`, exit 2. The stop file counts as present when anything is at that path. The cron line starts the command with `timeout -k 10 600`.

## The queue run (row NEW-N5)

`tools/pickup_queue_run.py` is the scheduled caller of `tools/pickup_queue.py`, like `pickup_tick_run.py` is for the tick. It runs ONE command under `timeout 240`: `PYTHON CHECKOUT/tools/pickup_queue.py`, and adds `--write QUEUEFILE` (default `STATE/pickup-queue.json`, made absolute) only while the file `STATE/pickup-queue.write` is a plain file. A person makes that file (no dry-run count, row 2132); the tool never creates, edits or removes it, and the cron line never names it. Without the file the run is dry and writes nothing. Remove the file to go back to dry.

Live proof: run `tail -n 5 LOGS/pickup-queue.out` after a run. A write shows two lines, the last `pickup-queue <ts> mode=write ready=<n> listed=<n> written=<path>` line and the last `pickup-queue-run <ts> exit=0 mode=write` line; they are not necessarily adjacent, because a `pickup-plan` line may sit between them. A run prints `written=no` and exit 2 when notes exist or the plan was skipped. So a proof needs written=<path> and exit=0 (`written=no` with exit 2 is not a proof). Kill switch: `rm STATE/pickup-queue.write`; the next run prints `mode=dry`. Hard stop: `touch STATE/pickup-queue.stop`, which wins over the switch file. NOT CHECKED: the tower log.

Print the line, then install it by hand (the tool installs nothing):

    python3 tools/pickup_queue_run.py --print-cron --state-dir STATE --checkout CHECKOUT [--python PYTHON] [--queue-file F] [--logs-dir LOGS]

The plan file (row 2009, NEW-N6a): while the same switch file `STATE/pickup-queue.write` exists, the run also passes `--plan-write PLAN.json` to `pickup_queue.py` (PLAN default `STATE/pickup-plan.json`, option `--plan-file`; no second switch, and the cron line never carries `--plan-write`). `pickup_queue.py` counts the Build rows (engine stage 2) per lead of `pickup_path.BUILD_LEADS` by the KV row field `owner` (constant `LEAD_FIELD`; NOT CHECKED against the live KV, a wrong field gives count 0) and writes `{"entries": [], "shortfall": [[lead, have, short, why]]}` atomically; a lead at 10 has no row, and a key that failed to read means no plan is written. The file is what `pickup_tick_run.py ... --plan FILE --digest-deadline TEXT` reads; nothing is sent by the queue run. A stale plan file (the queue run stopped) keeps being digested; the notifier same-day rule limits it to one send a day.

The line (minutes 1,6,11,... so the queue file is fresh before the `*/5` tick):

    1-56/5 * * * * flock -n STATE/pickup-queue.cron.lock timeout -k 10 240 PYTHON CHECKOUT/tools/pickup_queue_run.py --state-dir STATE --checkout CHECKOUT [--queue-file F] >> LOGS/pickup-queue.out 2>&1

Each run: the stop file `STATE/pickup-queue.stop` (anything at that path) prints `pickup-queue-run stopped: <path> is present, nothing run`, exit 0; a held lock `STATE/pickup-queue.lock` prints `pickup-queue-run busy: another run holds the lock, nothing done`, exit 0; a `--state-dir` that is not a folder is `REFUSED: --state-dir <path> is not a folder`, exit 2. Otherwise every line pickup_queue printed is printed unchanged, then the run line:

    pickup-queue-run <date time Dubai> exit=<code> mode=<dry|write>

Exit codes: pickup_queue's own (0 ok, 2 NOT CHECKED); 2 for anything else. NOT CHECKED (`NOT CHECKED: pickup_queue did not run (<reason>)`, run line exit=2): a call that raises or times out, an exit code other than 0 or 2, no output, a lock that is a link, FIFO or folder. A switch file that is not a plain file counts as absent (dry) and is never opened. The beat name is `pickup_queue_run` (key in `heartbeat.JOBS`, interval 300). An empty Ready list is pickup_queue exit 2, so the beat is `fail` while nothing is Ready. NOT CHECKED: the tower crontab, its python, which path the tower uses for STATE.

## The branch order: repo, base sha, order before move (clark-plan #2117)

With `--repos FILE` ({ticket: Dum-E repo name, "code" = clark, "insyncalan/bifrost-2.0"}) and `--heads FILE` ({repo: full 40-hex main sha of THAT repo}) pickup_path orders `refs/heads/row-<ticket>` in the ticket's repo at that repo's main sha (not the sha of the engine checkout). A ticket with no repo, or a repo with no full sha, is `NOT CHECKED: ...` and nothing is ordered or moved. Without `--repos` the old one-repo path stays (clark, the head of `--repo`).
The branch is ordered FIRST. Only when Dum-E answers `done` or `noop` does the row move from KV stage 1 to 2. Any other answer is `NOT DONE: Dum-E answered '<status>' for row-<n> in <repo> on <sha8> (<reason>)`, the row stays at stage 1 and no move is written; the next row goes on. If the order was done and the KV move then fails, the line says `the branch row-<n> WAS created`.
A stale `row-<n>` that exists at another sha is the Dum-E answer `conflict` ("Dum-E never moves or deletes a ref"): the row is reported NOT DONE with that text and stays at stage 1; a person decides (delete or rename the branch). Not checked: Dum-E's answer for a ref that exists at the SAME sha.

`heads.json` is read with `git rev-parse origin/main` in each checkout (bifrost-2.0 and, with `PICKUP_CLARK_CHECKOUT`, clark). The tool does NOT fetch: the cron needs checkouts whose `origin/main` is fresh (run `git fetch origin` in each before the tick, or the base of the branch order is the last fetched main).
