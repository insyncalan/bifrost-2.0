"""UNUSED (row NEW-N9): no tool calls this module; Mergify does the batching and the halving, tools/queue_tick.py only labels, tools/merge_failed_tick.py takes MERGE_FAILED.
P4 (row 1819, plan C8): the merge driver. Pure, no clock, no GitHub, no Mergify call, and it reads and writes no ledger (it only validates each envelope with ledger._problem, the ledger's own check): the caller hands in the facts and the write/label/rework functions. SHADOW first (plan O8, ruling 30-11 15:47): nothing is written unless live is exactly True; there is no live caller yet, the live switch is a later decision.

drive_merge(tickets, facts_of, live=False, write=None, label=None, done=()) -> {"shadow", "written": [ticket], "labeled": [pr], "skipped": [ticket], "done": [key], "not_checked": [{ticket, why}]}
  facts_of(ticket) -> {"ticket", "pr", "head", "stage", "ts", ...} or None (not read: not checked). The ticket comes from the facts' own "ticket" field, never from the branch or the title (extra keys are ignored).
  Three more facts gate the queue: "read" ({sha8, verdict}: a READ APPROVE on the first 8 characters of the head), "ci" (conclusion of the last Tests passed run on that head: only "success" passes) and "hold" (truthy = held). Any one missing, not met or on an older head is not checked: nothing is written, nothing labelled, in shadow and live alike (a missing fact is never a pass).
  Only stage "QA_PASSED" is queued: a MERGE_QUEUED ledger envelope (ledger.py form) is given to write(env), and only after it returned the queue label is set with label(pr, "queue"). A write that raises: no label, listed in not_checked, the others go on.
  The same ticket, pr and head is written once: after write and label both succeeded the key "...|queued" goes to "done" and the caller hands it back next sweep; a failed write is not marked done and is retried; a new head is a new key. If the label raised after a good write, only "...|written" goes to "done": next sweep the write is skipped and the label retried (the ledger also dedups the write by source_id).
drive_merge_failed(events, facts_of, live=False, rework=None, done=()) -> {"shadow", "reworked": [ticket], "skipped": [ticket], "done": [key], "not_checked": [...]}
  Each MERGE_FAILED event {type, ticket, head, run_id} goes to rework(ticket, head) once (key ticket|head|run_id). No ticket, or no facts for it: not checked. Other event types are ignored.
drive_halving(prs, combined, facts_of, live=False, write=None) -> {"shadow", "events": [envelope], "settled", "written": [ticket], "runs", "not_checked"}
  Mergify's halving (merge_path.run_queue) fed with the real combined result: combined(group) -> {"status", "conclusion", "run_id"} or None. Only a run with status completed and conclusion success or failure counts (in_progress with success is unknown); None, an unfinished run or cancelled settles nothing, so the whole batch is not settled, no event is made and none is written (never a guessed pass). A PR with no full-sha head, or an event with no run_id, is not checked and also leaves the batch unsettled; a live unsettled batch writes nothing, even when some PR facts are present.
  MERGED carries source_id "pr:N:merged-run:<run_id>", MERGE_FAILED "mergefail:<run_id>" (the run of the PR standing alone).
ticket_of_title(title) -> N (as a string) when the title starts with 'Row N:', else None (the '(#PR)' suffix is not read).
Role and actor: decide.py names none for MERGE_QUEUED or MERGE_FAILED (NOT CHECKED, no rule found); feed.py gives mergify[bot] the role Mergify, so MERGE_FAILED uses role Mergify, actor mergify[bot], and MERGE_QUEUED (written by this driver) uses role Engine, actor merge-driver, both from ledger.LEDGER_ROLES.
LIMIT: collector.py has a gap for the squash-merge ticket (its own row); whether the ledger accepts these envelopes from this caller, and Mergify's real batching and check names, are NOT CHECKED (no live run).
LIMIT: the halving has no done set (no key, nothing handed back), so a re-run relies on the ledger duplicate check by source_id.
LIMIT: a MERGED event of the halving has no merge commit sha here, so its source_id is run-based, not the collector's pr:N:merged:<sha>."""
import re

from bifrost import ledger, merge_path, qa_order

NC = "not checked"
DriverError = qa_order.DriverError
QUEUE_LABEL = "queue"
_TITLE = re.compile(r"Row ([0-9]+):")
_SHA = re.compile(r"[0-9a-f]{40}\Z")
QUEUED_BY = ("Engine", "merge-driver")
MERGIFY = ("Mergify", "mergify[bot]")


class Unsettled(Exception):
    pass


def ticket_of_title(title):
    m = _TITLE.match(title) if isinstance(title, str) else None
    return m.group(1) if m else None


def _env(f, type_, result, source_id, who):
    return {"ticket": f.get("ticket"), "source": "github", "source_id": source_id, "actor": who[1], "role": who[0], "ts": f.get("ts"),
            "event": {"type": type_, "result": result, "head": f.get("head"), "github_fact": True, "pr": f.get("pr")}}


def _facts_ok(f):
    if not isinstance(f, dict):
        return "no facts were read"
    if not isinstance(f.get("ticket"), str) or not f["ticket"].strip():
        return "facts have no ticket field"
    if f.get("stage") != "QA_PASSED":
        return "stage is %r, not QA_PASSED" % (f.get("stage"),)
    if isinstance(f.get("pr"), bool) or not isinstance(f.get("pr"), int) or not isinstance(f.get("head"), str) or not _SHA.match(f["head"]):
        return "no pr number or no full-sha head"
    return None


def _gate(f):
    if f.get("ci") != "success":
        return "Tests passed is not green (ci %r)" % (f.get("ci"),)
    if "hold" not in f:
        return "hold was not read"
    if f.get("hold"):
        return "held: %s" % (str(f["hold"])[:60] if f["hold"] is not True else "hold is set")
    r = f.get("read")
    if not isinstance(r, dict) or r.get("verdict") != "APPROVE":
        return "no READ APPROVE"
    if not isinstance(r.get("sha8"), str) or r["sha8"] != f["head"][:8]:
        return "READ is on an older head"
    return None


def drive_merge(tickets, facts_of, live=False, write=None, label=None, done=()):
    live = live is True
    if live and not (callable(write) and callable(label)):
        raise DriverError("live needs a writer and a labeler: write(envelope), label(pr, name)")
    seen = set(done)
    rep = {"shadow": not live, "written": [], "labeled": [], "skipped": [], "done": list(done), "not_checked": []}
    for t in tickets:
        try:
            f = facts_of(t)
        except Exception as e:
            rep["not_checked"].append({"ticket": t, "why": "facts not read: %s" % str(e)[:80]})
            continue
        why = _facts_ok(f) or _gate(f)
        env = None if why else _env(f, "MERGE_QUEUED", "pass", "pr:%d:queued:%s" % (f["pr"], f["head"]), QUEUED_BY)
        why = why or ledger._problem(env)
        if why:
            rep["not_checked"].append({"ticket": t, "why": str(why)[:120]})
            continue
        base = "%s|%d|%s" % (f["ticket"], f["pr"], f["head"])
        key, wkey = base + "|queued", base + "|written"
        if key in seen:
            rep["skipped"].append(f["ticket"])
            continue
        if not live:
            continue
        if wkey not in seen:
            try:
                write(env)
            except Exception as e:
                rep["not_checked"].append({"ticket": t, "why": "write failed: %s" % str(e)[:80]})
                continue
            seen.add(wkey)
            rep["written"].append(f["ticket"])
        try:
            label(f["pr"], QUEUE_LABEL)
        except Exception as e:
            rep["not_checked"].append({"ticket": t, "why": "label failed: %s" % str(e)[:80]})
            if wkey not in rep["done"] and wkey not in done:
                rep["done"].append(wkey)
            continue
        seen.add(key)
        rep["done"].append(key)
        rep["labeled"].append(f["pr"])
    return rep


def drive_merge_failed(events, facts_of, live=False, rework=None, done=()):
    live = live is True
    if live and not callable(rework):
        raise DriverError("live needs a rework function: rework(ticket, head)")
    seen = set(done)
    rep = {"shadow": not live, "reworked": [], "skipped": [], "done": list(done), "not_checked": []}
    for ev in events:
        if not isinstance(ev, dict) or ev.get("type") != "MERGE_FAILED":
            continue
        t, head = ev.get("ticket"), ev.get("head")
        if not isinstance(t, str) or not t.strip():
            rep["not_checked"].append({"ticket": t, "why": "MERGE_FAILED has no ticket (run %s)" % ev.get("run_id")})
            continue
        try:
            f = facts_of(t)
        except Exception as e:
            f, err = None, str(e)[:80]
        else:
            err = "no facts for the ticket"
        if not isinstance(f, dict) or not isinstance(head, str) or not _SHA.match(head):
            rep["not_checked"].append({"ticket": t, "why": err if not isinstance(f, dict) else "no full-sha head"})
            continue
        key = "%s|%s|%s|failed" % (t, head, ev.get("run_id"))
        if key in seen:
            rep["skipped"].append(t)
            continue
        if not live:
            continue
        try:
            rework(t, head)
        except Exception as e:
            rep["not_checked"].append({"ticket": t, "why": "rework failed: %s" % str(e)[:80]})
            continue
        seen.add(key)
        rep["done"].append(key)
        rep["reworked"].append(t)
    return rep


def _verdict(run):
    if not isinstance(run, dict) or run.get("status") != "completed" or run.get("conclusion") not in ("success", "failure"):
        return None
    return run


def drive_halving(prs, combined, facts_of, live=False, write=None):
    live = live is True
    if live and not callable(write):
        raise DriverError("live needs a writer: write(envelope)")
    rep = {"shadow": not live, "events": [], "settled": False, "written": [], "runs": 0, "not_checked": []}
    prs = list(prs)
    last = {}

    def ok(group):
        run = _verdict(combined(list(group)))
        if run is None:
            raise Unsettled("no finished green or red run for PRs %s" % list(group))
        if len(group) == 1:
            last[group[0]] = run.get("run_id")
        elif run["conclusion"] == "success":
            for n in group:
                last[n] = run.get("run_id")
        return run["conclusion"] == "success"
    try:
        out = merge_path.run_queue(prs, ok)
    except Unsettled as e:
        rep["not_checked"].append({"ticket": None, "why": str(e)[:120]})
        return rep
    except Exception as e:
        rep["not_checked"].append({"ticket": None, "why": "halving not run: %s" % str(e)[:80]})
        return rep
    rep["runs"] = out["runs"]
    evs = []
    for x in out["events"]:
        try:
            f = facts_of(x["pr"])
        except Exception as e:
            f, why = None, str(e)[:80]
        else:
            why = "no facts for PR %s" % x["pr"]
        if not isinstance(f, dict) or not isinstance(f.get("ticket"), str) or not f["ticket"].strip():
            rep["not_checked"].append({"ticket": None, "why": why if not isinstance(f, dict) else "facts have no ticket field"})
            continue
        run_id = last.get(x["pr"])
        if not isinstance(f.get("head"), str) or not _SHA.match(f["head"]):
            rep["not_checked"].append({"ticket": f["ticket"], "why": "no full-sha head"})
            continue
        if run_id is None or run_id == "":
            rep["not_checked"].append({"ticket": f["ticket"], "why": "run has no run_id"})
            continue
        if x["type"] == "MERGED":
            e = _env(f, "MERGED", "pass", "pr:%d:merged-run:%s" % (x["pr"], run_id), MERGIFY)
        else:
            e = _env(f, "MERGE_FAILED", "fail", "mergefail:%s" % run_id, MERGIFY)
            e["event"]["run_id"] = run_id
        p = ledger._problem(e)
        if p:
            rep["not_checked"].append({"ticket": f["ticket"], "why": str(p)[:120]})
            continue
        evs.append(e)
    rep["events"] = evs
    rep["settled"] = not rep["not_checked"]
    if live and rep["settled"]:
        for e in evs:
            try:
                write(e)
                rep["written"].append(e["ticket"])
            except Exception as ex:
                rep["not_checked"].append({"ticket": e["ticket"], "why": "write failed: %s" % str(ex)[:80]})
    return rep
