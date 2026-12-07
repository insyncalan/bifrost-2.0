# Merged PR list: feeder and cron wrapper, install and operate (row 2210)

`tools/pr_merged_feed.py` writes the merged PR list of the last 14 days for the merged-PR linker (row 2196). `tools/pr_merged_cron.sh` runs the feeder, checks the list's own `written_at`, then runs the linker. This page turns nothing live: the cron line is installed by Wanda only, and the PR installs nothing and edits no crontab.

## First thing Wanda does after the merge

1. Install the cron line (below). No Dum-E allow rule is needed (see below).
2. Create the live flag file: `echo live > STATE/pr-merged/apply` (a regular file with content). Without it every run is dry. This is the step that lets row 2196 go live; the dry default is the safety switch, not the end state.

## Dum-E requester (no allow rule needed)

The feeder asks Dum-E as requester `pr_merged_feed`. No allow rule is needed: the READ op `pr.list` is in `OPEN_READS` (`~/wo/dume_queue.py:61`), open to any requester. Do not add a `pr.list` key to the allow file: an entry there would refuse every other requester. The repo is `insyncalan/bifrost-2.0` (the long repo name, as tools/pickup_inputs.py). The call is `pr.list {"state": "closed", "since": <window start minus 1 h>, "max_pages": 10}`; no gh call, no token. A refusal (not allowed) is `NOT CHECKED`, rc 2, with the refusal text, and the old file is kept. A refusal is therefore a Dum-E fault, not a missing rule.

## What one run does

1. Feeder: ONE Dum-E read. A read that is refused, failed, cut (`result_rows_cut` not exactly false), or whose `count` is not the number of entries is `NOT CHECKED`, exit 2, nothing written. The reply is accepted only with `complete` exactly true. `complete` false is `NOT CHECKED: the closed PR list is not complete (complete False)`, with no other route; any other `complete` value is `NOT CHECKED` too. Fact for the mover chain: the real closed reply says `complete` false, so it writes nothing until Dum-E returns `complete` true. When present in the reply, `pages` must be exactly 1 and `rows_shown` must equal the entries read, else `NOT CHECKED`; an entry whose `state` is not exactly `closed` is dropped and named. `fields_trimmed` or `truncated_bodies` true is not refused: the required keys are checked per entry and `body` is not written. An all-dropped window (entries existed but every one was dropped) is `NOT CHECKED` too (the old file is kept); an empty file is written only when the source had no PR in the window.
2. Entries merged within 14 days (`WINDOW_DAYS`) are kept; an entry missing or with a non-text title, merged_at, merge_commit_sha, head_sha (40 lowercase hex) or base_ref, with a base_ref other than `main`, with a body or head_ref that is not text, or with a malformed value (non-integer number, merged_at in the future, repeated number), is dropped and named in the run line with the dropped count.
3. The file is one JSON object: `written_at` (integer seconds), `window_from` (integer seconds) and `prs`. It is written through a unique temp file (O_CREAT, O_EXCL, O_NOFOLLOW, O_NONBLOCK, 0600), fsync, then renamed. A symlink, folder or FIFO at the target or temp is `NOT CHECKED` exit 2 without hanging. A regular temp older than 10 minutes (a killed run) is removed and never blocks.
4. Age check: `written_at` inside the file (never file mtime). Missing, not an integer, a bool, in the future or older than 2 hours (7200 s) is `NOT CHECKED`, rc 2, and the linker is not started.
5. The linker runs as `pr_merged_link.py --merged LIST` (dry) and gets `--apply` only when the flag file is a regular, non-empty file; a folder, a symlink, an empty file or no file is dry. The linker's name and flags are row 2196's: if `tools/pr_merged_link.py` is not there the log says `link=absent`.
6. One line per run is appended to `cron.log`: `<UTC time> mode=<dry|apply> feed=<rc> fresh=<rc> link=<rc|skipped|absent> rc=<rc>`.

   The wrapper masks a failed feed by design: when the feeder exits 2 but the old list's `written_at` is under 2 hours old, the age check passes, the linker runs on the old list and the run's rc is 0. The line then ends with `note=feed-failed-old-list-kept-under-2h` (feed=2 fresh=0). A failed feed is hidden from the exit code for up to 2 hours; read `cron.log` for the note. After 2 hours the age check fails and rc is 2.

## Files (default state dir `$HOME/wo/state/bifrost-ticks-main`)

- `pr-merged/merged.json` the list
- `pr-merged/apply` the live flag file (`pr-merged/apply`): create with content to go live, remove to go dry
- `pr-merged/cron.log` one line per run

Environment overrides: `PR_MERGED_STATE`, `PR_MERGED_CHECKOUT`, `PR_MERGED_PYTHON`, `PR_MERGED_FEEDER`, `PR_MERGED_TOOL`.

## Shape for the consumer (open)

The list is `{written_at, window_from, prs:[{number, title, merged_at, merge_commit_sha, head_sha, base_ref, [body], [head_ref]}]}` (the Dum-E state form of `pr.list --state closed`, ruling WO-M51602; the webhook shape head.ref / head.sha / merge_commit is removed; this file parses no row number and reads nothing from the branch name, the shared loader does the row). Per entry `body` and `head_ref` appear only when the source had them; `head_ref` is display only. `tools/merged_to_5.py` (row 2198) reads `{"<pr number>": {state, head_sha, merged_at, merge_sha, repo, checks}}`. This feed does not convert: pr.list has no check runs, so `checks` cannot be filled. Decision for the PM, see the PR body.

## Print the cron line (for Wanda to install)

    python3 tools/pr_merged_feed.py --print-cron --state-dir STATE [--checkout DIR]

It prints 2 lines and writes nothing: a `mkdir -p` comment and the cron line (Wanda picks the minute):

    */10 * * * * flock -n STATE/cron-merged.lock timeout -k 10 300 bash CHECKOUT/tools/pr_merged_cron.sh >> STATE/cron-merged.out 2>&1

## Removal

Delete the cron line. The files stay; remove them by hand if wanted.

## NOT CHECKED

The live Dum-E read and its reply layout for closed PRs of this repo (merged_at, merge_commit_sha, head_sha, base_ref fields of the state form; real saved samples were not on the box when this was built, the tests use fixtures built from the ruling's key list), the crontab, the tower python and state paths, row 2196's linker interface.
