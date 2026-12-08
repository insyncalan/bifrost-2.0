# pr_link cron and feeder: install and operate (row 2199)

`tools/pr_list_feed.py` writes the open PR list that `tools/pr_link.py` reads. `tools/pr_link_cron.sh` runs the feeder, checks the list age, then runs `pr_link`. This page turns nothing live: the cron line is installed by the tower operator only, and the PR installs nothing and edits no crontab.

## What one run does

1. Feeder: ONE Dum-E `pr.list` read (state open, max_pages 10; no gh call, no token). A read that is failed, raises, lacks the `complete` or `result_rows_cut` key, is not complete, cut, or whose `count` is not the number of entries is `NOT CHECKED`, exit 2, and nothing is written: the old list stays.
2. The list is written through a unique temp file (O_CREAT, O_EXCL, O_NOFOLLOW, 0600), fsync, then renamed over `prs.json`. A symlink or folder at the target, or a temp that cannot be made exclusively, is `NOT CHECKED` exit 2. A temp left by a killed run has another name and never blocks the next run.
3. Age check: the `written_at` inside the list file (a top-level key, integer epoch seconds). The file time (mtime) is never read, so touching or copying the file does not make an old list fresh. Older than 2 hours (7200 s), in the future, or a `written_at` that is missing, empty, None, true/false, not a whole number or an unreadable file is `NOT CHECKED`, the run ends with rc 2 and `pr_link` is never started.
4. `pr_link --prs ARRAY`, dry. `pr_link` reads a bare list, so the age check also writes the `prs` list of the file into a private temp file in `pr-link/` (removed at the end of the run) and that is the file `pr_link` gets. It gets `--apply` only when the apply flag file is a regular file (a folder, a symlink or no file is dry).
5. One line is appended to `cron.log` per run: `<UTC time> mode=<dry|apply> feed=<rc> fresh=<rc> link=<rc|skipped> rc=<rc>`. A failed feeder alone (feed=2) does not stop the run while the old list is under 2 hours old.

The list holds open PRs only (decided on the ticket): merged PRs are not in the list. `pr_link` links every entry it is given, so a merged PR in that file would be linked. Merged PRs come from the separate feed `tools/pr_merged_feed.py` (row 2210, PR #1032); row 2196 reads that merged list. This feed does not link anything: it only writes the open list.

## Files (default state dir `$HOME/wo/state/bifrost-ticks-main`)

- `pr-link/prs.json` the list: one object `{"written_at": <epoch seconds>, "prs": [{"number", "title", "head": {"ref"}}, ...]}`
- `pr-link/apply` the apply flag file: create it (`touch`) to go live, remove it to go dry again
- `pr-link/cron.log` one line per run

Environment overrides: `PR_LINK_STATE`, `PR_LINK_CHECKOUT`, `PR_LINK_PYTHON`, `PR_LINK_FEEDER`, `PR_LINK_TOOL`.

## Print the cron line (for the tower operator to install)

    python3 tools/pr_list_feed.py --print-cron --state-dir STATE [--checkout DIR]

It prints 2 lines and writes nothing: a `mkdir -p` comment (run it once) and the cron line, which looks like this (the operator picks the minute):

    */10 * * * * flock -n STATE/cron.lock timeout -k 10 300 bash CHECKOUT/tools/pr_link_cron.sh >> STATE/cron.out 2>&1

The line never carries the apply flag; going live is the file `STATE/pr-link/apply`.

## Before the first run

`pr.list` is in Dum-E's `OPEN_READS` (`~/wo/dume_queue.py`), so the requester `pr_list_feed` needs no allow rule (adding a `pr.list` key would refuse other requesters). Use the long repo name `insyncalan/bifrost-2.0`. Not checked: a live read.

## Removal

Delete the cron line. The files `prs.json`, `cron.log`, `cron.lock` and `cron.out` stay; remove them by hand if wanted.

## NOT CHECKED

The live Dum-E read and its reply layout for this repo, the crontab, the tower python and the state paths, a run against the live KV.
