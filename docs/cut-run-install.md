# The cut runner: install and operate (row 1890, piece A)

`tools/cut_run.py` runs the release cut (`engine/tower/daily_cut.py`) once per start and turns its text into the cut file that `tools/release_tick.py --kv --cut` reads. The cut STARTS at 00:00 and 12:00 Dubai, which is 20:00 and 08:00 UTC. The start time is the only thing the schedule fixes: a run takes as long as it takes, and a slow run never overlaps the next because of the lock.

## Step 1: check the tower timezone

The schedule is 00:00 and 12:00 Asia/Dubai (no daylight saving), which is 20:00 and 08:00 UTC. The cron line below states the hours in UTC (`8,20`) and is right ONLY when the tower clock is UTC. Check on the tower, with the shell's own TZ variable removed:

    env -u TZ date +%z

`+0000` means the tower is UTC and the line is right. Any other answer (NOT CHECKED here): change only the two hours to the tower's local time for 08:00 and 20:00 UTC. `CRON_TZ=Asia/Dubai` is not used: it is not documented for the cron of this tower (Debian/Ubuntu cron 3.0pl1) and was not shown to work, so the line does not depend on it.

## Step 2: the one cron line

    0 8,20 * * * python3 <REPO>/tools/cut_run.py --min 1 >> <LOGS>/cut.out 2>&1

The line has NO `flock`: `cut_run.py` takes a non-blocking lock on `<STATE>/daily_cut.lock` itself (`daily_cut.py` takes none), and a second `flock` on the same file would always find it held, so no cut would ever run. A failed cut alert (any status other than sent or duplicate, or an error) prints `alert=failed (...) (will retry)` and leaves the file `<STATE>/cutpending.<slot>.<cause>` (the reason text; the cause is a hash of it, so each cause has its own key): every later start (after it took the lock) and every `--check-slot` sends it again, with its own ticket and key per slot and cause, until a send works; then the marker `cutfail-<cause>.<slot>` is written and the pending file removed, so it is sent once only. A failed slot message (held, never started, killed) is sent again the same way by the next start or check. A second start while one holds the lock prints `CUT RUN held`, sends one message for that slot (marker `<STATE>/held.<slot>`) and exits 0 without reading the gates. The name `daily_cut.lock` of any older tower line is NOT CHECKED (tower only). `python3 tools/cut_run.py --print-cron` prints this same line with the real paths. `python3` is explicit, so a lost mode bit on the file cannot stop it; the file is also mode 100755 in git.

## Do not install both

The tower's existing cron already cuts through `daily_cut.py`. Install the line above ONLY after the `daily_cut.py` cron entry is removed. Check with:

    crontab -l | grep -E 'daily_cut|cut_run'

Exactly 1 cut line may run (one of the two): the two must never both be active. The release owner chooses which release procedure document is the one (`docs/design-v2.0.md:202`). Two lines would cut twice a start (the Dum-E key stops a second tag of the same commit and version, not a second version).

`<STATE>` is the folder daily_cut already uses (`~/wo/state` by default); `<REPO>` is the checkout of this repo; `<LOGS>` is any folder the cron user can write.

## Step 3: the slot check line (a never-started slot alerts)

Ten minutes after each start a second line checks that the slot started. It takes no lock and no `flock`:

    10 8,20 * * * python3 <REPO>/tools/cut_run.py --check-slot >> <LOGS>/cut.out 2>&1

`python3 tools/cut_run.py --print-check-cron` prints it. A run writes `<STATE>/started.<slot>` when it starts (slot = Dubai date and `-00` or `-12`) and `<STATE>/done.<slot>` when it reaches its end (any outcome, also a failed cut that was alerted; the cut file may be anywhere, `--out` included); a start that finds the lock held writes `held.<slot>` and sends its own message (own ticket and key, never the day's one "did not make a cut" message, so a real failure later the same day is still sent). The check finds none of `done.<slot>`, `held.<slot>`, a `started.<slot>` or a cut file whose `when` is in the slot (`--check-slot --out FILE` reads that file): one message `never started` for that slot (marker `missed.<slot>`, no second message for the same slot). A `started.<slot>` with no `done.<slot>` and no cut file `when` in that slot, while no run holds `daily_cut.lock` (the check tries the lock for a moment; a live run holds it, a killed run does not), is a killed run: one message `started but never finished` (marker `killed.<slot>`; a failed send is sent again by every later check). This covers a run that died before it wrote any cut file. A failed send leaves `missed-failed.<slot>` and no marker: every later check sends every such message again (all earlier slots) until a send works, then clears that file; one already sent is not sent twice.

## Files in `<STATE>` the owner sets

- `cut.apply` (any content): present = the runner runs with `--apply` (creates branch `release-v<ver>` and tag `v<ver>-rc<n>`, only when the Dum-E switch `daily_cut` is on). Absent = dry: nothing is created. Remove the file to go back to dry.
- `cut.version` (one line `X.Y.Z`): present = the runner passes `--version X.Y.Z`. Absent = daily_cut takes the newest published v1.3.x patch plus 1. Which line is right is NOT CHECKED.
- `cut.json`: written by the runner (`--out` moves it): `{tag, ubuntu, macos, published, actor, when}`. Read by `tools/release_tick.py --kv --cut <STATE>/cut.json`.

## What it writes and what it never does

- Dry (no `cut.apply`): nothing is written, no `cut.json`; the cut JSON is printed after a `WOULD WRITE <file>` mark. With `cut.apply` the file is written atomically (temporary file, then rename).
- The gates: the runner reads the runs of branch `release-v<ver>` with the Dum-E READ op `run.list`. The runs are matched to the cut: only a run whose `head_sha` starts with the commit the cut text names (`... on <sha>`) counts; a newer run of another commit, a run with no `head_sha` or a cut text with no commit is never a pass (not final, NOT CHECKED, the wait goes on, then NOT DONE). Once the Ubuntu gate has been proved on a run, a later failed read or a macOS wait never drops that pass: only the macOS side keeps waiting and is recorded "not run" when the wait ends. The Ubuntu gate is the workflow named exactly `Tests` (checked against `engine/tower/daily_cut.py`, which calls a head green on its `Tests` and `Scan` runs; `--ubuntu-workflow` overrides): the newest run of THAT workflow counts, a green run of any other workflow (`Scan`, lint) never does. No macOS workflow is named in the repo, so macOS is "not run" until `--macos-workflow` names one (add the flag to the cron line when the tower has one). The runner reads them again every `--poll` seconds (default 300) up to `--wait` seconds (default 5400) while a gate is queued, in progress or not read. A `Tests` run on a `release-*` branch also holds a macOS job, so the run stays queued or in progress while that job waits. The runner therefore reads the jobs of the newest `Tests` run through the Dum-E READ op `run.jobs` (target = the run id, payload `{}`, reply `{run, jobs: [{id, name, status, conclusion, ...}]}`; read in `dume_consumer.py` `op_run_jobs` and `dume_queue.py` of the tower checkouts, NOT CHECKED against the live tower, and the allow rule of the `daily_cut` requester for `run.jobs` is NOT CHECKED). The Ubuntu gate is decided from the jobs whose name starts with `ubuntu`: one completed with a conclusion other than success, skipped or neutral (failure, cancelled, timed_out, action_required) = fail; one still going = not final; otherwise at least ONE completed success = pass. A job `skipped` or `neutral` did not run by design and is left out: the jobs `named`, `py39-compile` and `manifest` of `.github/workflows/tests.yml` only run on a pull request (`if: ${{ github.event_name == 'pull_request' }}` at lines 315 and 363, and `pull_request || merge_group` at line 385), so a green dispatch run skips them. All Ubuntu jobs skipped = not final ("no ubuntu job ran"): NOT DONE, never fail. Jobs not read, an empty list, or a partial list (a job still going, or fewer jobs than the reply's `total_count`; when the reply has no `total_count` and the run is not completed, every shard `i/N` of EACH matrix group (the job name without the `i/N` part, same N) must be listed, any missing shard = not final and nothing is written; how GitHub lists part of a matrix of a running run is NOT CHECKED) = not final (NOT CHECKED: jobs not read): the wait goes on until `--wait`, then NOT DONE, exit 2. The run-level conclusion is used ONLY when the run has no id at all. The jobs whose name starts with `macos` are left out of that decision: success = pass, failure = fail, queued, running, skipped or absent = "not run" (never waits, never blocks), and a macOS-only failure never turns the Ubuntu gate to fail. Ubuntu still not final then: NOT DONE, no cut file, one message, exit 2. macOS never blocks: still queued or running when the wait ends, or no run found, is recorded "not run" (the cut file is still written; release_tick files it). The macOS workflow name on the tower is NOT CHECKED.
- A cut text with NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY writes no cut file (an older file is left as it is) and sends one message through the notifier (sent again by every later start or check until it is sent, once only). A cut with no user-visible item is a skip: with `cut.apply` the file `{skipped: true, published, actor, when}` is written (atomically), no message.
- It never publishes, signs or tags by itself and never calls GitHub directly.

## Reading a run

The last line of `<LOGS>/cut.out` is the `DAILY CUT` text; the line before it is `CUT RUN dry|apply: ... state=... cut_file=... alert=...`. The first scheduled start on the tower is NOT CHECKABLE here (tower only).
