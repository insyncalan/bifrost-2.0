"""W9-4e: the event feed. One run = poller -> Collector -> envelope -> inbox -> (state saved) -> ledger append. The live feed the shadow clock needs. Dum-E is the ledger's one writer; this is that writer's job.
ORDER (crash safe, every step is idempotent): (0) drain what a crashed run left pending in the inbox; (1) poll, hand each new item to the Collector, put each envelope in the inbox (INSERT OR IGNORE by event id);
(2) save the state (etag, last_id, the Collector's pr_row) ONLY NOW; (3) drain the inbox: ledger.submit each envelope in order (the same id and content twice = duplicate, changes nothing).
A crash before (2) re-reads the same events and puts the same envelopes (ignored); a crash in (3) leaves the rest pending for the next run. Nothing is half written: submit is one transaction.
ENVELOPE: {ticket, source 'github', source_id, event {type = the collector name, result, head, evidence, github_fact true + the collector's extras}, actor = login, role, ts}. Role by login: mergify[bot] Mergify,
github-actions[bot] CI, any other GitHub. `github_fact` makes the engine RECORD a fact that has no row (flagged outside the pipeline) instead of refusing it. Only names the engine list knows are sent (LIST, read from
rules/transitions.json, so a name the list gains is picked up with no code change); CI_RESULT and TAG_CREATED are collector FACTS and are COUNTED as "fact"; READY_FOR_QA and PICKUP_REQUESTED are TRIGGERS (PM ruling A2: no row): COUNTED as "trigger" by name and kept in the run log (trigger_log: name, ticket, head, actor, time, evidence, event_id), never submitted or rejected; any other name the list lacks is COUNTED by name (not_in_list), and a collector event with no ticket is COUNTED by name (ticket_less): neither goes to the ledger or the rejected table.
BODY EDITS (W9-4c): an edited plan issue with a five-item section gives BODY_CHANGED (evidence and body_hash = the section hash); it goes into the inbox as it is and drain() calls body_route() when its turn comes (so the creation and ready check of the same poll are already in the ledger): it compares it with the ledger's last hash for the ticket (same = body_same, nothing sent), then names it by stage: 1 BODY_CHANGED, 2-4 BODY_CHANGED_IN_FLIGHT, any other stage counted in body_ignored. Each new hash of a plan issue (opened or edited) calls `refresh(ticket, hash)` once: Dum-E issue.get, requester poller, key per hash, reason "refresh ISSUEBODY" (NOT CHECKED: that it rewrites ISSUEBODY). ISSUE_CLOSED and ISSUE_REOPENED are SUBMITTED as github_fact events (no row: recorded outside_pipeline, state unchanged) and is also LISTED: c["closed_by_hand"] lists ticket, actor, time, event_id, and feed_events.py appends each new one to closed-by-hand.jsonl (ruling B, 28-11: no new state; drift and the sweep read the list). Labels, assignments, review decisions and mergeable_state are dropped by ruling and counted in `dropped`.
COUNTERS (one dict per run, the shadow day job reads them from the run log): poll (ok|unchanged|primed|gap|reset|refused|not_checked; a first run only PRIMES: no history is replayed), new, mapped, skipped (event types the poller does not map), other_repo (events of another repo, not handed on), collector_skipped, events, inbox (new envelopes), accepted, duplicate,
rejected, fact {name: n}, trigger {name: n}, not_in_list {name: n}, ticket_less {name: n}, engine_error (an engine failure stopped the drain; the rest stay pending).
LIMIT: a trigger stays a trigger even if the list gains its name (the ruling is no row)."""
import datetime
import json
import os


TRIGGERS = frozenset(("READY_FOR_QA", "PICKUP_REQUESTED"))      # triggers, no row (PM ruling A2, 28-11): counted as "trigger" and kept in the run log; not submitted, not rejected
FACTS = frozenset(("CI_RESULT", "TAG_CREATED"))
SUBMIT_FACTS = frozenset(("ISSUE_CLOSED", "ISSUE_REOPENED"))      # rare, so unlike CI_RESULT it is SUBMITTED with github_fact: no row, the engine records it outside the pipeline and the state stays (ruling B + the Head, 28-11)      # collector FACTS, not engine list events (ruled by the reader, 28-11): counted as "fact"
# AP1: who writes each event type of transitions.json. "feed" = the Collector makes it from a GitHub fact (or the feed names it from one: BODY_CHANGED_IN_FLIGHT); "engine" = another bifrost module or tool
# builds it (a driver; those that have no code yet are built in P3 and later); "human" = a hand act, never automatic. A type of the list with no entry here fails test_p0_intake.
WRITER = dict(
    {n: "feed" for n in ("TICKET_CREATED", "BODY_CHANGED", "BODY_CHANGED_IN_FLIGHT", "HEAD_CHANGED", "MERGE_QUEUED", "MERGE_FAILED", "MERGED", "PR_REVERTED", "RELEASE_PUBLISHED",
                         "RELEASE_CHECK_PASSED", "RELEASE_CHECK_FAILED")},
    **{n: "engine" for n in ("READY_CHECK_PASSED", "PICKUP_REQUESTED", "BUILD_ENTRY_CHECKED", "BRANCH_CREATED", "BUILD_ROUND_LIMIT_HIT", "BUILD_STOPPED", "BUILD_EXIT_CHECKED",
                             "QA_FAILED", "QA_PASSED", "QA_TIMEOUT", "QA_CHECK_RESULT", "MERGED_EXTERNAL", "REWORK_SUBMITTED", "FEATURE_CHANGE_NEEDED", "MERGE_DONE_CHECK_FAILED")},
    **{n: "human" for n in ("DECISION_RECORDED", "HOLD_SET", "HOLD_RELEASED", "MAC_CHECK_FAILED", "READY_CHECK_FAILED")})      # the ready failed verdict is a person's NOT-COMPLETE comment, recorded by hand; the merge done-check failed event is built by merge_done_check.py (row 2062)
# Row 1795, strict AP1: an "engine" type names the file that builds it.
ENGINE_WRITERS = {
    "BUILD_ROUND_LIMIT_HIT": "engine/bifrost/event_writers.py", "QA_TIMEOUT": "engine/bifrost/event_writers.py",
    "BRANCH_CREATED": "tools/pickup_path.py", "BUILD_ENTRY_CHECKED": "engine/bifrost/entry_check.py", "BUILD_EXIT_CHECKED": "engine/bifrost/exit_check.py",
    "BUILD_STOPPED": "engine/bifrost/red_marker.py", "FEATURE_CHANGE_NEEDED": "engine/bifrost/rework.py", "MERGED_EXTERNAL": "engine/bifrost/merge_event.py", "MERGE_DONE_CHECK_FAILED": "engine/bifrost/merge_done_check.py",
    "PICKUP_REQUESTED": "tools/pickup_path.py", "QA_CHECK_RESULT": "tools/backfill_gates.py", "QA_FAILED": "engine/bifrost/qa_glue.py", "QA_PASSED": "engine/bifrost/qa_glue.py",
    "READY_CHECK_PASSED": "engine/bifrost/ready.py", "REWORK_SUBMITTED": "engine/bifrost/rework.py"}
ROLE = {"mergify[bot]": "Mergify", "github-actions[bot]": "CI"}
_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "rules", "transitions.json")
LIST = frozenset(r["event"] for r in json.load(open(_RULES))["rows"])
_BASE = ("event_id", "source", "source_id", "name", "ticket", "head_sha", "actor", "time", "result", "evidence", "outside_pipeline")


def envelope(e):
    """One Collector event -> the ledger envelope (a dict), or raises ValueError when its time is not readable."""
    extras = {k: v for k, v in e.items() if k not in _BASE}
    body = {"type": e["name"], "result": e.get("result"), "head": e.get("head_sha"), "evidence": e.get("evidence"), "github_fact": True, **extras}
    ts = int(datetime.datetime.fromisoformat(e["time"]).timestamp())
    return {"ticket": str(e["ticket"]), "source": e["source"], "source_id": e["source_id"], "event": body, "actor": e["actor"], "role": ROLE.get(e["actor"], "GitHub"), "ts": ts}


def _bump(d, k):
    d[k] = d.get(k, 0) + 1


def line(c):
    f = lambda d: ",".join("%s:%d" % kv for kv in sorted(d.items())) or "none"
    return "feed poll=%s new=%d mapped=%d other_repo=%d events=%d inbox=%d accepted=%d duplicate=%d rejected=%d fact=%s trigger=%s not_in_list=%s ticket_less=%s body_same=%d body_ignored=%s refresh=%s dropped=%s engine_error=%d unplaced=%d" % (
        c["poll"], c["new"], c["mapped"], c["other_repo"], c["events"], c["inbox"], c["accepted"], c["duplicate"], c["rejected"], f(c["fact"]), f(c["trigger"]), f(c["not_in_list"]), f(c["ticket_less"]), c["body_same"], f(c["body_ignored"]), f(c["refresh"]), f(c["dropped"]), c["engine_error"], c["unplaced"])
