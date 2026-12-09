# Rework notify: install and operate (row NEW-N8a)

`tools/rework_notify_run.py` is the scheduled caller of `tools/rework_notify.py`. That tool reads the outbox file `STATE/rework-outbox.sqlite` (read only) and tells the lead of each open rework job once per ticket and head. The wrapper runs it in the same process under a lock, prints ONE summary line and logs the run. It changes neither the tool nor the outbox. The tower cron is the caller.

The wrapper sends only through a sender passed to `main(..., sender=)`. The shell entry (`entry()`, issue 2112) injects one when env `REWORK_NOTIFY_SAY_SH` names an executable file: it runs `WO_FROM=rework-notify $REWORK_NOTIFY_SAY_SH wanda "<text>"` (no shell, the text as one argument under 300 characters, 30 s timeout) for every notice, whoever the lead is (ruling 06-12: Wanda is the owner). A non-zero exit, a timeout or an OS error is a failed send: NOT CHECKED, not counted as sent, tried again next run. With the variable unset or not executable the entry prints `NOT CHECKED: REWORK_NOTIFY_SAY_SH is unset or not an executable file, dry` on stderr and stays dry. Without the variable there is no sender, and the send file alone sends nothing. No path is baked into the code.

## What one run does

1. Takes the lock `rework-notify.lock` in `--state-dir`. A held lock: `rework-notify-run busy: another run holds the lock, nothing done`, exit 0, nothing called.
2. The stop file `STATE/rework-notify.stop`: when anything exists at that path the run prints `rework-notify-run stopped: <path> is present, nothing run`, logs one line with mode `stopped`, exits 0 and calls nothing. Create it to stop the schedule, delete it to go on.
3. The outbox `STATE/rework-outbox.sqlite` is written only by the tick's apply run (`docs/rework-tick-install.md`: the tick writes the outbox only when its own apply file exists). Until it exists the run prints `rework-notify-run <date time Dubai> mode=dry outbox=absent would=0 not_checked=0 exit=0` and calls nothing. That is not an error.
4. Runs `rework_notify.main(["--outbox", OUTBOX])` and prints each `would send to <lead>: <text>` line unchanged, then `rework-notify-run <date time Dubai> mode=<dry|send> would=<n> not_checked=<n> exit=<code>`, and appends one JSON line to `STATE/rework-notify-runs.jsonl`.

A tool that raises or exits with another code prints `NOT CHECKED: rework notify did not complete (<reason>)`, exit 2. A FIFO, folder or link at the outbox path is never opened; a file over 64 MB is not read. Exit: the tool's own exit (0 or 2), else 2.

## The two state files

- `STATE/rework-notify.stop`: stops the run (see above).
- `STATE/rework-notify.send`: a regular file a person creates. No code and no step here creates it. With it AND a sender injected into `main`, the run opens the outbox, calls the tool in its send mode and closes the connection; the line says `mode=send`. With it and no sender (the variable above unset or not executable) the run prints `NOT CHECKED: rework-notify.send is set but no sender is wired, dry`, stays dry and exits 2. Remove it and the run is dry again. A symlink, folder or FIFO at that path counts as not set.

A sent NOTIFY row for the ticket, lead and head is the record, so a later run tells nobody twice; a send that failed is tried again next run.

## Install (by hand; the tool installs nothing)

    python3 tools/rework_notify_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (once, by hand; default `STATE/logs`) and ONE crontab line, every 10 minutes:

    */10 * * * * flock -n STATE/rework-notify.cron.lock timeout -k 10 540 PYTHON CHECKOUT/tools/rework_notify_run.py --state-dir STATE >> LOGS/rework-notify.out 2>&1

The line never names the send file. Read the log with `tail -n 5 STATE/rework-notify-runs.jsonl`.

## Sending: the env var and the one allow rule

A real send needs ALL of: the send file, `REWORK_NOTIFY_SAY_SH` set in the cron environment to the team's say.sh (an absolute path, executable), and 3 clean dry runs first (`mode=dry would=0 not_checked=0 exit=0` or the expected `would send` lines in the log, no NOT CHECKED). Set the variable in the cron line by hand, for example `REWORK_NOTIFY_SAY_SH=<path to say.sh>` before `flock`; `--print-cron` does not print it.

The one allow rule (Wanda grants it): the session or user that runs the cron may execute that single say.sh, e.g. `Bash(<path to say.sh> wanda *)`. Nothing else is needed.

## NOT CHECKED

- The live say.sh, its path and the allow rule are NOT CHECKED: tests stub subprocess, no message was sent.
- Not run against the live outbox. The tower crontab, its timezone and its python are not checked. The job `rework_notify_run` is in `heartbeat.JOBS` (every 10 minutes); a missing beat of two intervals (1200 s) is listed by the heartbeat tick.

## Live proof

Proof that ONE message goes out for a scratch 4R row, then the send file is taken away again. Everything runs on a scratch state folder STATE (not the live one) with one open rework job for the scratch ticket. Every notice goes to wanda (ruling 06-12), so the message is looked for in Wanda's inbox, not in the builder's.

Before it starts: the scratch ticket needs an engine stage below 5 in the live KV ledger. Without that the run prints `NOT CHECKED: ticket T: its state is not known, no notice` and sends nothing; an unreadable ledger gives exit 2 and no send.

1. The dry run first (no send file, nothing is sent):

        python3 tools/rework_notify_run.py --state-dir STATE

   Expected: one `would send to LEAD: ...` line and `mode=dry would=1 not_checked=0 exit=0`.

2. Create the send file by hand and run once with the say.sh of the team:

        touch STATE/rework-notify.send
        REWORK_NOTIFY_SAY_SH=<path to say.sh> python3 tools/rework_notify_run.py --state-dir STATE

   Expected summary: `mode=send would=0 not_checked=0 exit=0`.

3. `would=0` in send mode does NOT prove a send: `would` counts only `would send to` lines, so it is 0 in send mode whether or not anything went out. The evidence is both of these:
   - the say.sh call: one message arrives in Wanda's inbox (text: the failing steps, the ticket id, the 8-character head, `Lead: LEAD.`);
   - the sent row, expected value 1:

         sqlite3 STATE/rework-outbox.sqlite "SELECT count(*) FROM outbox WHERE kind='NOTIFY' AND status='sent'"

4. Flip back at once, so the next run is dry again:

        rm STATE/rework-notify.send

   The next run says `mode=dry`; a later open job at another head is only listed as `would send to`, never sent.
