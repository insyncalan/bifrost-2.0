"""Row 1826, plan C10 (gaps C10-1 and C10-6): the release tick. Gathers the facts of one 00:00 / 12:00 slot and hands them to release_driver.drive_release, DRY ONLY:
no `live` parameter exists and drive_release is never called with live, so nothing is written (the live switch is a separate decision).
Pure: no clock, no git, no GitHub. The caller injects the dry-run report of the cut (the text engine/tower/daily_cut.py prints; this module never runs or edits it),
the gate results, the in-tag check and the merge envelopes. A fact not given or not readable is NOT CHECKED, never a guess.

cut_of_dry_run(text, gates) -> {"state": "cut", "cut": {tag, ubuntu, macos, published}} | {"state": "skip"} (no user-visible item: nothing to cut) | {"state": "not_checked"} (report missing, unreadable or the cut was not read).
tickets_of_merges(envelopes, queue_out) -> {ticket: {"stage": 5, "merge_sha": 40-hex | None}} from real merge_event.build_envelope MERGED envelopes (the sha is event.sha) and, when given, the merge_path.run_queue output (only a PR it MERGED counts).
tick(dry, gates, tickets, checked, actor, when, done, decided) -> the drive_release report; hand back report["checked"] as done and report["decided"] as decided between sweeps."""
import re

from . import release_driver

_CUT = re.compile(r"would cut v([0-9]+\.[0-9]+\.[0-9]+): branch")
_SHA = re.compile(r"[0-9a-f]{40}")


def _gate(g, key):
    v = g.get(key) if isinstance(g, dict) else None
    return v if isinstance(v, str) and v else None


def cut_of_dry_run(text, gates):
    if not isinstance(text, str) or not text.strip() or "NOT CHECKED" in text or "NO GREEN COMMIT" in text:
        return {"state": "not_checked"}
    m = _CUT.search(text)
    if "(cut possible)" in text and m and "REPORT ONLY" not in text:
        tag = "v" + m.group(1)
        return {"state": "cut", "cut": {"tag": tag, "ubuntu": _gate(gates, "ubuntu"), "macos": _gate(gates, "macos"),
                                         "published": isinstance(gates, dict) and gates.get("published") is True}}
    if "(no cut)" in text and "below this run's minimum" in text:
        return {"state": "skip"}
    return {"state": "not_checked"}


def _pr(x):
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def tickets_of_merges(envelopes, queue_out):
    merged = None
    if queue_out is not None:
        evs = queue_out.get("events") if isinstance(queue_out, dict) else None
        merged = {_pr(e.get("pr")) for e in evs if isinstance(e, dict) and e.get("type") == "MERGED"} - {None} if isinstance(evs, list) else set()
    out = {}
    for env in envelopes if isinstance(envelopes, (list, tuple)) else ():
        ev = env.get("event") if isinstance(env, dict) else None
        t = env.get("ticket") if isinstance(env, dict) else None
        if not isinstance(ev, dict) or ev.get("type") not in ("MERGED", "MERGED_EXTERNAL") or not isinstance(t, str) or not t.strip():
            continue
        pr, sha = _pr(ev.get("pr")), ev.get("sha")
        if pr is None or (merged is not None and pr not in merged):
            continue
        out[t.strip()] = {"stage": release_driver.STAGE, "merge_sha": sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None}
    return out


def tick(dry, gates, tickets, checked, actor=None, when=None, done=(), decided=()):
    got = cut_of_dry_run(dry, gates)
    cut = dict(got["cut"]) if got["state"] == "cut" else None
    if cut is not None:
        cut["actor"], cut["when"] = actor, when
    rep = release_driver.drive_release(tickets if isinstance(tickets, dict) else {}, cut, checked, done=done if isinstance(done, (set, frozenset, list, tuple)) else (),
                                       skipped=got["state"] == "skip", decided=decided)
    if rep["events"] and not (isinstance(when, str) and when):
        rep["not_checked"].append({"ticket": None, "why": "the cut has no read time: the events carry no collector item"})
    return rep
