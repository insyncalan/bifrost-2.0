"""G13 F4 (row 1826): the release trigger. Decides WHEN release_wire.wire_release runs; it adds no write of its own.
(a) EVENT: a RELEASE_PUBLISHED event (not a draft) with a tag in `events` runs the wire for that tag.
(b) BACKSTOP: no such event, but `newest_tag_fact` ({tag, published: True, actor, when}) names a published tag for which some stage-5 (ticket, tag) is not in `done`: the same run, so a missed webhook still runs.
Pure: no git, no clock, no GitHub. SHADOW unless live is exactly True with a writer (live without one raises release_wire.WireError). Nothing is marked done before every step of the ticket landed (wire_release).
events: dicts with "type" or "kind" "RELEASE_PUBLISHED", "evidence" (the tag), optional "draft", "actor", "when"/"time" (the collector event, or a ledger row).
tickets: {ticket: {"stage": int, "events": [{"kind"|"type", "evidence"}]}}; the rows are the stage-5 tickets; a ticket's merge sha is the evidence of its LAST MERGED event (a 40-hex string; the collector writes it there), else it is NOT CHECKED.
checked_for(tag, rows) -> the in_tag.check_tag result for the tag (the caller runs git); None or an error is NOT CHECKED. done: {(ticket, tag)}; moved: {(ticket, tag)} whose ledger event landed (hand back report["moved"]).
-> the wire_release report plus "trigger": "event" | "backstop" | None and "tag" (None when nothing ran). Several event tags run in time order and their reports are merged.
CALLER (F4 is live only when one does this): a tick/cron line that reads the ledger, gathers events/tickets/newest_tag_fact, and calls release_tick(..., live=True, write=<board/ledger/close writer>), keeping done and moved between calls."""
import re

from . import release_wire

STAGE = 5
_SHA = re.compile(r"[0-9a-f]{40}")
_KEYS = ("writes",)
_LISTS = ("plan", "listed", "failed", "moved", "done", "not_checked")


def _kind(e):
    return e.get("type") or e.get("kind") if isinstance(e, dict) else None


def _merge_sha(tk):
    sha = None
    for e in (tk.get("events") or ()) if isinstance(tk, dict) else ():
        if _kind(e) == "MERGED":
            sha = e.get("evidence")
    return sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None


def _rows(tickets):
    return [{"ticket": str(t), "merge_sha": _merge_sha(tk)} for t, tk in sorted(tickets.items(), key=lambda x: str(x[0])) if isinstance(tk, dict) and tk.get("stage") == STAGE]


def _event_tags(events):
    """[(tag, published dict)] of the non-draft RELEASE_PUBLISHED events, one per tag, in time order."""
    out = {}
    for e in events or ():
        tag = e.get("evidence") if isinstance(e, dict) else None
        if _kind(e) != "RELEASE_PUBLISHED" or e.get("draft") is True or not isinstance(tag, str) or not tag or tag in out:
            continue
        out[tag] = {"tag": tag, "published": True, "actor": e.get("actor"), "when": e.get("when") or e.get("time")}
    return sorted(out.values(), key=lambda p: str(p["when"]))


def _run(pub, rows, checked_for, live, write, done, moved):
    tag = pub["tag"]
    try:
        checked = checked_for(tag, rows)
    except Exception:      # noqa: BLE001  (git unreadable: NOT CHECKED, taken again next tick)
        checked = None
    return release_wire.wire_release(pub, rows, checked, live=live, write=write, done=done, moved=moved)


def release_tick(events, tickets, newest_tag_fact, done, checked_for, live=False, write=None, moved=()):
    live = live is True
    if live and not callable(write):
        raise release_wire.WireError("live needs a writer (write)")
    done = set(done or ())
    rows = _rows(tickets or {})
    pubs, how = _event_tags(events), "event"
    if not pubs:
        f = newest_tag_fact
        if isinstance(f, dict) and f.get("published") is True and isinstance(f.get("tag"), str) and f["tag"] and any((r["ticket"], f["tag"]) not in done for r in rows):
            pubs, how = [f], "backstop"
    rep = {"shadow": not live, "writes": 0, "plan": [], "listed": [], "failed": [], "moved": [], "done": [], "not_checked": [], "trigger": None, "tag": None}
    for pub in pubs:
        if all((r["ticket"], pub["tag"]) in done for r in rows):
            continue      # this tag is finished: no second run
        one = _run(pub, rows, checked_for, live, write, done, moved)
        rep["writes"] += one["writes"]
        for k in _LISTS:
            rep[k].extend(one[k])
        rep["trigger"], rep["tag"] = how, pub["tag"]
    return rep
