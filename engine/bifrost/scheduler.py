"""Item 1.10: the scheduler skeleton, the ONLY clock. It reads ticket states and a `now` handed to it, and returns signed envelopes for the
time rules. It never writes to a database itself and never reads a clock: `now` is an argument, so a test can put any time in.
The machine (engine.py) and the replay never see a clock; they only see the events this module makes (signed by the machine role CI, with
`"scheduler": 1` in the event so a report can say where it came from).

Time rules (Human 24-11, docs/bifrost-gates-stages-0-4-draft, -5-8-draft):
  stage 0  over 4 h            -> UNASSIGNED_ALERT (assign an FDE at once)
  stage 1  every 4 h           -> BALANCE_COUNT (the count per FDE is `balance`, a report; target 10, range 10 to 15)
           4 h with no activity -> READY_ESCALATED to wanda, once in a stay: a line, no hold (R4, ALAN 25-11 12:47, FINAL; was Q17, never)
  stage 2  deep dive every 6 h -> DEEP_DIVE; at 6 h two logs that both say zero -> STAGE_RETURN (the ticket returns to stage 1, nothing is closed); a missing log -> BUILD_NOT_CHECKED, no stop (3.12)
  stages 3 to 6  check every 4 h -> STUCK_CHECK (one at each 4 h of the stay: 4, 8, 12 ...; ruling 3.5, Wanda 26-11 09:53, PROVISIONAL); over 8 h -> STUCK_ALERT alert; over 12 h -> STUCK_ALERT super (to the Head)
  stage 7  a cut not completed 6 h after it started -> `cut_alert` (a fleet-level line, not a ticket event)
  all rows `circuit_breaker` of BUILDER.json (null = OFF): n rows refused or escalated in the window -> SWEEP_PAUSED; nothing more is sent until SWEEP_RESUMED (item 6)
A held ticket is paused (its clock does not run); a pinned ticket is NOT paused. Every order_ref is built from the ticket, the rule and the
stage entry, so running the same `now` twice makes the same orders (a retry is a no-op, item 4.3), and a rule that has already fired for
this stage entry does not fire again.
"""
import json

from . import envelope, readapi, rulesets as _rs
from .xengine import view
from .common import Rejected, CONFIG, STAGE_NAMES, pin_text, void_text, work_state_of, work_text, kept_text


def file_timers(folder=None):
    """X.10: the clocks come from the gate files (BUILDER.json `timers`); the old CONFIG only fills a name a file does not carry."""
    got = (_rs.load_all(folder).get("BUILDER") or {}).get("timers") or {}
    return {**CONFIG["timers"], **got}

def file_stage_hours(folder=None):
    """The ruled hours of a stage (BUILDER.json `stage_hours`): {stage: [first check, second, third]}, in hours since the ticket entered the stage. Stages 3 (Hour 0 / +2 / +4),
    2 (2 / 5 / 6) and 6 (4 / 8 / 12: Alan's D4, R10a 25-11 12:47) are ruled (Human 24-11 via Wanda); the other stages keep the old `timers` until she confirms theirs."""
    got = (_rs.load_all(folder).get("BUILDER") or {}).get("stage_hours") or {}
    return {int(k): list(v) for k, v in got.items()}


def file_stall_after(folder=None):
    """{stage: hours with no evidence before a row stalls} (BUILDER.json `stall_after_h`). A stage that is not in the file never stalls: no number is invented here."""
    got = (_rs.load_all(folder).get("BUILDER") or {}).get("stall_after_h") or {}
    return {int(k): v for k, v in got.items()}


H = 3600


def _elapsed(state, now):
    """Seconds this ticket has been in its stage, less the time it was on hold in this stage."""
    return now - state["stage_since"] - state["flags"].get("paused_in_stage", 0)


def check_step(state, el, now, every):
    """3.5 and 3.4 (Wanda 26-11 09:53, PROVISIONAL, from the box words 'check every 4 h'): -> the 4 h step of the stay a check is owed for at `now`, or None. The steps are of the
    continuous stage age `el` (held time off, endHold), one check per step, not per sweep; a stage move starts them again (core.mjs clears last_check_ts with the stage).
    The order_ref keeps the old key, the step number (LIMIT: a row checked by the build before 3.5 after a hold in the same stay can hold a key one step ahead: that one check is not said).
    The step already checked is the stage age at the last check: el less the unheld time since it (paused_since_check), so a log written by the build before 3.5 goes on from where it was.
    READING: a sweep that comes after more than one step has passed says one check, for the step it is in."""
    n = el // every                                                     # every 0 raises, as before (validate refuses it: test_python_findings)
    f = state["flags"]
    last = f.get("last_check_ts")
    done = (el - (now - last - f.get("paused_since_check", 0))) // every if isinstance(last, int) and last >= state["stage_since"] else 0
    return n if n >= 1 and n > done else None


def evidence_times(state):
    """[[ts, seconds of building then], ...] of this visit, in order (core.mjs evidenceTimes; a row stored before 25-11 has the one time)."""
    if state.get("evidence_times"):
        return state["evidence_times"]
    return [] if state.get("evidence_ts") is None else [[state["evidence_ts"], state.get("evidence_at") or 0]]


def build_evidence(state):
    """The evidence of the 3.12 rule, [[ts, seconds of building then], ...] in order (core.mjs lastBuildEvidence; R9c, ALAN 25-11 12:47: dated past the sweep that kept the build it is counted at that sweep;
    ALAN 25-11 14:31, relayed: from the sweep that first reads it, the EVIDENCE_READ that sweep writes, PROVISIONAL, Wanda 26-11 03:41)."""
    if state.get("build_evidence") or state.get("evidence_ts") is None:
        return state.get("build_evidence") or []
    return [e for e in evidence_times(state) if e[0] < state["evidence_ts"]] + [[state["evidence_ts"], state.get("evidence_at") or 0]]


def last_evidence(state, now):
    """The last evidence a sweep at `now` counts: none that is dated after it (the Head 25-11 05:59)."""
    got = [e for e in evidence_times(state) if e[0] <= now]
    return got[-1] if got else None


def dated_ahead(state, now):
    """The latest time of evidence (or of the entry to the stage) that is dated after `now`, or None."""
    ahead = [e[0] for e in evidence_times(state) if e[0] > now] + ([state["stage_since"]] if state.get("stage_since", 0) > now else [])
    return max(ahead) if ahead else None


def _evidence_key(state, now):
    """The part of an order_ref that names the evidence a stall or a chase is about; evidence dated ahead is counted in it, so that one that ended a stall does not make the next a duplicate."""
    last, n = last_evidence(state, now), sum(1 for e in evidence_times(state) if e[0] > now)
    return f"{last[0] if last else 0}" + (f"-ahead{n}" if n else "")


def quiet_for(state, now):
    """Seconds with no evidence on this visit to the stage, less the time on hold since that evidence (a hold pauses the clock, a wait does not)."""
    last = last_evidence(state, now)
    frm = last[0] if last else 0
    if frm == (state.get("evidence_ts") or 0):
        paused = state["flags"].get("paused_since_evidence", 0)
    else:
        paused = sum(max(0, b - max(a, frm, state["stage_since"])) for a, b in state["flags"].get("holds") or [])
    return now - max(state["stage_since"], frm) - paused


def ready_quiet(state, now):
    """R4, READING: the time a row was shut is no quiet time: its reopening is activity."""
    reopened = state.get("reopened")
    return min(quiet_for(state, now), now - reopened) if isinstance(reopened, int) else quiet_for(state, now)


def stalled_and_chase(ticket, state, now, stall=None):
    """3.8 and 3.9: STALLED when the stage's quiet time has passed (never for a hold, a wait or a row that is already stalled), and in Building the chase: at once when it stalls,
    then once for each further quiet time, until the stage 2 loop is escalated (then the Head has it)."""
    after = (stall if stall is not None else file_stall_after()).get(state["stage"])
    ws = work_state_of(state)
    if after is None or ws not in ("queued", "active", "stalled") or quiet_for(state, now) < after * H:
        return []
    out = [] if ws == "stalled" else [_env(ticket, state, "STALLED", now, hours=quiet_for(state, now) // H, stage=state["stage"], _key=_evidence_key(state, now))]
    loop = (state.get("loops") or {}).get("2") or {}
    last = state["flags"].get("last_chase_ts")
    if state["stage"] == 2 and not loop.get("escalated") and (last is None or now - last - state["flags"].get("paused_since_chase", 0) >= after * H):
        out.append(_env(ticket, state, "CHASE", now, hours=quiet_for(state, now) // H, _key=f"{_evidence_key(state, now)}-{last or 0}"))
    return out


def flaky_text(state, now=None):
    """R6 (the Head 25-11 13:01): the flaky named tests that the merge waits for, and since when the oldest mark stands."""
    marks = state.get("blocked_points") or []
    if not marks or state.get("stage", 0) >= 6:                            # (merged: nothing waits)
        return ""
    names = ", ".join(dict.fromkeys(m["test"] if isinstance(m.get("test"), str) else "?" for m in marks))[:120]
    since = [m["ts"] for m in marks if isinstance(m.get("ts"), int)]
    return f" · a named test is flaky ({names}), the merge waits" + (f" since {max(0, now - min(since)) // H} h" if now is not None and since else "")


def state_line(ticket, state, now=None):
    """Design 10.2: 'Stage · work-state' with the reason, for every report. A held or waiting row is never 'no output'."""
    return f"{ticket}: {work_text(state)}{' · escalated to wanda' if (state.get('flags') or {}).get('ready_escalated') else ''}{pin_text(state, now)}{void_text(state)}{flaky_text(state, now)}{' · evidence dated ahead (not counted)' if now is not None and dated_ahead(state, now) else ''}"


def build_activity(con, now, stall=None):
    """3.8: the hourly build-activity report of stage 2, and the merged rows that wait for their done-check (BP:90): [(ticket, line, chased)], every row listed; chased only when the rule above sends a chase now."""
    out, rest = [], bool(readapi.sweep_paused(con))
    for r in con.execute("SELECT ticket, snapshot FROM tickets WHERE stage IN (2, 6) ORDER BY ticket"):
        st = view(json.loads(r["snapshot"]))
        if st.get("closed") or (st["stage"] == 6 and work_state_of(st) != "done_pending_check"):
            continue
        kinds = [] if rest else [e["event"]["kind"] for e in due(r["ticket"], st, now, stall=stall)]      # what the sweep will send, not a second opinion
        shown = dict(st, work_state="stalled") if "STALLED" in kinds else st      # 3.8 (W1 26-11): a row this sweep stalls is named as the sweep leaves it, never "active" and chased
        out.append((r["ticket"], state_line(r["ticket"], shown, now), "CHASE" in kinds))
    return out


def _env(ticket, state, kind, now, **payload):
    since = state["stage_since"]
    key = payload.pop("_key", "")
    ev = dict({"kind": kind, "scheduler": 1, "since": since, "stage": state["stage"]}, **payload)      # the stay the clock ran on: the machine refuses the event when the row has moved on (D2, 25-11)
    return {"ticket": ticket, "event": ev, "signed_by": "Scheduler", "ts": now,
            "order_ref": f"SCHED-{ticket}-{kind}-s{state['stage']}-{since}{('-' + str(key)) if key != '' else ''}"}


LOG_FIELDS = ("branch_exists", "commits_since_last", "lines_added", "lines_removed", "pr_number", "tests_run")


def file_return_again(folder=None):
    """BUILDER.json `return_again_after_h` (H4): a row sent back once is sent back by itself again only this many hours later; before that it is for the Head."""
    return (_rs.load_all(folder).get("BUILDER") or {}).get("return_again_after_h")


def visit_logs(state):
    got = state.get("build_logs") or []
    return got if isinstance(got, list) else list(got.values())


def zero_log(log):
    """A log that was read and has nothing in it (core.mjs zeroLog): no commit, line, PR or test, and no branch that moved since the log before."""
    return bool(log) and log.get("taken") is True and not log.get("unknown") and not any(log.get(f) for f in ("commits_since_last", "tests_run", "lines_added", "lines_removed", "pr_number")) \
        and not (log.get("branch_exists") and log.get("moved"))


def counted_logs(state):
    base = (state.get("wait_cleared") or {}).get("ts", state["stage_since"])
    stayed = state.get("build_stayed")
    return [l for l in visit_logs(state) if l.get("taken") and not l.get("unknown") and not l.get("held") and not l.get("waiting") and l["ts"] >= base and (stayed is None or l["ts"] > stayed)]


def stop_verdict(state, now, sh, again=24):
    """3.12 (rulings 25-11, provisional until the Human), the same rule as core.mjs stopVerdict, asked here first and there again at the write: -> (verdict, why). "stop": two zero logs, the second at least
    sh[1]-sh[0] h of building after the first, sh[2] h of building since the entry or the clear of a wait, no evidence since the first log. "stays": movement, the pair is spent. "not checked": no pair."""
    if state["stage"] != 2:
        return "early", "only a build in Building is stopped"
    if state.get("held") or state.get("waiting_on"):
        return "exempt", "a held or waiting row is never stopped"
    at, base = _elapsed(state, now), (state.get("wait_cleared") or {}).get("at", 0)
    if at - base < sh[2] * H:
        return "early", f"the decision is at {sh[2]} h of building"
    c = counted_logs(state)
    if len(c) < 2:
        return "not checked", "log 2 is missing" if c else "log 1 is missing"
    if c[-1]["at"] - c[0]["at"] < (sh[1] - sh[0]) * H:
        return "not checked", f"the logs are less than {sh[1] - sh[0]} h apart"
    ev, ev_at = (build_evidence(state) or [(None, 0)])[-1]               # whatever its date (the Human 25-11 08:50, line 32: the 3.12 verdict as 2cd7a68 had it), once (R9c)
    if not all(zero_log(l) for l in c):
        return "stays", "a log shows movement"
    if ev is not None and ev >= c[0]["ts"]:
        return "stays", "evidence since the first log"
    if isinstance(state.get("evidence_n"), int) and isinstance(c[1].get("n"), int) and state["evidence_n"] > c[1]["n"]:      # also dated before the first one (E2, PROVISIONAL)
        return "stays", "evidence recorded after the second log"
    if state.get("build_stayed") and ev is not None and at - ev_at < sh[2] * H:
        return "early", f"less than {sh[2]} h since the last evidence"
    lines = []
    if state.get("legacy") and not state.get("builder"):
        lines.append("imported, no builder")
    if state.get("pinned"):
        lines.append("pinned and stuck")
    if lines or (state.get("pr") or {}).get("state") == "open" or not state.get("builder"):
        return "kept", lines
    if state.get("stage_return") and now - state["stage_return"]["ts"] < again * H:
        return "kept", [f"sent back once in {again} h already: for the Head"]
    return "stop", f"no activity in both build logs, taken at {c[0]['at'] // H} h and {c[-1]['at'] // H} h of building (the two logs: {c[0]['ts']}, {c[-1]['ts']})"


def log_due(state, now, sh):
    """Is a log of this build owed at `now`? The first sh[0] h of building after the entry (or the clear of a wait, or the last evidence once the row has stayed, S2); the second sh[1]-sh[0] h after the first."""
    logs = visit_logs(state)
    if state["stage"] != 2 or state.get("held") or state.get("waiting_on") or (logs and logs[-1]["ts"] >= now):
        return False
    c, at = counted_logs(state), _elapsed(state, now)
    if c:
        gap = (sh[1] - sh[0]) * H
        return c[-1]["at"] - c[0]["at"] < gap <= at - c[0]["at"]
    base = (state.get("wait_cleared") or {}).get("at", 0)
    if state.get("build_stayed") is not None:
        base = max(base, next((e[1] for e in reversed(build_evidence(state)) if e[0] <= now), 0))      # R9c: what is dated ahead starts no pair before its date
    return at - base >= sh[0] * H


def _said(e):
    try:
        return str(e)[:120].encode("utf-8", "backslashreplace").decode("utf-8")
    except Exception:  # noqa: BLE001
        return type(e).__name__


def _not_checked(why):
    return {"kind": "BUILD_LOG", "taken": False, "reason": why}


def _wrong_field(ev):
    """-> the first of the log's fields that the machine would refuse (core.mjs BUILD_LOG), or None."""
    def num(v, least):
        return isinstance(v, int) and not isinstance(v, bool) and v >= least
    if not isinstance(ev.get("branch_exists"), bool):
        return "branch_exists"
    for f in ("commits_since_last", "lines_added", "lines_removed", "tests_run"):
        if not num(ev.get(f), 0):
            return f
    if "pr_number" not in ev or not (ev["pr_number"] is None or num(ev["pr_number"], 1)):
        return "pr_number"
    b = ev.get("branch_ts")
    return None if b is None or (isinstance(b, int) and not isinstance(b, bool)) else "branch_ts"


def look_event(look, ticket):
    """-> the BUILD_LOG event of one look. Whatever the look gives that cannot be read or stored is 'not checked' with the reason."""
    try:
        got = look(ticket)
        if got is None:
            return _not_checked("the check could not be read")
        if not isinstance(got, dict):
            return _not_checked(f"the check gave {type(got).__name__}, not the fields of a log")
        bad = envelope.unstorable(got)
        if bad:
            return _not_checked(f"the check gave what cannot be stored: {bad}")
        ev = {k: v for k, v in got.items() if k in (*LOG_FIELDS, "branch_ts", "taken", "reason")} | {"kind": "BUILD_LOG"}      # its own fields and no others
        if ev.get("taken") is False and not (isinstance(ev.get("reason"), str) and kept_text(ev["reason"])):
            return _not_checked("the check gave no reason in words")
        wrong = _wrong_field(ev) if ev.get("taken") is not False else None
        if wrong:
            return _not_checked(f"the check gave {wrong} that is missing or no such value")
        return ev
    except Exception as e:  # noqa: BLE001
        return _not_checked(f"the check failed: {_said(e)}")


def collect_logs(con, now, look, engine=None, hours=None):
    """The log checks of the builds (signed CI): for each build that owes one, look(ticket) -> the six fields and branch_ts, or None when it could not be read (recorded as not checked and tried again at
    the next sweep, S7; one bad look is that ticket's alone). Run AFTER run_once: a decision never rests on a log of its own sweep (C9)."""
    from . import ledger
    sh = (hours if hours is not None else file_stage_hours()).get(2)
    res = {"accepted": 0, "duplicate": 0, "rejected": 0}
    if sweep_rests(con, res):
        return res
    for r in con.execute("SELECT ticket, snapshot FROM tickets WHERE stage = 2 ORDER BY ticket").fetchall() if sh else []:
        snap = _as_its_log_makes_it(con, r, engine, res)
        st = view(snap)
        if snap is None or st.get("closed") or not log_due(st, now, sh):
            continue
        env = {"ticket": r["ticket"], "event": look_event(look, r["ticket"]), "signed_by": "CI", "order_ref": f"CI-LOG-{r['ticket']}-{st['stage_since']}-{now}", "ts": now}
        if sweep_rests(con, res):      # a pause that landed while it was looked at
            return res
        try:
            got = ledger.submit(con, env, engine, now)
        except Exception as e:  # noqa: BLE001  (nothing was written. A look the machine chokes on is not checked; when the engine itself is down this second write raises too)
            got = ledger.submit(con, dict(env, event=_not_checked(f"the check could not be recorded: {_said(e)}")), engine, now)
        res[got["status"]] += 1
    return res


D = 24 * H
HOLD_LINE_AFTER_H = 72                                                  # A21: a hold older than this sends the Head one line a day (core.mjs HOLD_LINE_AFTER_H)


def daily_lines(ticket, state, now):
    """A21 / DECISIONS 57 (Jarvis 26-11 03:28): a pin past its expiry, and a hold older than 72 h, stays in force (nothing here ends it) and sends the Head one line a day.
    The day is whole days since the expiry (since hold + 72 h for a hold); the day told is kept on the pin, and the order_ref names the pin and the day, not the stay: one line a day, not one a sweep."""
    out = []
    p = state.get("pinned")
    if p and isinstance(p.get("expires"), int) and now >= p["expires"]:
        day = (now - p["expires"]) // D
        if day > p.get("told_day", -1):
            out.append(_line_env(ticket, "PIN_EXPIRED", now, f"{p.get('ts')}-day{day}", day=day, pin_ts=p.get("ts"), expires=p["expires"]))
    h = state.get("held")
    if h and isinstance(h.get("since"), int) and now >= h["since"] + HOLD_LINE_AFTER_H * H:      # A21: a hold older than 72 h, the same count kept on the hold itself
        day = (now - h["since"] - HOLD_LINE_AFTER_H * H) // D
        if day > h.get("told_day", -1):
            out.append(_line_env(ticket, "HOLD_OLD", now, f"{h['since']}-day{day}", day=day, hold_since=h["since"], hours=(now - h["since"]) // H, why=h.get("why") or h.get("reason")))
    return out


def _line_env(ticket, kind, now, key, **payload):
    return {"ticket": ticket, "event": dict({"kind": kind, "scheduler": 1}, **payload), "signed_by": "Scheduler", "ts": now, "order_ref": f"SCHED-{ticket}-{kind}-{key}"}      # no since, no stage: of the pin / hold, not of the stay


def due(ticket, state, now, timers=None, hours=None, stall=None, again=None):
    """-> the envelopes this ticket is owed at `now` (a list, possibly empty). Pure: no I/O, no clock."""
    t = timers or file_timers()
    if not state or not state.get("exists") or state.get("closed"):
        return []                                                       # a closed ticket has no clock
    if state.get("held"):
        return daily_lines(ticket, state, now)                          # a hold pauses every clock; the A21 pin and hold lines still go
    out = []
    stage, el = state["stage"], _elapsed(state, now)
    f = state["flags"]
    waiting = work_state_of(state) == "waiting_on"                        # 3.13: a wait is exempt from the stage 0 and 1 (re)assignment and from the stage 2 stop (a hold never gets here)
    sh = (hours if hours is not None else file_stage_hours()).get(stage)
    if sh is not None:                                                  # a ruled stage: three steps at fixed hours, the highest due step that has not been done
        done = f.get("sched_step", -1)
        every = stage in (4, 5, 6) and sh[0] > 0                        # 3.5 (Wanda 26-11 09:53, PROVISIONAL): Merged's first check at sh[0] h is 'check every sh[0] h' (4, 8, 12 ...); 3.4's
        step = max((i for i in range(1 if every else 0, 2 if stage == 2 else 3) if el >= sh[i] * H), default=None)      # stages 4 and 5 read the same; stage 3's Hour 0 (D2) is one check
        if stage == 2 and el >= sh[2] * H:
            step = None                                                 # past the reviews: what is said now is the decision
        if step is not None and step > done:
            if stage == 2:                                              # Building: review of build output, second review, then stop and send it back to Ready to build
                out.append(_env(ticket, state, "DEEP_DIVE", now, hours=el // H, step=step, _key=f"step{step}"))
            elif step == 0:
                out.append(_env(ticket, state, "STUCK_CHECK", now, hours=el // H, step=step, _key="step0"))
            else:
                out.append(_env(ticket, state, "STUCK_ALERT", now, level="alert" if step == 1 else "super", stage=stage, hours=el // H, step=step, _key=f"step{step}"))
        n = every and check_step(state, el, now, sh[0] * H)
        if n:                                                           # the check is the stage's step 0 (its first hour), said at each sh[0] h; listed after the alert, as at stages 4 and 5
            out.append(_env(ticket, state, "STUCK_CHECK", now, hours=el // H, step=0, _key="step0" if n == 1 else n))      # the first keeps its old key
        if stage == 2:
            read, base = build_evidence(state), (state.get("wait_cleared") or {}).get("at", 0)
            # R9c: the first sweep that reads evidence dated past it says so, once; the machine counts it from here (EVIDENCE_READ, PROVISIONAL, Wanda 26-11 03:41). READING: a sweep reads the
            # evidence of the 3.12 rule when it asks the rule, from sh[2] h of building on, not held or waiting (stop_verdict's 'early' and 'exempt'); before that no decision rests on it
            if read and read[-1][0] > now and not state.get("waiting_on") and el - base >= sh[2] * H:
                out.append(_env(ticket, state, "EVIDENCE_READ", now, row=ticket, evidence_ts=read[-1][0], sweep_ts=now, _key=f"read{read[-1][0]}-{state.get('evidence_n')}"))
            verdict, why = stop_verdict(state, now, sh, (again if again is not None else file_return_again()) or 24)
            told, last = state.get("build_told") or [], (visit_logs(state) or [{}])[-1].get("ts", 0)
            if verdict == "stop":
                out.append(_env(ticket, state, "STAGE_RETURN", now, reason=why, _key=f"stop{last}"))
            elif verdict == "stays":
                out.append(_env(ticket, state, "BUILD_STAYS", now, why=why, _key=f"stays{last}"))
            elif verdict == "not checked" and "not checked" not in told:
                out.append(_env(ticket, state, "BUILD_NOT_CHECKED", now, why=why, hours=el // H, _key="notchecked"))
            elif verdict == "kept":
                out.extend(_env(ticket, state, "BUILD_KEPT", now, line=x, hours=el // H, _key=f"kept-{x}") for x in why if x not in told)
    elif stage == 0:
        if not waiting and el >= t["stage0_assign_after_h"] * H and f.get("assign_fde_ts", 0) < state["stage_since"]:
            out.append(_env(ticket, state, "UNASSIGNED_ALERT", now, hours=el // H))
    elif stage == 1:
        if now - max(f.get("last_balance_ts", 0), state["stage_since"]) - f.get("paused_since_balance", 0) >= t["balance_every_h"] * H:
            out.append(_env(ticket, state, "BALANCE_COUNT", now, _key=(now - state["stage_since"]) // (t["balance_every_h"] * H)))
        if not waiting and not f.get("ready_escalated") and ready_quiet(state, now) >= t["stage1_escalate_after_h"] * H:      # R4
            out.append(_env(ticket, state, "READY_ESCALATED", now, hours=ready_quiet(state, now) // H))
    elif stage == 2:
        last = max(f.get("last_deep_dive_ts", 0), state["stage_since"])
        if now - last >= t["deep_dive_every_h"] * H:
            n = (now - state["stage_since"]) // (t["deep_dive_every_h"] * H)
            out.append(_env(ticket, state, "DEEP_DIVE", now, hours=el // H, _key=n))      # no stop without the ruled hours: the stop needs its two logs (3.12)
    elif 3 <= stage <= 6:
        if el >= t["super_alert_after_h"] * H:
            if f.get("stuck_level") != "super":
                out.append(_env(ticket, state, "STUCK_ALERT", now, level="super", stage=stage, hours=el // H, _key="super"))
        elif el >= t["alert_after_h"] * H:
            if f.get("stuck_level") not in ("alert", "super"):
                out.append(_env(ticket, state, "STUCK_ALERT", now, level="alert", stage=stage, hours=el // H, _key="alert"))
        n = check_step(state, el, now, t["check_every_h"] * H)       # 3.4, the same reading as 3.5 (Wanda 26-11 09:53): at each 4 h of the stay, not 4 h after the last check
        if n:
            out.append(_env(ticket, state, "STUCK_CHECK", now, hours=el // H, _key=n))
    if not any(e["event"]["kind"] == "STAGE_RETURN" for e in out):      # the row is leaving this stage in this sweep: nothing more is said about it here
        out.extend(stalled_and_chase(ticket, state, now, stall))
    out.extend(daily_lines(ticket, state, now))
    cut = f.get("cut")                                                  # 3.6: a cut started and not completed for 6 h (the start and the end are facts from the Head: CUT_STARTED / CUT_DONE)
    if cut and not cut.get("done") and not cut.get("alerted") and stage >= 6 and now - cut["started"] - cut.get("paused", 0) >= t["cut_alert_after_h"] * H:      # N4(b): held time off the cut clock (core.mjs endHold); a held row never gets here
        out.append(_env(ticket, state, "CUT_ALERT", now, hours=(now - cut["started"]) // H, cut=cut["id"], _key=f"{cut['id']}-{cut['started']}"))      # D8: the same name started again is another cut
    return out


def _who(x):
    return str("" if x is None else x).strip().lower()


def balance(states, timers=None, fdes=()):
    """The 4-hourly build balance: tickets in build (stage 2) per FDE against the target. -> {"per_fde": {...}, "gap": [...], "waiting": n}.
    `fdes`: FDEs to name even with no row in build (0, the whole target as the gap); none here by default. The sweep (run_once) passes FDE_ROSTER (SEC11, PROVISIONAL, ALAN)."""
    t = timers or file_timers()
    target = 10
    per = {}
    waiting = 0
    for st in states:
        if not st or not st.get("exists") or st.get("closed"):
            continue
        if st["stage"] == 2 and st.get("builder"):
            per[st["builder"]["actor"]] = per.get(st["builder"]["actor"], 0) + 1
        elif st["stage"] == 1:
            waiting += 1
    for a in fdes:                                                        # SEC11: a listed name in other letters is the FDE with the row (core.mjs:48 who())
        if not any(_who(b) == _who(a) for b in per):
            per[a] = 0
    gap = {a: target - n for a, n in sorted(per.items()) if n < target}
    return {"per_fde": dict(sorted(per.items())), "below_target": gap, "waiting_in_stage_1": waiting, "target": target, "range": [10, 15]}


def balance_line(ticket, rep):
    """3.2: the BALANCE_COUNT report line with the count: each FDE's rows in build, the gap below the target, over the range; the Head fills the gap from stage 1."""
    target, (lo, hi) = rep["target"], rep["range"]
    parts = []
    for a, n in rep["per_fde"].items():
        if a in rep["below_target"]:
            parts.append(f"{a} {n} ({rep['below_target'][a]} below target {target})")
        elif n > hi:
            parts.append(f"{a} {n} (over {hi})")
        else:
            parts.append(f"{a} {n}")
    ask = "Head, fill the gap from stage 1" if rep["below_target"] else "no FDE below target"
    return (line({"kind": "BALANCE_COUNT"}, ticket) + f": in build per FDE (target {target}, range {lo} to {hi}): {', '.join(parts) or 'no FDE has a row in build'}; "
            f"{rep['waiting_in_stage_1']} in stage 1: {ask}")


def stored_count(rep):
    """3.2 (Lang F3, 26-11): what the sweep keeps in the BALANCE_COUNT event, the count as it was at the sweep (the gap is made from it when the line is read)."""
    return {"per_fde": dict(rep["per_fde"]), "waiting_in_stage_1": rep["waiting_in_stage_1"], "target": rep["target"], "range": list(rep["range"])}


def _whole(v, least=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= least


def stored_balance_line(ticket, event, fdes=()):
    """3.2: the line of one BALANCE_COUNT event from the count stored in it, never from the rows now, and never from a list given now.
    `fdes` is kept and IGNORED: under SEC11 A a read-time fdes= adds no names to a stored line; the sweep applies the roster (Wanda 26-11 09:12, WO-M22920, PROVISIONAL with SEC11).
    An event stored before the count was kept, or with a count that cannot be read, says so: not checked."""
    c = event.get("count")
    if c is None:
        return line({"kind": "BALANCE_COUNT"}, ticket) + ": the count is not in this event (stored before the count was kept): not checked"
    per = c.get("per_fde") if isinstance(c, dict) else None
    rng = c.get("range") if isinstance(c, dict) else None
    if not (isinstance(per, dict) and all(_whole(n) for n in per.values()) and _whole(c.get("waiting_in_stage_1")) and _whole(c.get("target"), 1)
            and isinstance(rng, list) and len(rng) == 2 and all(_whole(x) for x in rng)):
        return line({"kind": "BALANCE_COUNT"}, ticket) + ": the count in this event cannot be read: not checked"
    per = dict(sorted(per.items()))                                       # the stored count only: fdes= adds nothing (SEC11 A, Wanda 26-11 09:12)
    rep = {"per_fde": per, "below_target": {a: c["target"] - n for a, n in per.items() if n < c["target"]}, "waiting_in_stage_1": c["waiting_in_stage_1"], "target": c["target"], "range": rng}
    return balance_line(ticket, rep)


def cut_alert(cut_started_ts, cut_done, now, timers=None):
    """Stage 7 (Released) rule: alert after 6 h of a cut that has not completed. -> a report line dict or None. The cut start is a fact from outside."""
    t = timers or file_timers()
    if cut_done or cut_started_ts is None:
        return None
    if now - cut_started_ts >= t["cut_alert_after_h"] * H:
        return {"level": "alert", "to": "Head", "text": f"the cut started {(now - cut_started_ts) // H} h ago and has not completed"}
    return None


BUILD_LEADS = ("cap", "banner", "stark")      # the leads who build (core.mjs LEADS names every lead; these three hold build queues)
FDE_ROSTER = ("cap", "banner", "stark")       # SEC11, PROVISIONAL, ALAN (Wanda 26-11 07:37): the default roster of the 3.2 count, named as 0 with no row in build; the spelling of BUILD_LEADS and core.mjs LEADS (lower case)
QUEUE_LIMIT = 10                              # a lead with this many rows in stages 1-2 is full (Human, 24-11 section 11)


def lead_load(states, leads=BUILD_LEADS):
    """Rows in stage 1 or 2 owned by each build lead: {lead: n}. `states` are ticket contexts. A row without an owner counts for nobody."""
    load = {l: 0 for l in leads}
    for st in states:
        if st and st.get("exists") and not st.get("closed") and st.get("stage") in (1, 2) and (st.get("owner") or "").lower() in load:
            load[st["owner"].lower()] += 1
    return load


def lightest_lead(load, limit=QUEUE_LIMIT):
    """3.1 and 3.11: the lead with the fewest rows in stages 1-2 (ties: the order of BUILD_LEADS), or None when every lead is at the limit or over (then the row is escalated)."""
    open_ = [(n, i, l) for i, (l, n) in enumerate(load.items()) if n < limit]
    return min(open_)[2] if open_ else None


def assign_line(ticket, hours, load, limit=QUEUE_LIMIT):
    """The 3.1 report line: assign now, to the lightest lead; when all are full it says so and escalates."""
    lead = lightest_lead(load, limit)
    if lead is None:
        return f"ticket {ticket}: {hours} h in stage 0 without an FDE: every lead has {limit} or more rows in stages 1-2 ({', '.join(f'{l} {n}' for l, n in load.items())}): ESCALATE to wanda"
    return f"ticket {ticket}: {hours} h in stage 0 without an FDE: assign {lead} now (lightest load: {load[lead]} rows in stages 1-2)"


def line(event, ticket, stage=None):
    """3.7: the one report line of a scheduler event (never silent). `event` is the stored event dict. -> text."""
    k, h = event.get("kind"), event.get("hours", "?")
    return {
        "UNASSIGNED_ALERT": f"ticket {ticket}: {h} h in stage 0 without a builder: Head, assign an FDE now",
        "STUCK_ALERT": f"ticket {ticket}: stuck {h} h in stage {event.get('stage')}: {'SUPER ALERT to the Head' if event.get('level') == 'super' else 'alert'}",
        "STALLED": f"ticket {ticket}: stalled, no evidence for {h} h",
        "CHASE": f"ticket {ticket}: chase, no build output for {h} h",
        "STUCK_CHECK": f"ticket {ticket}: check, {h} h in this stage",
        "BALANCE_COUNT": f"ticket {ticket}: waiting in stage 1 for a builder (build balance count)",
        "READY_ESCALATED": f"ticket {ticket}: {h} h in Ready to build with no builder and no activity: ESCALATE to wanda (nothing holds the row)",
        "DEEP_DIVE": f"ticket {ticket}: deep dive at {h} h in stage 2",
        "BUILDER_RELEASED": f"ticket {ticket}: builder released ({event.get('reason', 'no activity')}); the row returns to stage 1 with the evidence",
        "STAGE_RETURN": f"ticket {ticket}: build stopped ({event.get('reason')}); builder and owner released, the row returns to stage 1; park the branch (keep it, delete nothing)",
        "BUILD_NOT_CHECKED": f"ticket {ticket}: Head: build NOT CHECKED at {h} h ({event.get('why')}); the build is not stopped, the decision is the Head's",
        "BUILD_KEPT": f"ticket {ticket}: {'Head: ' if event.get('line') != 'pinned and stuck' else ''}not stopped at {h} h of building: {event.get('line')}",
        "EVIDENCE_READ": f"ticket {ticket}: evidence dated ahead ({event.get('evidence_ts')}) is read at this sweep ({event.get('sweep_ts')}): the build clock counts it from the sweep",
        "BUILD_STAYS": f"ticket {ticket}: the build stays ({event.get('why')}): the next decision needs two fresh logs",
        "SWEEP_PAUSED": f"ticket {ticket}: Head: the SWEEP IS PAUSED: {len(event.get('rows') or [])} rows refused or escalated within {event.get('window_h')} h ({', '.join(event.get('rows') or [])}); "
                        f"nothing is sent until {' or '.join(event.get('resumed_by') or [])} signs SWEEP_RESUMED on this row",
        "PIN_EXPIRED": f"ticket {ticket}: Head: the pin is past its expiry ({event.get('day', '?')} d) and still holds; it ends only by UNPIN",
        "HOLD_OLD": f"ticket {ticket}: Head: on hold for {h} h ({event.get('why') or 'no reason recorded'}) and still held; it ends only by a signed clear",
        "CUT_ALERT": f"ticket {ticket}: the cut {event.get('cut')} started {h} h ago and has not completed: alert to the Head",
    }.get(k, f"ticket {ticket}: scheduler event {k}")


def report_lines(con, since_seq=0, now=None, fdes=()):
    """3.7: one line for each scheduler event after `since_seq`, in order: [(seq, ticket, text)]. The events are the report: nothing is alerted without an event and nothing is silent.
    3.1: an UNASSIGNED_ALERT line names the lead to assign at once, from the load now. 3.2: a BALANCE_COUNT line carries the count stored in the event at the sweep (Lang F3, 26-11); `fdes` is kept and ignored (SEC11 A, Wanda 26-11 09:12: a read-time list adds no names).
    8.1 (Lang NO on 6a3ee89, point 7): every read is a read API call (readapi.scheduler_events, states, state); no SQL here."""
    out = []
    load = None
    for e in readapi.scheduler_events(con, since_seq):
        ev, t = e["event"], e["ticket"]
        if ev.get("kind") == "UNASSIGNED_ALERT":
            if load is None:
                load = lead_load(readapi.states(con))
            text = assign_line(t, ev.get("hours", "?"), load)
        elif ev.get("kind") == "BALANCE_COUNT":
            text = stored_balance_line(t, ev, fdes)
        else:
            text = line(ev, t)
        st = readapi.state(con, t)
        out.append((e["seq"], t, text + ((pin_text(st, now) + void_text(st)) if st is not None else "")))
    return out


def escalation_lines(con, since_seq=0, now=None):
    """3.7 (ruling of the box owner 26-11 13:47, PROVISIONAL): ONE line for each open escalation of readapi.escalations that has no Scheduler event of its own (a loop cap hit, the second
    return 5->4), at the seq of the event whose fold set it, after `since_seq`, in seq order: [(seq, ticket, text)]. A ready escalation is not here: READY_ESCALATED is its own
    Scheduler event, so its line is report_lines'. report_lines stays Scheduler events only; readapi.report (/api/report) merges the two in time order.
    8.1: every read is a read API call (readapi.escalations, state, history, fold_steps); no SQL here."""
    out = []
    for e in readapi.escalations(con):
        if e["kind"] == "ready":                                            # READY_ESCALATED is its own Scheduler event: its line is report_lines' (no double)
            continue
        seq = escalation_seq(con, e)
        if seq > since_seq:
            st = readapi.state(con, e["ticket"])
            out.append((seq, e["ticket"], escalation_line(e, st or {}) + ((pin_text(st, now) + void_text(st)) if st is not None else "")))
    return sorted(out, key=lambda x: x[0])


def loop_cap(stage, folder=None):
    """The cap of the loop of `stage` in the rule files now (the escalation keeps no cap of its own), or "?"."""
    return next((lp.get("cap") for lp in ((b or {}).get("loop") for b in _rs.load_all(folder).values()) if isinstance(lp, dict) and lp.get("stage") == stage), "?")


def escalation_line(e, s):
    """3.7: the one report line of an escalation that is a flag set inside another event's fold. `e` is a row of readapi.escalations (kinds loop and back_to_4_from_5), `s` its row's state."""
    if e["kind"] == "loop":
        L = e["loop_stage"]
        esc = ((s.get("loops") or {}).get(str(L)) or {}).get("escalated") or {}
        return f"ticket {e['ticket']}: ESCALATED to {e['to']}: the loop of stage {L} ({STAGE_NAMES.get(L, '?')}) hit its cap: attempt {esc.get('at_attempt', '?')}, cap {loop_cap(L)}: {e['why']}"
    return f"ticket {e['ticket']}: ESCALATED to {e['to']}: {e['why']}"


def _holds_it(state, e):
    s = view(state) if state else {}
    if e["kind"] == "loop":
        got = ((s.get("loops") or {}).get(str(e["loop_stage"])) or {}).get("escalated") or {}
        return got.get("since") == e["since_ts"]
    return ((s.get("flags") or {}).get("escalated") or {}).get("ts") == e["since_ts"]


def escalation_seq(con, e, engine=None):
    """The seq of the event whose fold set the escalation `e`: the one event of its row at its time, or, when more than one event of the row has that time, the first after which the row
    holds it (the row's log folded again up to there); the row's last event when none has that time. 8.1: reads through the read API only (readapi.history, readapi.fold_steps)."""
    h = readapi.history(con, e["ticket"])
    seqs = [x["seq"] for x in h if x["ts"] == e["since_ts"]]
    if len(seqs) == 1:
        return seqs[0]
    if not seqs:
        return h[-1]["seq"] if h else 0
    return next((q for q, st in readapi.fold_steps(con, e["ticket"], seqs[-1], engine) if q in seqs and _holds_it(st, e)), seqs[-1])


def report_states(con, since_seq=0, now=None):
    """8.6 (design 10.2): the 3.7 report with each row's "Stage · work-state" and reason now, beside its line, whose text stays as report_lines makes it: [(seq, ticket, text, shown)].
    `shown` is None only for a ticket the read API does not know. Read through the read API only (8.1)."""
    return [(q, t, x, (lambda st: None if st is None else work_text(st))(readapi.state(con, t))) for q, t, x in report_lines(con, since_seq, now)]


def file_breaker(folder=None):
    """Item 6: BUILDER.json `circuit_breaker`: {n, window_h, resumed_by}, or None = OFF."""
    return (_rs.load_all(folder).get("BUILDER") or {}).get("circuit_breaker")


def sweep_rests(con, res):
    """Is the sweep paused? Then `res` names the rows that carry the open pauses. Whatever the files say now: a pause ends by a signed SWEEP_RESUMED and by nothing else."""
    carriers = [r["ticket"] for r in readapi.sweep_paused(con)]
    if carriers:
        res["paused"] = carriers
    return bool(carriers)


def breaker_rows(con, now, window_h):
    """{row: the last time in the window} of every row of the ledger with a refused write (`rejected`) or an open escalation (readapi.escalations) in the last window_h hours, and after the last resume."""
    floor = now - window_h * H
    for r in con.execute("SELECT snapshot FROM tickets WHERE snapshot LIKE '%sweep_resumed%'"):
        back = view(json.loads(r["snapshot"]))["flags"].get("sweep_resumed")
        if back:
            floor = max([floor, *(t for t in (back["paused"], back["ts"]) if t <= now)])      # the later of the two times; one that is still to come is no time (a resume typed ahead counts from its pause)
    hits = {r["ticket"]: r["ts"] for r in con.execute("SELECT ticket, max(ts) AS ts FROM rejected WHERE ts > ? AND ts <= ? AND ticket IN (SELECT ticket FROM tickets) GROUP BY ticket", (floor, now))}
    for e in readapi.escalations(con):
        if e["kind"] == "ready":                                            # R4: a line; a queue does not pause the sweep (READING)
            continue
        if floor < e["since_ts"] <= now:
            hits[e["ticket"]] = max(hits.get(e["ticket"], 0), e["since_ts"])
    return hits


def trip(con, now, engine, res):
    """Item 6: n different rows in the window -> SWEEP_PAUSED, signed by the Scheduler, on the row that came last (a fleet fact has no row of its own and `events` is one log per ticket). The machine asks the
    numbers again at the write. Does nothing when the breaker is off."""
    from . import ledger
    b = file_breaker()
    if not b or readapi.sweep_paused(con):      # (another sweep paused while this one ran: one pause, not two)
        return
    hits = breaker_rows(con, now, b["window_h"])
    if len(hits) < b["n"]:
        return
    rows = sorted(con.execute("SELECT ticket, snapshot FROM tickets").fetchall(), key=lambda r: (hits.get(r["ticket"], 0), r["ticket"]), reverse=True)
    ticket, snap = next(((r["ticket"], s) for r in rows for s in [_as_its_log_makes_it(con, r, engine, {})] if s is not None), (None, None))      # (a row that is stopped takes no pause, R2: the next one carries it)
    if snap is None:
        return
    env = _env(ticket, view(snap), "SWEEP_PAUSED", now, n=b["n"], window_h=b["window_h"], resumed_by=b["resumed_by"], rows=sorted(hits), _key=now)
    for k in ("since", "stage"):
        env["event"].pop(k, None)                                       # a fleet fact is of no row's stay: it lands on a held row too
    res["emitted"] += 1
    res[ledger.submit(con, env, engine, now)["status"]] += 1


def _as_its_log_makes_it(con, r, engine, res):
    """The stored state of a row, or, for one frozen by older code, its log folded again (the sweep looks at it as the write does). None: the row is damaged or its log does not fold (R2): listed, nothing is sent to it."""
    from . import ledger
    snap = json.loads(r["snapshot"])
    if isinstance(snap, dict) and snap.get("status") == "error":
        try:
            snap = ledger.current(con, r["ticket"], engine or ledger.default_engine())
        except Rejected:
            snap = None
    if not isinstance(snap, dict):
        res.setdefault("frozen", []).append(r["ticket"])
        return None
    return snap


def run_once(con, now, engine=None, between=None):
    """Read every ticket row, ask `due`, submit each envelope through the ledger. -> {"emitted": n, "accepted": n, "duplicate": n, "rejected": n}.
    Running it twice with the same `now` accepts nothing new the second time.
    Item 6: the breaker is asked before the sweep and again after it (what the sweep itself was refused counts at once); a paused sweep emits nothing and says so in "paused"."""
    from . import ledger
    res = {"emitted": 0, "accepted": 0, "duplicate": 0, "rejected": 0}
    trip(con, now, engine, res)
    if sweep_rests(con, res):
        return res
    rows = []
    for r in con.execute("SELECT ticket, snapshot FROM tickets ORDER BY ticket").fetchall():
        snap = json.loads(r["snapshot"])
        if not (isinstance(snap, dict) and {"status", "value", "context"} <= snap.keys() and isinstance(snap["context"], dict)):      # a damaged row (no machine snapshot: getPersistedSnapshot has status, value, context): listed, nothing is sent to it, the others are swept
            res.setdefault("frozen", []).append(r["ticket"])
            continue
        snap = _as_its_log_makes_it(con, r, engine, res)                   # frozen by older code: the row as its log makes it, as the write does; None: its log no longer folds (R2), listed
        if snap is None:
            continue
        rows.append((r["ticket"], view(snap)))
    count = None                                                          # 3.2 (Lang F3, 26-11): the count of this sweep, once, from the rows it read; kept in each BALANCE_COUNT it sends
    for ticket, st in rows:
        if st.get("exists") and not st.get("closed") and dated_ahead(st, now):
            res.setdefault("ahead", []).append(ticket)                    # listed: 'evidence dated ahead', it does not count
        envs = due(ticket, st, now)
        for env in envs:
            if env["event"]["kind"] == "BALANCE_COUNT":
                count = count or stored_count(balance([s for _, s in rows], fdes=FDE_ROSTER))      # SEC11 (PROVISIONAL, ALAN, Wanda 26-11 07:37): the default roster, stored in the count
                env["event"]["count"] = count
        if between is not None:
            between()                                                     # (a test's seam: a fact that lands between the read and the write; the machine asks the rule again at the write)
        if envs and sweep_rests(con, res):      # a pause that landed while this sweep runs (another sweep's) stops it here
            return res
        for env in envs:
            res["emitted"] += 1
            res[ledger.submit(con, env, engine, now)["status"]] += 1
    trip(con, now, engine, res)
    sweep_rests(con, res)
    return res
