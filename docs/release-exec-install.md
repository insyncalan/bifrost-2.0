# Release exec (dry): install and operate (row NEW-N10a)

`tools/release_exec.py` consumes `STATE/release-send.jsonl` (written by `tools/release_tick.py` in apply mode). It plans the release steps of each publish request and does only READ steps. It has no write flag and publishes nothing.
## What one run does
1. Takes the lock `release-exec.lock` in `--state-dir` (must exist). A held lock: `release-exec busy: another run holds the lock, nothing done`, exit 0, no file read.
2. Reads `release-send.jsonl` (no file: `release-exec: no send file, nothing to do`, exit 0) and, when it holds a publish request, `cut.json`. A file that cannot be trusted gives ONE line `NOT CHECKED: <name> <reason>`, exit 2.
3. For each distinct publish tag, in file order, runs the six steps below, one step per call. The first step that is not ok stops that tag (its later steps print `skipped`); the next tag still runs.
4. Prints one line per step, `release-exec <tag> step <n> <name> <ok|fail|not checked|held|skipped>`, appends one json line to `release-exec-log.jsonl` for every step that ran (a skipped step did not run: no line), prints each alert line as `release-exec alert <reason>: <text>` (never sent), then `release-exec run requests=N steps=N ok=N fail=N not_checked=N held=N bad=N mode=dry`.

## The six steps
| n | name | reads | ok when |
| --- | --- | --- | --- |
| 1 | `request` | the send line | the publish line is well formed |
| 2 | `cut` | `cut.json` | its tag is the request tag, `ubuntu` is `pass`, `published` is not true |
| 3 | `release` | Dum-E READ `release.list` (one call; must report `complete` true, else `not checked`) | no release yet, or a draft; a published release is `fail` (`already published`); two releases for one tag is `not checked` |
| 4 | `assets` | `check_release_assets.py --draft TAG` (one call) | only when step 3 saw a draft: exit 0 ok, 1 fail, anything else not checked |
| 5 | `macos` | `cut.json` and the filing lines | `macos` is `pass`, or a `filing` line for the tag exists (macOS never blocks); else `fail` |
| 6 | `publish` | nothing | never: always `held for the release owner (row NEW-N10b)` |
A fact that was not read is `not checked`, never `ok`.

## Which step stays by hand
Step 6, the publish, and any signing: a published release cannot be taken back quietly and the signing key stays off the box. Row NEW-N10b adds the write steps.

## State folder
| File | What |
| --- | --- |
| `release-send.jsonl` | the publish requests, filings and alerts; written by `release_tick.py` in apply mode; read here |
| `cut.json` | written by `tools/cut_run.py`; read here |
| `release-exec-log.jsonl` | one json line `{ts, tag, step, name, result, detail}` per step that ran; written here |
| `release-exec.lock`, `release-exec.cron.lock` | the tool's and the cron `flock` locks |

## Install (by hand; the tool installs nothing)
    python3 tools/release_exec.py --print-cron --state-dir STATE --repo-dir CHECKOUT --python PYTHON
It prints a `mkdir -p LOGS` comment (run it once by hand) and the line:
    25 * * * * flock -n STATE/release-exec.cron.lock PYTHON CHECKOUT/tools/release_exec.py --state-dir STATE --repo-dir CHECKOUT >> LOGS/release-exec.out 2>&1
Minute 25 is after the release tick at minute 20. The line never carries a write flag. The Dum-E requester `release_exec` needs an allow rule for `release.list`; until it has one step 3 is `not checked`.
## Exit codes
0 = every step ok or held (also a held lock or no send file); 1 = REFUSED before anything ran (`--state-dir` not a folder, an unknown flag such as `--apply`); 2 = any fail, any NOT CHECKED, any bad line in the send file, or a step log that cannot be written (no later step runs).
## NOT CHECKED
Whether `release.list` shows a draft; the exact Dum-E op ids and the allow rule for the requester `release_exec`; the tower python, crontab and timezone; the final tag sha.
