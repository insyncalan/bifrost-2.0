"""P9b slice 2: the hourly drift job (Dum-E's duty 4). One call per hour: read the board and GitHub through a transport, compare with the ledger (bifrost.drift), hand on the board
fix orders and the alerts, put missing GitHub events into the inbox, write the drift log. The ledger is only READ here; Dum-E writes it (events reach it from the inbox by replay).
transport.board() -> {ticket: {"status", "release"}} or None; transport.github_facts(since_ts) -> [envelopes] or None; transport.issue_states(tickets) -> {ticket: "closed completed"|"closed not_planned"|"open"} or None (asked only for the tickets not on the board; optional). None = the read failed: logged "NOT CHECKED", never a pass.
The drift log is JSON lines, one per diff, each with a unique key: an hour run twice (a retry) logs and orders nothing twice.
LIMITS: fixtures only here (no real board, no GitHub call); the Rework and Reverted-after-release stages are read from sub_state when it names a board status, else from the stage number: not checked against
a real ledger. The 7-day gate is bifrost.drift.shadow_verdict's.
Every diff line has a kind, a reason and explained: true ONLY where the alias map (old board numbering, drift.old_status_alias) explains it, else false; an alias-only diff is logged and ordered nowhere. A drift still unfixed the next hour is logged and ordered again
with a new key (the hour is in it), so daily_count counts it again each hour."""
import datetime
import json
import os

from . import drift, logrotate

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
HOUR = 3600


def ledger_rows(gw):
    """{ticket: {"stage", "release", "seq"}} from the gateway's ticket_state (read only)."""
    out = {}
    for r in gw.con.execute("SELECT ticket, seq, stage, sub_state, state FROM ticket_state"):
        stage = r["sub_state"] if r["sub_state"] in drift.STATUS else str(r["stage"])
        out[r["ticket"]] = {"stage": stage, "release": (json.loads(r["state"]) or {}).get("release"), "seq": r["seq"]}
    return out


def held_ids(gw):
    """The event ids the ledger or its inbox holds: a fact in either is taken in (the inbox is replayed in order by Dum-E)."""
    return {r[0] for r in gw.con.execute("SELECT event_id FROM event_log UNION SELECT event_id FROM inbox")}


def _log_keys(path):
    if not logrotate.retained(path):
        return set()
    return {json.loads(x)["key"] for x in logrotate.read_lines(path)}      # the current file and every rotated one (P9b-07)


def _append(path, lines):
    keys, new = _log_keys(path), []
    for l in lines:
        if l["key"] not in keys:
            keys.add(l["key"])
            new.append(l)
    with open(path, "a", encoding="utf-8") as f:
        for l in new:
            f.write(json.dumps(l, sort_keys=True) + "\n")
    return {l["key"] for l in new}


def counts_by_kind(lines):
    """[(kind, explained, count)] sorted, from the drift log lines that are diffs (a "NOT CHECKED" line has no kind and is not counted)."""
    n = {}
    for l in lines:
        if "kind" in l:
            k = (l["kind"], bool(l.get("explained")))
            n[k] = n.get(k, 0) + 1
    return [(k, e, c) for (k, e), c in sorted(n.items())]


def summary_line(kinds):
    """One line: 'drift kinds: status unexplained 1; status_alias explained 2' ('drift kinds: none' when there is no diff)."""
    return "drift kinds: " + ("; ".join(f"{k} {'explained' if e else 'unexplained'} {c}" for k, e, c in kinds) or "none")


def run_hour(transport, gw, log_path, now, emit, after_outage=False, causes=None):
    """One hourly check. emit(order_or_alert) takes what Dum-E must do. -> {"checked": board read ok, "github_checked", "fixed": n, "taken_in": n}.
    after_outage: read GitHub from the beginning (the audit after any outage, once); else only the last hour.
    causes: {ticket: text} the proven board causes (bifrost.known_reasons), passed on to drift.board_vs_ledger."""
    hour = int(now) // HOUR
    board = transport.board()
    rows = ledger_rows(gw)
    states, asked = None, []
    if board is not None and hasattr(transport, "issue_states"):
        asked = sorted(t for t in rows if t not in board)      # only the tickets with no card: a closed issue leaves the board
        states = transport.issue_states(asked) if asked else {}
    got = drift.board_vs_ledger(board, rows, now, causes=causes, issue_states=states or None)
    lines = [dict(l, key=l.get("key") or f"not-checked:board:{hour}", hour=hour) for l in got["log"]]
    unread = len(asked) if states is None else len([t for t in asked if t not in states])
    if unread:
        lines.append({"key": f"not-checked:issues:{hour}", "line": f"NOT CHECKED: the state of {unread} issues that are not on the board was not read, they stay unexplained", "hour": hour})
    since = 0 if after_outage else int(now) - HOUR
    facts = transport.github_facts(since)
    miss = drift.missing_events(facts, held_ids(gw), now)
    if not miss["checked"]:
        lines.append({"key": f"not-checked:github:{hour}", "line": miss["line"], "hour": hour})
    taken = 0
    new_keys = _append(log_path, lines)      # only lines not yet logged: a retry of the same hour hands on nothing twice
    for fix in got["fixes"]:
        if fix["key"] in new_keys:
            emit(fix)
    for a in got["alerts"]:
        if a["key"] in new_keys:      # the alert goes out once, with its log line: a card with no ledger row is not announced every hour
            emit(dict(a, kind="ALERT"))
    for env, alert in zip(miss["take_in"], miss["alerts"]):
        if gw.take_in(env) == "queued":
            taken += 1
            emit(dict(alert, kind="ALERT"))
    return {"checked": got["checked"], "github_checked": miss["checked"], "fixed": len([f for f in got["fixes"] if f["key"] in new_keys]), "taken_in": taken, "kinds": counts_by_kind(lines)}


def compare_hour(shadow, keeper, log_path, now, known=None, note=None, cause=None):
    """The hourly shadow compare (plan P9b, shadow step 2). shadow: {ticket: stage the engine computed from the shadow events}; keeper: {ticket: stage Keeper left}; None = that read
    failed: one "NOT CHECKED" line, never a clean hour. One drift-log line per difference (key per ticket, pair and hour: a retry logs nothing twice). -> the number of lines newly logged.
    note: text added to every diff's reason (what the shadow map is). cause: why the shadow read failed (one line), added to the NOT CHECKED line. Only logs: the caller supplies both maps (reading them is not done here)."""
    hour = int(now) // HOUR
    if shadow is None or keeper is None:
        what = "shadow events" if shadow is None else "Keeper ledger"
        return len(_append(log_path, [{"key": f"not-checked:shadow-compare:{hour}", "line": f"NOT CHECKED: {what} could not be read" + (f" ({cause})" if cause and shadow is None else "") + ", no shadow compare this hour", "hour": hour}]))
    lines = [{"key": f"shadow:{d['ticket']}:{d['shadow']}:{d['keeper']}:{hour}", "ticket": d["ticket"], "field": "stage", "shadow": d["shadow"], "keeper": d["keeper"],
              "reason": d["reason"] + (" (" + note + ")" if note else ""), "action": "shadow diff", "kind": "shadow", "explained": d["explained"], "hour": hour} for d in drift.shadow_compare(shadow, keeper, known)]
    return len(_append(log_path, lines))


def daily_count(lines, date):
    """The count of one Dubai day from the drift log lines: diffs, those still unexplained, and the reads that were not checked."""
    day = [l for l in lines if datetime.datetime.fromtimestamp(l["hour"] * HOUR, DUBAI).strftime("%Y-%m-%d") == date]
    diffs = [l for l in day if "line" not in l]
    return {"date": date, "diffs": len(diffs), "unexplained": len([l for l in diffs if not l.get("explained")]), "not_checked": len(day) - len(diffs)}
