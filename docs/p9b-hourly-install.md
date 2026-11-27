# P9b S7: install the hourly shadow script on the tower (Jarvis)
Shadow only: Keeper stays on, the board is never written, this script writes its own files. Script: `engine/bifrost/hourly.py` (this repo, merged). Nothing below has been run on a real box (NOT CHECKED).

1. Token (Alan's to create, Wanda/Jarvis to place): a read-only fine-grained token for insyncalan/clark and insyncalan/clark-plan (Contents, Pull requests, Issues: read) plus Projects: read. Put it in `/home/<tower user>/.config/bifrost/env` as one line `BIFROST_GH_TOKEN=...`, `chmod 600`. Never in git, never in a log.
2. Checkout: `git clone https://github.com/insyncalan/bifrost-2.0 ~/bifrost-2.0` (or `git -C ~/bifrost-2.0 pull`), then `mkdir -p ~/bifrost-shadow`.
3. Dry check (one run by hand, reads only):
   `cd ~/bifrost-2.0/engine && set -a && . ~/.config/bifrost/env && set +a && python3 -m bifrost.hourly --ledger ~/bifrost-shadow/ledger.db --drift-log ~/bifrost-shadow/drift.jsonl --shadow ~/bifrost-shadow/shadow.jsonl --state ~/bifrost-shadow/state.json; echo exit $?`
   Expect `exit 0`; `drift.jsonl` lines starting `NOT CHECKED` mean that read failed (token scope, rate limit, board query): read them before the cron.
4. Cron (hourly, one run at a time, output kept):
   `7 * * * * cd ~/bifrost-2.0/engine && set -a && . ~/.config/bifrost/env && set +a && flock -n ~/bifrost-shadow/lock python3 -m bifrost.hourly --ledger ~/bifrost-shadow/ledger.db --drift-log ~/bifrost-shadow/drift.jsonl --shadow ~/bifrost-shadow/shadow.jsonl --state ~/bifrost-shadow/state.json >> ~/bifrost-shadow/run.log 2>&1`
5. After an outage of the box or the token: run step 3 once more with `--after-outage` (reads GitHub from the beginning, drops saved ETags).
6. Daily count: `drift_job.daily_count(lines, "YYYY-MM-DD")` over `drift.jsonl` (diffs, unexplained, not checked). 7 days with 0 unexplained diffs is the P9b done line; the Keeper cron removal is Jarvis's after that.
Limits: the token goes in the header of every call, to api.github.com only (urllib may resend it on a redirect: GitHub's API does not redirect off its own host, not checked); the board and the open-PR list are read in full or NOT CHECKED (cap 5000 cards / 50 pages); the Events read covers 300 events per repo and an hour with more is NOT CHECKED; the REST board failover reads a field shape from the API docs, not from a real answer; the GraphQL query is not run against project #3 yet; the shadow file lists orders, nothing applies them.
