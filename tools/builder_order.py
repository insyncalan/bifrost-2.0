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
    return True      # row 2165: the tick counts only an exact True (or {"ok": True}) as sent


def order_text(ticket, owner, title, branch, repo, sha8, limit=900):
    """the approved line; a title too long for `limit` characters is cut (with ...) so the ticket link and the build line are never cut by the send"""
    def build(t):
        return ("Jarvis (pickup): row %s '%s' is yours at stage 2 Build. Branch %s in %s exists at %s. Ticket: https://github.com/insyncalan/clark-plan/issues/%s. "
                "Build now: commit on the branch, open the PR 'Row %s: ...' citing the row and Built by: %s, run ci_scan first, then tell Jarvis the PR number."
                % (ticket, t, branch, repo, sha8, ticket, ticket, owner))
    t = " ".join(str(title).split())
    text = build(t)
    over = len(text) - limit
    if over > 0:
        t = t[:max(0, len(t) - over - 3)].rstrip() + "..."
        text = build(t)
    return text
