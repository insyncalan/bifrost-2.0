"""C9 feed (row 1820, plan C9): turns each MERGE_FAILED event into ONE job to the ticket's build lead that names the failing step. Same pattern as exit_driver and rework_driver: pure decisions, SHADOW first (nothing is written unless live is exactly True), the caller gathers the facts, a fact not gathered is NOT CHECKED, listed, never guessed.

feed_merge_failed(events, lead_of, facts_of=None, live=False, write=None, open_jobs=(), done=()) -> {"shadow", "writes", "jobs": [{ticket, lead, kind, failing, head}], "held": [ticket], "skipped": [ticket], "done": [key], "not_checked": [{ticket, why}]}
  events: the MERGE_FAILED events of either producer: the collector's ({"name", "ticket", "head_sha", "check", "run_id", "pr"}) or merge_path.run_queue's ({"type", "pr"}); other events are ignored.
  The ticket, the head and the failing step are read from the event; a field the event does not carry may come from facts_of(event) -> {"ticket", "head"} or None (gathered by the caller; a function that raises or returns junk gathers nothing).
  The failing step is the event's `check` (a non-blank string). An event without one still gives the job, with the text "merge failed, step not read", and is listed NOT CHECKED: no step is ever invented.
  lead_of(ticket) -> the ticket's build lead (a non-blank string) or None. No lead, no ticket, no full-sha head, or a pr that is not an int: NOT CHECKED, no job.
  open_jobs: tickets that already hold an unanswered job (held, no second one). done: keys "ticket|head" handed back from the last sweep (one job per ticket and head, also inside one batch).
  write(item) with item {ticket, job, queue: None, head} is called only when live is True; a write that raises is NOT CHECKED, the job is not counted and its key is not done, so the next sweep takes it again.
LIMIT: nothing calls this with live=True; the live switch is a later decision."""
import re

from .rework_driver import DriverError, KIND

_SHA = re.compile(r"[0-9a-f]{40}\Z")
NO_STEP = "merge failed, step not read"


def _str(x):
    return x if isinstance(x, str) and x.strip() else None


def _facts(facts_of, ev):
    if not callable(facts_of):
        return {}
    try:
        f = facts_of(ev)
    except Exception:           # a gather that failed gathered nothing
        return {}
    return f if isinstance(f, dict) else {}


def feed_merge_failed(events, lead_of, facts_of=None, live=False, write=None, open_jobs=(), done=()):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "jobs": [], "held": [], "skipped": [], "done": list(done), "not_checked": []}
    seen = set(done)
    for ev in events:
        if not isinstance(ev, dict) or "MERGE_FAILED" not in (ev.get("type"), ev.get("name")):
            continue
        f = _facts(facts_of, ev)
        t = _str(ev.get("ticket")) or _str(f.get("ticket"))
        head = ev.get("head") if ev.get("head") is not None else ev.get("head_sha")
        head = head if head is not None else f.get("head")
        if "pr" in ev and (isinstance(ev["pr"], bool) or not isinstance(ev["pr"], int)):
            rep["not_checked"].append({"ticket": t, "why": "MERGE_FAILED has a pr that is not a number"})
            continue
        if t is None:
            rep["not_checked"].append({"ticket": None, "why": "MERGE_FAILED has no ticket (pr %s)" % ev.get("pr")})
            continue
        if not (isinstance(head, str) and _SHA.match(head)):
            rep["not_checked"].append({"ticket": t, "why": "MERGE_FAILED has no full-sha head"})
            continue
        try:
            lead = _str(lead_of(t))
        except Exception:
            lead = None
        if lead is None:
            rep["not_checked"].append({"ticket": t, "why": "no lead named, the job has nobody to go to"})
            continue
        key = "%s|%s" % (t, head)
        if key in seen:
            rep["skipped"].append(t)
            continue
        if t in open_jobs:
            rep["held"].append(t)
            continue
        step = _str(ev.get("check"))
        job = {"ticket": t, "lead": lead, "kind": KIND, "failing": [step or NO_STEP], "head": head}
        if live is True:
            try:
                write({"ticket": t, "job": dict(job), "queue": None, "head": head})
            except Exception as e:
                rep["not_checked"].append({"ticket": t, "why": "the write failed: %s: %s" % (type(e).__name__, e)})
                continue
            rep["writes"] += 1
        seen.add(key)
        rep["done"].append(key)
        rep["jobs"].append(job)
        if step is None:
            rep["not_checked"].append({"ticket": t, "why": NO_STEP})
    return rep
