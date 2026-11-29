---
name: bundle-courier-push
description: Hand a finished branch from a builder box to the tower as a git bundle, so the tower can push it. Use when a branch exists only on a builder box and cannot be pushed from there.
---

# Bundle courier push

Use it when the builder box cannot push and the tower must.

1. Work on a named branch, never a detached head. `git rev-parse --abbrev-ref HEAD` must print the branch name.
2. Make sure the branch is one ordinary commit (or the commits the row needs) on top of the current main: `git fetch origin main`, merge main in if it moved (no rebase of shared history, no force push).
3. Run the repo scan on the exact range and require "clean": `python3 tools/ci_scan.py --repo . --base origin/main --head HEAD`.
4. Name the branch in the bundle: `git bundle create <name>.bundle origin/main..<branch>`. A bundle made from a bare `HEAD` or without a branch name cannot be fetched by name and is refused.
5. Check it: `git bundle verify <name>.bundle`.
6. Copy it to the two places the team reads: `~/wo/state/` and the builder's own folder under `~/dev.env/comms/<builder>/`.
7. Send one line to the head: branch name, full head sha, the main sha it was cut on, `md5sum` of the bundle, and what the diff touches. Use `cd ~/wo && ~/wo-venv/bin/python wo.py say <head> "..."` (or `wo.py reply <WO-id>` when answering an order).
8. If main moves before the push, say so: the head decides whether a new bundle is needed. Do not guess.

Done when: the head confirms the push, or says the bundle is not on the tower (then check steps 4 and 6 first).
