# Release exec: install and operate (rows NEW-N10a dry, NEW-N10b live part)

`tools/release_exec.py` consumes `STATE/release-send.jsonl` (written by `tools/release_tick.py` in apply mode). It plans the release steps of each publish request and does only READ steps. Without the live part below it has no write and publishes nothing.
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
Step 6, the publish, and any signing: a published release cannot be taken back quietly and the signing key stays off the box. The live part below adds the tag and draft writes; publish stays by hand.

## State folder
| File | What |
| --- | --- |
| `release-send.jsonl` | the publish requests, filings and alerts; written by `release_tick.py` in apply mode; read here |
| `cut.json` | written by `tools/cut_run.py`; read here |
| `release-exec-log.jsonl` | one json line `{ts, tag, step, name, result, detail}` per step that ran; written here |
| `release-exec-dry/<ts>.json` | one record `{"when", "exit": 0, "clean": true}` per dry run that ended exit 0 and planned at least one step (fail, not checked and bad lines all 0); written here, atomically, by every such dry run (cron included; also an `--apply` run that stayed dry because the apply file is absent or the kill switch is set); not by a live run, not by a run with no send file; the file name is the 10-digit time |
| `release-exec.lock`, `release-exec.cron.lock` | the tool's and the cron `flock` locks |

## Install (by hand; the tool installs nothing)
    python3 tools/release_exec.py --print-cron --state-dir STATE --repo-dir CHECKOUT --python PYTHON
It prints a `mkdir -p LOGS` comment (run it once by hand) and the line:
    25 * * * * flock -n STATE/release-exec.cron.lock timeout -k 10 900 PYTHON CHECKOUT/tools/release_exec.py --state-dir STATE --repo-dir CHECKOUT >> LOGS/release-exec.out 2>&1 || echo "NOT CHECKED: release-exec did not run or did not finish (lock held, timeout or error)" >> LOGS/release-exec.out
Minute 25 is after the release tick at minute 20. The line never carries `--apply`, `--requester` or a go file. The Dum-E requester `release_exec` needs an allow rule for `release.list`; until it has one step 3 is `not checked`.
## Exit codes
0 = every step ok or held (also a held lock or no send file); 1 = REFUSED before anything ran (`--state-dir` not a folder, an unknown flag, a bad state file); 2 = any fail, any NOT CHECKED, any bad line in the send file, or a step log that cannot be written (no later step runs).
## NOT CHECKED
Whether `release.list` shows a draft; the exact Dum-E op ids and the allow rule for the requester `release_exec`; the tower python, crontab and timezone; the final tag sha.

## Live part (row NEW-N10b)
Every switch ships off. `--apply --requester ID` does nothing live unless ALL of these hold: the file `STATE/release-exec.apply` exists, the file `STATE/release-exec.off` does not exist and the env `BIFROST_RELEASE_EXEC_OFF=1` is not set (the kill switch is read first and wins) and the 3 newest records in `STATE/release-exec-dry/` are clean. Otherwise the run prints `release-exec: apply file absent, dry` or `release-exec: kill switch set, dry` and behaves as a dry run (0 writes). `--apply` without `--requester` prints `NOT CHECKED: --apply needs --requester`, exit 2, nothing read. With the apply file present but fewer than 3 clean records the run prints `NOT CHECKED: release-exec live refused, N of 3 clean dry runs kept`, exit 2, nothing written. A person sets every switch; the tool never creates or removes one.
| Switch | Who sets it |
| --- | --- |
| `STATE/release-exec.apply` | the release owner, by hand, after 3 clean dry runs (see "Dry-run records" below) |
| `STATE/release-exec.off` or `BIFROST_RELEASE_EXEC_OFF=1` | anyone, to stop at once |
| `--requester ID` | the person who runs it; the Dum-E requester, its allow rule for `git.ref.create`, `create_draft`, `delete_draft`, `assets` and its `dume-switch.json` entry are an owner step (NOT CHECKED) |
| `STATE/release-exec.<tag>.go` | the release owner, one line `<tag> <sha40>`; it must equal the tag and the sha of `STATE/last_cut.json` (`{"sha", "version"}` written by the cut) |
Write steps, in order, per tag whose steps 1 to 3 were ok: 7 `tag` (`git.ref.create` of `refs/tags/<tag>` at the sha of `last_cut.json`, never a branch read), 8 `draft` (one `create_draft`, a full release titled with the tag; the draft is read first through `check_release_assets.py --draft`), 9 `assets` (the read and the check; not in the run that wrote the draft), 10 `publish` (always refused). The first step that is fail, not checked or held stops the tag. Each write has an `intent` line before the call and a `result` line after it in `release-exec-log.jsonl`; an `intent` with no `result` is `NOT CHECKED: <step> of <tag> may have landed, read first`. `release-exec.json` keeps `{"<tag>:<step>": {"at", "ref"}}` of the writes that landed; a step in it is `done earlier`. A tag write that did not come back `done` or `noop` is not written again until a person has read the tag and added `"<tag>:tag"` to that file.
## Steps by hand
- publish: `REFUSED: no publish op exists; the release owner publishes by hand`, then `by hand: the release owner reads the draft check, then publishes draft <id> of <tag>`. No publish op exists (a new op row is needed) and a go file does not unlock it: a published release cannot be taken back quietly.
- signing: the signing key stays the owner's and off the box; the tool only reads that the signature is attached, through `check_release_assets.py`.
- macOS zip: built by CI on the tag push; the tool never attaches it (a missing zip is `fail` in step 9 and is read again the next run).
## Rollback
To stop: remove the apply file. A draft this tool made is removed with `--apply --requester ID --delete-draft TAG` (needs the go file and the draft id in `release-exec.json`; never a published release, never a draft the tool did not make). A published release is not rolled back by this tool.

## Dry-run records
The live gate reads the 3 newest `.json` names in `STATE/release-exec-dry/` (sorted by name, newest last); all 3 must be clean, else NOT CHECKED. A record is not clean, and the count stops there, when: the file name is not the 10-digit `when`; it is a symlink or not a regular file; it is over 64 KB; it is not a JSON object; `clean` is other than true; `exit` is not the int 0; the time is in the future; it is older than 72 h; the name is a duplicate; or the folder is a symlink (count 0). Fewer than 3 files counts as fewer than 3 clean.

Records expire after 72 hours by design (approved 17:55): a live run writes none, so after the 3 clean dry records are older than that the gate refuses again with `0 of 3`, and the operator re-earns them with plain dry runs (no `--apply`; a run asked to apply that stays dry because of the kill switch or a missing `release-exec.apply` writes no record).
