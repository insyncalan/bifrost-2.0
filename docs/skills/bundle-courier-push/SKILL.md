---
name: bundle-courier-push
description: Hand a finished branch from a builder box to the tower as a git bundle, so the tower can push it. Use when a branch exists only on a builder box and cannot be pushed from there.
---

# Bundle courier push

Use it when the builder box cannot push and the tower must. Where a step comes from is in brackets.

1. Work on a named branch, never a detached head. `git rev-parse --abbrev-ref HEAD` must print the branch name.
2. Make sure the branch sits on the current main: `git fetch origin main`, merge main in if it moved, with `git merge -m "Merge main into <what>"`, no names in the message (RULES 7). No force push.
3. Run the repo scan on the exact range and require "clean": `python3 tools/ci_scan.py --repo . --base origin/main --head HEAD`.
4. Name the branch in the bundle: `git bundle create <name>.bundle origin/main..<branch>`. A bundle from a bare `HEAD` has no branch name to fetch by.
5. Check it: `git bundle verify <name>.bundle`.
6. Copy it under `~/wo/state/` (the push op reads `--bundle PATH-UNDER-~/wo/state`, `dume --help`, `dume branch push`) and into the builder's own comms folder.
7. Tell the head in one line: branch, full 40-character head sha, the main sha it was cut on, `md5sum` of the bundle, what the diff touches. Send it with `cd ~/wo && ~/wo-venv/bin/python wo.py say "<text>" --to jarvis`, or answer an order with `wo.py reply <WO-id> "<text>"` (syntax: `wo.py --help`; POLICY "Replying").
8. If main moves before the push, say so; the head decides whether a new bundle is needed.
9. Cut the FULL bundle against main: `git bundle create <name>.bundle <branch> ^origin/main`, never a partial or incremental one (Wanda 29-11).
10. Check the md5 of the bundle: `md5sum <name>.bundle` at the source before the copy and at the Mac hop and again on the copy under `~/wo/state/` (the tower); the md5s must match, and the md5 goes in the one line to Jarvis (Wanda 29-11).

The push itself is the head's or Wanda's: `dume branch push REPO BRANCH --bundle PATH --head FULL40SHA --by jarvis|wanda --reason T` (`dume --help`). Done when the head confirms the push.
