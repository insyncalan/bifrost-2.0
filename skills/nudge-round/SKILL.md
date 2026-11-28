---
name: nudge-round
description: Run one team nudge round: one short message per lead. Use on the nudge schedule or when the Head asks.
---
Say command (the only one): `cd ~/wo && ~/wo-venv/bin/python wo.py say "<text>" --to <lead>`.
Nudge log: `~/wo/state/loops/nudge.log` (one line per round: time, lead, sent or skipped).
1. Collect open PRs (`gh pr list --state open`) and PRs merged since the last round.
2. For each lead, read their last report and their open PRs (team-check = this read, nothing else; no helper is spawned for it).
3. Per lead, send one message under 300 characters: active task, a status ask, the next open row of `plan-v2.0.md` that has no PR yet.
4. A lead with no open plan row gets no message; log "skipped, no open row" instead.
5. Log the round in the nudge log. 3 rounds with no reply from a lead: report once (see loop-stop-conditions.md).
6. A command that errored is "not checked".
