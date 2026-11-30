"""P5 (row 1826, plan C10 extension): the release wiring. Runs after a release is PUBLISHED (the release-published event) and carries every stage-5 ticket in that tag to Released.
Per ticket in the tag, IN THIS ORDER: (1) the ledger event RELEASE_CHECK_PASSED (a done-check that failed is the same event: the machine picks T32 and the P0 fix ticket),
(2) the board Release field = the tag, then Status "6 Released", (3) the issue close with a comment naming the tag. Only when all of them landed is (ticket, tag) done.
A ticket not in the tag gets RELEASE_CHECK_FAILED (stays 5, listed, taken again at the next tag). Nothing after a failed step is sent for that ticket.
Pure decisions, no clock, no git, no GitHub: the caller gathers the facts and hands in the writer. SHADOW first: unless live is exactly True nothing is written and nothing is marked done.
A fact not gathered (no merge sha, no in-tag result, git unreadable) or a failed write is NOT CHECKED, listed, and taken again next sweep.

published: {"tag", "published": True, "actor", "when"} from the release-published event; rows: [{"ticket", "merge_sha"}] of the tickets to wire (stage 5, or 6 when only board/close are left);
checked: the engine/release/in_tag.check_tag result for the tag, or None; done: {(ticket, tag)} finished (a FAILED one too); moved: {(ticket, tag)} whose ledger event already landed (board and close only, no second event).
write(item) is called only when live is True; item is {"kind": "ledger", "ticket", "item": <the collector release_check item>} | {"kind": "board", "ticket", "field": "release"|"status", "value"} | {"kind": "issue_close", "ticket", "tag", "comment"}.
The ledger id is the collector's release_check:tag:ticket:result, so the same event twice is a duplicate.
-> {"shadow", "writes", "plan": [item], "listed": [ticket], "failed": [(ticket, tag)], "moved": [(ticket, tag)], "done": [(ticket, tag)], "not_checked": [{ticket, why}]}
NOT CHECKED: the live board option ids and the live issue close (the caller's writer)."""
from .board_writer import RELEASE_RE
from .collector import release_items
from .drift import STATUS

RELEASED = STATUS["6"]


class WireError(RuntimeError):
    pass


def wire_release(published, rows, checked, live=False, write=None, done=(), moved=()):
    if live is True and not callable(write):
        raise WireError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "plan": [], "listed": [], "failed": [], "moved": [], "done": [], "not_checked": []}
    tag = published.get("tag") if isinstance(published, dict) else None
    if not isinstance(published, dict) or published.get("published") is not True or not isinstance(tag, str) or not tag:
        rep["not_checked"].append({"ticket": None, "why": "no published release event gathered"})
        return rep
    if not RELEASE_RE.fullmatch(tag):
        rep["not_checked"].append({"ticket": None, "why": "tag %r is not a board Release value" % tag})
        return rep
    if not isinstance(checked, dict):
        rep["not_checked"].extend({"ticket": r.get("ticket"), "why": "the in-tag check was not gathered"} for r in rows)
        return rep
    actor, when = published.get("actor") or "github-actions[bot]", published.get("when")
    if not isinstance(when, str) or not when:
        rep["not_checked"].append({"ticket": None, "why": "the release event has no time"})
        return rep
    items = {(i["payload"]["ticket"]): i for i in release_items(checked, tag, actor, when)}      # reuse: one release_check item per ticket
    released, missing = set(map(str, checked.get("released", ()))), {str(x.get("ticket")) for x in checked.get("not_in_tag", ())}
    skip, landed = set(done), set(moved)
    for r in sorted(rows, key=lambda x: str(x.get("ticket"))):
        t = str(r.get("ticket"))
        sha = r.get("merge_sha")
        if (t, tag) in skip:
            continue
        if not (isinstance(sha, str) and len(sha) == 40):
            rep["not_checked"].append({"ticket": t, "why": "no merge sha"})
            continue
        if t in released:
            steps = [] if (t, tag) in landed else [{"kind": "ledger", "ticket": t, "item": items[t]}]
            steps += [{"kind": "board", "ticket": t, "field": "release", "value": tag}, {"kind": "board", "ticket": t, "field": "status", "value": RELEASED},
                      {"kind": "issue_close", "ticket": t, "tag": tag, "comment": "Released in %s." % tag}]
        elif t in missing:
            steps = [{"kind": "ledger", "ticket": t, "item": items[t]}]
        else:
            rep["not_checked"].append({"ticket": t, "why": "the in-tag check gave no result for this ticket"})
            continue
        rep["plan"].extend(steps)
        if live is not True:
            continue
        ok, in_ledger = True, (t, tag) in landed
        for s in steps:
            try:
                write(s)
                rep["writes"] += 1
            except Exception as e:      # noqa: BLE001  (a failed write is NOT CHECKED, nothing after it is sent)
                rep["not_checked"].append({"ticket": t, "why": "the %s was not written: %s: %s" % (s["kind"], type(e).__name__, e)})
                ok = False
                break
            in_ledger = in_ledger or s["kind"] == "ledger"
        if t in released and in_ledger and not ok:
            rep["moved"].append((t, tag))      # the event landed, board/close did not: the next sweep redrives those only
        if not ok:
            continue
        if t in released:
            rep["done"].append((t, tag))
        else:
            rep["listed"].append(t)
            rep["failed"].append((t, tag))
    if live is not True:
        rep["listed"] = [s["ticket"] for s in rep["plan"] if s["kind"] == "ledger" and s["item"]["payload"]["result"] == "fail"]
    return rep
