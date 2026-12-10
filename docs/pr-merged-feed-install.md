# Merged PR list: feeder and cron wrapper, install and operate (row 2210)

`tools/pr_merged_feed.py` writes the merged PR list of the last 3 days for the merged-PR linker (row 2196). `tools/pr_merged_cron.sh` runs the feeder, checks the list's own `written_at`, then runs the linker (`pr_link_merged.py`), ONE gh_state step (`merged_gh_state.py`, row 2253) and ONE mover step (`merged_to_5.py`, row 2249). This page turns nothing live: the cron line is installed by Wanda only, and the PR installs nothing and edits no crontab.

## First thing Wanda does after the merge

1. Install the cron line (below). No Dum-E allow rule is needed (see below).
2. Three separate live switches: `echo live > STATE/pr-merged/apply-link` lets the linker (row 2196) write; `echo live > STATE/pr-merged/apply-gstate` lets the gh_state step (row 2250 tool, row 2253 wrapper step) write; `echo live > STATE/pr-merged/apply-move` lets the mover (row 2198) write. Each is a regular, non-empty, non-symlink file. All absent = all steps dry. Turn the linker on first, then gh_state, and the mover last (the mover refuses a row without gh_state). The old single file `apply` switches nothing.

## Dum-E requester (no allow rule needed)

The feeder asks Dum-E as requester `pr_merged_feed`. No allow rule is needed: the READ op `pr.list` is in `OPEN_READS` (`~/wo/dume_queue.py:61`), open to any requester. Do not add a `pr.list` key to the allow file: an entry there would refuse every other requester. The repo is `insyncalan/bifrost-2.0` (the long repo name, as tools/pickup_inputs.py). The call is `pr.list {"state": "closed", "since": <window start minus 1 h>, "max_pages": 10}`; no gh call, no token. A refusal (not allowed) is `NOT CHECKED`, rc 2, with the refusal text, and the old file is kept. A refusal is therefore a Dum-E fault, not a missing rule.

## The window (row 2303)

`--window-days N` (a whole number from 1 to 30, refused otherwise before any read) sets the window of ONE run; without it the window is 7 days, so the bifrost pass is unchanged. `tools/pr_merged_cron.sh` gives the clark pass `--window-days "$CLARK_WINDOW_DAYS"` (default 3, set with the variable `PR_MERGED_CLARK_WINDOW_DAYS` in the cron environment), because the 7 day clark read was cut every run. The page cap (24) is not raised and a cut read is still NOT CHECKED with nothing written.

### merged_since (ticket 2305)
The clark read (any `--repo` other than `insyncalan/bifrost-2.0`) also sends `merged_since` (ISO `YYYY-MM-DDTHH:MM:SSZ`, now minus the window) besides `since`; a Dum-E with the matching patch keeps only rows with `merged_at >= merged_since` before its cut, so a bulk touch of old closed PRs no longer hides the merged ones. The bifrost read sends no `merged_since`. A Dum-E that ignores it behaves as before: a cut read stays NOT CHECKED, rc 2, nothing written. Membership in the file is by `merged_at`, never by update time.

## What one run does

1. Feeder: ONE Dum-E read. A read that is refused, failed, cut (`result_rows_cut` not exactly false), or whose `count` is not the number of entries is `NOT CHECKED`, exit 2, nothing written. The reply is accepted only with `complete` exactly true. `complete` false is `NOT CHECKED: the closed PR list is not complete (complete False)`, with no other route; any other `complete` value is `NOT CHECKED` too. Fact for the mover chain: the real closed reply says `complete` false, so it writes nothing until Dum-E returns `complete` true. When present in the reply, `pages` must be exactly 1 and `rows_shown` must equal the entries read, else `NOT CHECKED`; an entry whose `state` is not exactly `closed` is dropped and named. `fields_trimmed` or `truncated_bodies` true is not refused: the required keys are checked per entry and `body` is not written. An all-dropped window (entries existed but every one was dropped) is `NOT CHECKED` too (the old file is kept); an empty file is written only when the source had no PR in the window.
2. Entries merged within 3 days (`WINDOW_DAYS`) are kept; an entry missing or with a non-text title, merged_at, merge_commit_sha, head_sha (40 lowercase hex) or base_ref, with a base_ref other than `main`, with a body or head_ref that is not text, or with a malformed value (non-integer number, merged_at in the future, repeated number), is dropped and named in the run line with the dropped count.
3. The file is one JSON object: `written_at` (integer seconds), `window_from` (integer seconds) and `prs`. It is written through a unique temp file (O_CREAT, O_EXCL, O_NOFOLLOW, O_NONBLOCK, 0600), fsync, then renamed. A symlink, folder or FIFO at the target or temp is `NOT CHECKED` exit 2 without hanging. A regular temp older than 10 minutes (a killed run) is removed and never blocks.
4. Age check: `written_at` inside the file (never file mtime). Missing, not an integer, a bool, in the future or older than 2 hours (7200 s) is `NOT CHECKED`, rc 2, and neither the linker nor the mover is started (the log says `link=skipped mover=skipped`).
5. The linker runs as `pr_link_merged.py --prs LIST` and gets `--apply` only when `apply-link` is a regular, non-empty file; `merged_gh_state.py --kv --prs LIST` runs next and gets `--apply` only when `apply-gstate` is; the mover then runs as `merged_to_5.py --kv --prs LIST` and gets `--apply` only when `apply-move` is. A folder, a symlink, an empty file or no file is dry. Both run only on a fresh list; the mover runs even if the linker failed. A tool that is not there prints one `NOT CHECKED` line and the log says `link=absent`, `gstate=absent` or `mover=absent`, rc 2; the others still run. A gh_state step that returns not 0 makes the wrapper rc 2.

   Cap (row 2253): `merged_gh_state.py` reads Dum-E at most `--max-rows` times (default 10) and at most `--max-seconds` seconds in all (default 600) per run. The wrapper passes neither, so the defaults apply. Why: one read can take 120 s, and a first run after go-live may face many stage 2 rows. A row over the cap is printed `NOT CHECKED ... (cap: ...)`, nothing is written for it, and the step ends rc 2; a later run reads it (a row whose gh_state and checks are already written is not read again). A run that ends rc 2 only because of the cap is expected until the backlog is read.
6. One line per run is appended to `cron.log`: `<UTC time> mode=<dry|apply> mover_mode=<dry|apply> feed=<rc> fresh=<rc> link=<rc|skipped|absent> mover=<rc|skipped|absent> gstate=<rc|skipped|absent> rc=<rc>` (`mode` is the linker's; `gstate` is the row 2253 field, the other fields keep their names and order).

   The wrapper masks a failed feed by design: when the feeder exits 2 but the old list's `written_at` is under 2 hours old, the age check passes, the linker runs on the old list and the run's rc is 0. The line then ends with `note=feed-failed-old-list-kept-under-2h` (feed=2 fresh=0). A failed feed is hidden from the exit code for up to 2 hours; read `cron.log` for the note. After 2 hours the age check fails and rc is 2.

## Files (default state dir `$HOME/wo/state/bifrost-ticks-main`)

- `pr-merged/merged.json` the list
- `pr-merged/apply-link`, `pr-merged/apply-gstate` and `pr-merged/apply-move` the three live flag files: create with content to turn that step live, remove to go dry
- `pr-merged/cron.log` one line per run

Environment overrides: `PR_MERGED_STATE`, `PR_MERGED_CHECKOUT`, `PR_MERGED_PYTHON`, `PR_MERGED_FEEDER`, `PR_MERGED_FRESH`, `PR_MERGED_TOOL` (the linker), `PR_MERGED_MOVER`, `PR_MERGED_GSTATE` (the gh_state writer).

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
