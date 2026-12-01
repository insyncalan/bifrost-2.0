# The cut runner: install and operate (row 1890, piece A)

`tools/cut_run.py` runs the release cut (`engine/tower/daily_cut.py`) once per start and turns its text into the cut file that `tools/release_tick.py --kv --cut` reads. The cut STARTS at 00:00 and 12:00 Dubai (UTC+4), which is 20:00 and 08:00 UTC. The start time is the only thing the schedule fixes: a run takes as long as it takes, and a slow run never overlaps the next because of the lock.

## Step 1: check the tower timezone

The timezone of the tower is NOT CHECKED. Run `date +%Z; date` on the tower first. On a UTC tower the line below is right. If the tower runs another timezone, change only the two hours (Dubai is UTC+4: 00:00 Dubai is 20:00 UTC, 12:00 Dubai is 08:00 UTC) or set `CRON_TZ=Asia/Dubai` above the line and use `0 0,12`.

## Step 2: the one cron line

    0 8,20 * * * flock -n <STATE>/cut.cron.lock <REPO>/tools/cut_run.py --min 1 >> <LOGS>/cut.out 2>&1

Exactly 1 cut line may run. The release owner chooses which release procedure document is the one (`docs/design-v2.0.md:202`). Before this line goes in, check the tower crontab (`crontab -l`) and remove any older cut line. Two lines would cut twice a start (the Dum-E key stops a second tag of the same commit and version, not a second version).

`<STATE>` is the folder daily_cut already uses (`~/wo/state` by default); `<REPO>` is the checkout of this repo; `<LOGS>` is any folder the cron user can write.

## Files in `<STATE>` the owner sets

- `cut.apply` (any content): present = the runner runs with `--apply` (creates branch `release-v<ver>` and tag `v<ver>-rc<n>`, only when the Dum-E switch `daily_cut` is on). Absent = dry: nothing is created. Remove the file to go back to dry.
- `cut.version` (one line `X.Y.Z`): present = the runner passes `--version X.Y.Z`. Absent = daily_cut takes the newest published v1.3.x patch plus 1. Which line is right is NOT CHECKED.
- `cut.json`: written by the runner (`--out` moves it): `{tag, ubuntu, macos, published, actor, when}`. Read by `tools/release_tick.py --kv --cut <STATE>/cut.json`.

## What it writes and what it never does

- The gates: the runner reads the runs of branch `release-v<ver>` with the Dum-E READ op `run.list`. A workflow whose name holds `ubuntu` is the Ubuntu gate, one that holds `macos` is the macOS run (`--ubuntu-workflow` and `--macos-workflow` name them exactly). Ubuntu not read or not finished = None (NOT CHECKED); macOS not read or not finished = "not run". The real workflow names are NOT CHECKED.
- A cut text with NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY writes no cut file (an older file is left as it is) and sends one message a day through the notifier. A cut with no user-visible item is a skip: no file, no message.
- It never publishes, signs or tags by itself and never calls GitHub directly.

## Reading a run

The last line of `<LOGS>/cut.out` is the `DAILY CUT` text; the line before it is `CUT RUN dry|apply: ... state=... cut_file=... alert=...`. The first scheduled start on the tower is NOT CHECKABLE here (tower only).
