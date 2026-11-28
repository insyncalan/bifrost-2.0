---
name: courier-bundle-push
description: Carry a git bundle from a builder box to the tower, verify it, push it and open a DRAFT PR. Tower lead only; builders never run this. Use when a builder finished work as a bundle.
---
Who runs it: the tower lead only. A builder session never pushes and may be denied `git push` and `gh pr create`; a builder hands over a bundle and stops.
Needs: `BOX_KEY` = the key file path the tower lead keeps for the builder boxes (a path only, never a key value; the path is the tower lead's to set, it is not written in this file).
1. Copy the bundle: `scp -i "$BOX_KEY" -o IdentitiesOnly=yes -o ConnectTimeout=10 -o BatchMode=yes <box>:<bundle> <local dir>`. Compare `md5sum` with the md5 the builder sent; a mismatch stops here.
2. Verify it: `git bundle verify <bundle>`. Stop if it fails; report "not checked" if the command errored.
3. Check the bundle head is a fast-forward of the remote branch (`git merge-base --is-ancestor <remote-head> <full-sha>`), count the new commits (`git rev-list --count <remote-head>..<full-sha>`), and check every new commit's author and committer: `git log --format='%an <%ae> | %cn <%ce>' <remote-head>..<full-sha>` must show only the house identity (clark, noreply address). Then run the scan on the bundle's change: `python3 tools/ci_scan.py --repo <clone> --base <remote-head> --head <full-sha>` (exit 0 clean; 1 refused or 2 could not scan = stop). Grep the diff, the commit messages and the branch name for person names (the scan has no name list: `git diff <remote-head>..<full-sha> | grep -i -E '<house names>'` and the same on `git log` messages); any hit stops here.
4. Push with a full-sha refspec: `git push origin <full-sha>:refs/heads/<branch>`. Never force push.
5. Open a DRAFT PR (`gh pr create --draft`). The body ends once with the Claude Code line from the attribution reminder.
6. Report branch, full sha and PR number. If any step errored, say "not checked" and stop.
