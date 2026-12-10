"""P5 (row 1826, plan C10): the release driver. Takes the result of a cut and decides: the release event for each Merged (stage 5) ticket, the publish request,
the macOS filing and the alert to Jarvis. It only builds the publish request; Jarvis executes it (the signing key is not the engine's).
Pure decisions, no clock, no git, no GitHub: the caller gathers the facts and hands in the writer. SHADOW first (plan O8): unless live is exactly True nothing is written.
A fact that was not gathered, or a write that failed, is NOT CHECKED, listed, and taken again next sweep.

tickets: {ticket: {"stage": int, "merge_sha": str}}; cut: {"tag", "ubuntu", "macos", "published"} or None (no cut result gathered);
checked: the in_tag.check_tag result for the tag, or None; done: {(ticket, tag)} already decided.
write(item) is called only when live is True; item is {"kind": "event"|"publish"|"filing"|"alert", ...}.
skipped: exactly True = the cut was skipped on purpose (no user-visible item): no alert, nothing decided. Anything else with no cut result is a missed cut.
decided: {(kind, tag)} with kind "publish" | "filing" | "alert" already decided for that tag (hand back report["decided"]); the same cut swept again asks for none of them twice.
actor, when: who and when the cut was read (cut["actor"], cut["when"]); with them each event carries "item", the release_check item the collector takes (None without a time: NOT CHECKED).
-> {"shadow", "writes", "skipped", "events": [{ticket, event, item}], "requests": [board/issue_close steps for a released ticket, requests only], "listed": [ticket], "publish": {tag}|None, "filings": [...], "alerts": [...], "checked": [(ticket, tag)], "decided": [(kind, tag)], "not_checked": [{ticket, why}]}"""
import re

from .collector import release_items
from .drift import STATUS
STAGE = 5
TO = "Jarvis"
BOARD_RELEASE = "Tech Debt - Priority"
RELEASED = STATUS["6"]
_SHA = re.compile(r"[0-9a-f]{40}")


class DriverError(RuntimeError):
    pass


def drive_release(tickets, cut, checked, live=False, write=None, done=(), skipped=False, decided=(), executor=None):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "events": [], "listed": [], "publish": None, "filings": [], "alerts": [], "checked": [], "not_checked": [], "skipped": False, "requests": [], "decided": []}
    tag = cut.get("tag") if isinstance(cut, dict) else None
    if not isinstance(tag, str) or not tag:
        if skipped is True:
            rep["skipped"] = True      # nothing to cut today: not a missed cut, nothing decided, nothing alerted
            return rep
        rep["alerts"].append({"to": TO, "kind": "cut_missed", "text": "no cut result for this slot, nothing was decided (NOT CHECKED)"})
        rep["not_checked"].append({"ticket": None, "why": "no cut result gathered"})
        return _write_all(rep, [_alert_item(rep["alerts"][0])], live, write)
    items, seen = [], set(done)
    dec = {x for x in decided if isinstance(x, tuple) and all(isinstance(y, str) for y in x)} if isinstance(decided, (set, frozenset, list, tuple)) else set()
    actor = cut.get("actor") if isinstance(cut.get("actor"), str) and cut.get("actor") else "github-actions[bot]"
    when = cut.get("when") if isinstance(cut.get("when"), str) and cut.get("when") else None
    gate = cut.get("ubuntu") == "pass"           # events, requests and the publish need a passing Ubuntu gate AND the in-tag check gathered
    released = set(checked.get("released", ())) if isinstance(checked, dict) else None
    missing = {x.get("ticket") for x in checked.get("not_in_tag", ())} if isinstance(checked, dict) else None
    verdict = _verdict(tickets, checked, released, missing) if gate and released is not None else None
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") != STAGE or (tk, tag) in seen:
            continue
        if not gate:
            rep["not_checked"].append({"ticket": tk, "why": "the Ubuntu gate did not pass: no event, no board move, no close"})
            continue
        sha = t.get("merge_sha")
        if not (isinstance(sha, str) and _SHA.fullmatch(sha)):
            rep["not_checked"].append({"ticket": tk, "why": "no merge sha"})
            continue
        if released is None:
            rep["not_checked"].append({"ticket": tk, "why": "the in-tag check was not gathered"})
        elif tk in released:
            items.append({"kind": "event", "ticket": tk, "event": {"type": "RELEASE_CHECK_PASSED", "result": "pass", "tag": tag}, "item": _item(tk, "released", tag, actor, when)})
        elif tk in missing:
            items.append({"kind": "event", "ticket": tk, "event": {"type": "RELEASE_CHECK_FAILED", "result": "fail", "tag": tag}, "item": _item(tk, "not_in_tag", tag, actor, when)})
        else:
            rep["not_checked"].append({"ticket": tk, "why": "the in-tag check gave no result for this ticket"})
    if cut.get("published") is not True:
        if gate and not isinstance(checked, dict):
            rep["not_checked"].append({"ticket": None, "why": "the in-tag check was not gathered: no publish asked, nothing decided"})
        elif gate and verdict:
            rep["not_checked"].append({"ticket": None, "why": verdict})
        elif gate:
            if ("publish", tag) not in dec:
                rep["publish"] = {"tag": tag}
                items.append({"kind": "publish", "tag": tag})
            if cut.get("macos") != "pass" and ("filing", tag) not in dec:     # failed or not run: filed, never blocks
                rep["filings"].append({"tag": tag, "macos": cut.get("macos") or "not run", "board_release": BOARD_RELEASE, "release": "none"})
                items.append({"kind": "filing", **rep["filings"][0]})
        elif ("alert", tag) not in dec:
            rep["alerts"].append({"to": TO, "kind": "cut_failed", "tag": tag, "text": "the cut %s has no passing Ubuntu gate (%s), publish not asked" % (tag, cut.get("ubuntu") or "not read")})
            items.append(_alert_item(rep["alerts"][0]))
    return _hand_off(_write_all(rep, items, live, write), live, executor)


def _hand_off(rep, live, executor):
    """Row 2315 (AP7): the publish request goes to the injected executor(request) ONLY when live is exactly True, an executor was given and the publish request was asked and written (gates green). Dry (anything else) calls nothing. No executor given: the report is unchanged. rep["handoff"] = 1 handed, 0 not. The real executor (release_exec) is not wired here (AP6 waits)."""
    if executor is None:
        return rep
    rep["handoff"] = 0
    if live is True and rep["publish"]:
        try:
            executor(dict(rep["publish"]))
            rep["handoff"] = 1
        except Exception as e:
            rep["not_checked"].append({"ticket": None, "why": "the hand-off was not made: %s: %s" % (type(e).__name__, e)})
    return rep


def _verdict(tickets, checked, released, missing):
    """Row 1872: None when every stage-5 ticket of the cut has an in-tag result (valid merge sha, released or not_in_tag) and at least one is released; else the NOT CHECKED text."""
    st5 = [t for t in tickets.values() if isinstance(t, dict) and t.get("stage") == STAGE]
    ok = [(tk, t) for tk, t in tickets.items() if isinstance(t, dict) and t.get("stage") == STAGE and isinstance(t.get("merge_sha"), str) and _SHA.fullmatch(t["merge_sha"])]
    nores = len(st5) - sum(1 for tk, _ in ok if tk in released or tk in missing)
    if nores:
        return "NOT CHECKED: no publish asked: %d of %d tickets have no in-tag result" % (nores, len(st5))
    if not any(tk in released for tk, _ in ok):
        return "NOT CHECKED: no publish asked: no ticket of the cut is released"
    return None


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
            rep["events"].append({"ticket": it["ticket"], "event": it["event"], "item": it.get("item")})
            rep["checked"].append((it["ticket"], it["event"]["tag"]))
            if it["event"]["type"] == "RELEASE_CHECK_PASSED":      # requests only: the wire does them (board Release, Status 6 Released, issue close)
                tg, tk = it["event"]["tag"], it["ticket"]
                rep["requests"] += [{"kind": "board", "ticket": tk, "field": "release", "value": tg}, {"kind": "board", "ticket": tk, "field": "status", "value": RELEASED},
                                    {"kind": "issue_close", "ticket": tk, "tag": tg, "comment": "Released in %s." % tg}]
            if it["event"]["type"] == "RELEASE_CHECK_FAILED":
                rep["listed"].append(it["ticket"])
        elif it["kind"] in ("publish", "filing", "alert") and isinstance(it.get("tag"), str):
            rep["decided"].append((it["kind"], it["tag"]))
    return rep


def _alert_item(a):
    return {**a, "kind": "alert", "reason": a["kind"]}


def _item(ticket, how, tag, actor, when):
    """The collector release_check item for one ticket (release_wire reuses the same builder), or None when the time was not gathered."""
    if when is None:
        return None
    return release_items({"released": [ticket]} if how == "released" else {"not_in_tag": [{"ticket": ticket}]}, tag, actor, when)[0]


def _drop(rep, it):
    """A failed publish/filing/alert write is not reported as decided."""
    if it["kind"] == "publish":
        rep["publish"] = None
    elif it["kind"] == "filing":
        rep["filings"] = []
    elif it["kind"] == "alert":
        rep["alerts"] = []
