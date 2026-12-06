"""builder_order (row 2123): the send call of the builder order that tools/pickup_tick_run.py hands to the claim owner after a move to Build.

    order_text(ticket, owner, title, branch, repo, sha8)   the one line Jarvis approved on clark-plan #2123, word for word
    tower_sender(to, text, key)   sends `text` to the lead `to` through the tower channel; raises on a missing sender program or a non-zero return.

The tick loads it by name (builder_order:tower_sender) only with --apply; tests hand in their own sender and never call this one.
LIMIT: not run against the live tower (NOT CHECKED); the --from word and the program path are those of engine/tower/daily_cut.py."""
import os
import subprocess

WO = os.path.expanduser("~/wo/pipeline/wo.py")


def tower_sender(to, text, key):
    if not os.path.exists(WO):
        raise RuntimeError("sender program missing")
    r = subprocess.run(["python3", WO, "send", "--from", "jarvis", "--lead", str(to).lower(), "--no-gh", text[:900]], cwd=os.path.dirname(WO), capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("send returned %s" % r.returncode)


def order_text(ticket, owner, title, branch, repo, sha8):
    return ("Jarvis (pickup): row %s '%s' is yours at stage 2 Build. Branch %s in %s exists at %s. Ticket: https://github.com/insyncalan/clark-plan/issues/%s. "
            "Build now: commit on the branch, open the PR 'Row %s: ...' citing the row and Built by: %s, run ci_scan first, then tell Jarvis the PR number."
            % (ticket, " ".join(str(title).split()), branch, repo, sha8, ticket, ticket, owner))
