# T19 live probe: raw pr.get on a conflicting PR (27-11 22:1x Dubai)
Command: dume_cli.py pr get 2477 --repo code --by jarvis (Dum-E op pr.get, requester jarvis). Target: insyncalan/clark #2477, which GitHub reads as CONFLICTING / DIRTY (gh pr view, same time).
Result (file t19-probe-2477.json, body text left out): status done, attempts 1, state open, merged false, mergeable false, mergeable_state dirty, head 51ee10bb, base main.
Reading: a conflict shows as mergeable false + mergeable_state dirty in the raw pr.get; no dequeue event exists for it.
Limit: one PR, one read; not a Mergify queue run.
