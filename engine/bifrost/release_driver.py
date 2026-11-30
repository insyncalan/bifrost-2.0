"""P5 (row 1826, plan C10): the release driver. Takes the result of a cut and decides: the release event for each Merged (stage 5) ticket, the publish request,
the macOS filing and the alert to Jarvis. It only builds the publish request; Jarvis executes it (the signing key is not the engine's).
Pure decisions, no clock, no git, no GitHub: the caller gathers the facts and hands in the writer. SHADOW first (plan O8): unless live is exactly True nothing is written.
A fact that was not gathered, or a write that failed, is NOT CHECKED, listed, and taken again next sweep.

tickets: {ticket: {"stage": int, "merge_sha": str}}; cut: {"tag", "ubuntu", "macos", "published"} or None (no cut result gathered);
checked: the in_tag.check_tag result for the tag, or None; done: {(ticket, tag)} already decided.
write(item) is called only when live is True; item is {"kind": "event"|"publish"|"filing"|"alert", ...}.
-> {"shadow", "writes", "events": [{ticket, event}], "listed": [ticket], "publish": {tag}|None, "filings": [...], "alerts": [...], "checked": [(ticket, tag)], "not_checked": [{ticket, why}]}"""
STAGE = 5
TO = "Jarvis"
BOARD_RELEASE = "Tech Debt - Priority"


class DriverError(RuntimeError):
    pass


def drive_release(tickets, cut, checked, live=False, write=None, done=()):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "events": [], "listed": [], "publish": None, "filings": [], "alerts": [], "checked": [], "not_checked": []}
    tag = cut.get("tag") if isinstance(cut, dict) else None
    if not isinstance(tag, str) or not tag:
        rep["alerts"].append({"to": TO, "kind": "cut_missed", "text": "no cut result for this slot, nothing was decided (NOT CHECKED)"})
        rep["not_checked"].append({"ticket": None, "why": "no cut result gathered"})
        return _write_all(rep, [{"kind": "alert", **rep["alerts"][0]}], live, write)
    items, seen = [], set(done)
    released = set(checked.get("released", ())) if isinstance(checked, dict) else None
    missing = {x.get("ticket") for x in checked.get("not_in_tag", ())} if isinstance(checked, dict) else None
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") != STAGE or (tk, tag) in seen:
            continue
        if released is None:
            rep["not_checked"].append({"ticket": tk, "why": "the in-tag check was not gathered"})
        elif tk in released:
            items.append({"kind": "event", "ticket": tk, "event": {"type": "RELEASE_CHECK_PASSED", "result": "pass", "tag": tag}})
        elif tk in missing:
            items.append({"kind": "event", "ticket": tk, "event": {"type": "RELEASE_CHECK_FAILED", "result": "fail", "tag": tag}})
        else:
            rep["not_checked"].append({"ticket": tk, "why": "the in-tag check gave no result for this ticket"})
    if cut.get("published") is not True:
        if cut.get("ubuntu") == "pass":
            rep["publish"] = {"tag": tag}
            items.append({"kind": "publish", "tag": tag})
            if cut.get("macos") != "pass":     # failed or not run: filed, never blocks
                rep["filings"].append({"tag": tag, "macos": cut.get("macos") or "not run", "board_release": BOARD_RELEASE, "release": "none"})
                items.append({"kind": "filing", **rep["filings"][0]})
        else:
            rep["alerts"].append({"to": TO, "kind": "cut_failed", "tag": tag, "text": "the cut %s has no passing Ubuntu gate (%s), publish not asked" % (tag, cut.get("ubuntu") or "not read")})
            items.append({"kind": "alert", **rep["alerts"][0]})
    return _write_all(rep, items, live, write)


def _write_all(rep, items, live, write):
    """Events are reported (and marked checked) only when written; in shadow all are reported, none written. A failed write is NOT CHECKED."""
    for it in items:
        if live is True:
            try:
                write(it)
                rep["writes"] += 1
            except Exception as e:
                rep["not_checked"].append({"ticket": it.get("ticket"), "why": "the %s was not written: %s: %s" % (it["kind"], type(e).__name__, e)})
                _drop(rep, it)
                continue
        if it["kind"] == "event":
            rep["events"].append({"ticket": it["ticket"], "event": it["event"]})
            rep["checked"].append((it["ticket"], it["event"]["tag"]))
            if it["event"]["type"] == "RELEASE_CHECK_FAILED":
                rep["listed"].append(it["ticket"])
    return rep


def _drop(rep, it):
    """A failed publish/filing/alert write is not reported as decided."""
    if it["kind"] == "publish":
        rep["publish"] = None
    elif it["kind"] == "filing":
        rep["filings"] = []
    elif it["kind"] == "alert":
        rep["alerts"] = []
