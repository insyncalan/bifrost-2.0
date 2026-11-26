"""P3 (Bifrost 2.0, design "The loop and the hourly sweep"): the hourly sweep. ONE rules file (engine/rules/sweep.json, one row per stage per rung: stage, hour, gather, act,
verify, action) drives every HOURLY_TICK. The sweep never writes: it opens the ledger read-only, and hands back envelopes for Dum-E (bifrost/dume.py), the one writer.
Hours count from the stage clock (the rules file names the events that start it). An hour with no row is logged "waiting". A rung of a fixed hour that was missed (an outage)
is made up at the next sweep, in order. A held row gets no rung, only one "held N days" line a day. Stages with no row (1 Ready for Build, 6, 7) get nothing.
Escalations: an ESCALATED envelope names who (`to`) and who is told live (`live`, Jarvis only); the rest reach Wanda through the retro feed file (cut 04:00 Dubai).
Measures the sweep cannot read from the ledger (build progress, the merge queue, the cut) come from the `measure(ticket, name)` function of the caller; None = not checked."""
import datetime
import json
import os
import sqlite3
import sys
import urllib.parse
from pathlib import Path

from .roles import LEDGER_ROLES

H, DAY = 3600, 86400
RULES = Path(__file__).resolve().parent.parent / "rules" / "sweep.json"
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
STAGES = (0, 2, 3, 4, 5)
GATHER = ("none", "build_progress", "checks", "merge_queue", "cut")
ROW_FIELDS = ("stage", "hour", "gather", "act", "verify", "action")


def _whole(v, low=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


# ---- verify: a rule, never an opinion. -> (True pass | False fail | None not checked, details for the log)

def _always(ctx):
    return True, {}


def _never(ctx):
    return False, {}


def _movement(ctx):
    """Design, "Build progress": more named tests pass than at the last log; new commits count when that number has not changed."""
    cur, prev = ctx["gathered"], ctx["last_measure"]
    if not isinstance(cur, dict) or not isinstance(prev, dict):
        return None, {}
    try:
        tests, commits = cur["tests_passing"] - prev["tests_passing"], cur["commits"]
    except (KeyError, TypeError):
        return None, {}
    moved = tests > 0 or commits > 0
    return moved, {"movement": {"tests_passing": tests, "commits": commits, "moved": moved}}


def _blocking_checks(ctx):
    checks = ctx["state"].get("checks")
    if not isinstance(checks, dict):
        return None, {}
    return all(c.get("result") is not None for c in checks.values() if c.get("blocking")), {}


def _done_check(ctx):
    got = ctx["state"].get("done_check")
    return (None if got is None else got == "pass"), {}


def _cut(ctx):
    g = ctx["gathered"]
    if not isinstance(g, dict):
        return None, {}
    return not (g.get("cut_ran") and g.get("merge_in_cut") and ctx["state"].get("done_check") == "pass"), {}


VERIFY = {"always": _always, "never": _never, "left_stage": _never, "movement": _movement, "blocking_checks_have_result": _blocking_checks,
          "done_check_passes": _done_check, "not_left_out_of_a_cut": _cut}      # left_stage: the row is here, so it has not left


def load(path=None):
    """The rules file, checked whole: one bad row and nothing of it is used (ValueError)."""
    rules = json.loads(Path(path or RULES).read_text(encoding="utf-8"))
    bad, seen = [], set()
    if not isinstance(rules, dict) or not isinstance(rules.get("rungs"), list):
        raise ValueError("the rules file has no rungs list")
    for n, row in enumerate(rules["rungs"], 1):
        why = []
        if not isinstance(row, dict) or sorted(row) != sorted(ROW_FIELDS):
            bad.append(f"row {n}: the fields must be {', '.join(ROW_FIELDS)}")
            continue
        hour = row["hour"]
        if row["stage"] not in STAGES:
            why.append(f"stage {row['stage']!r} has no rungs")
        if not (_whole(hour) or (isinstance(hour, dict) and sorted(hour) == ["every", "from"] and _whole(hour["every"], 1) and _whole(hour["from"]))):
            why.append("hour must be a whole number from 0, or {every, from}")
        if row["gather"] not in GATHER:
            why.append(f"gather {row['gather']!r} is not known")
        if row["verify"] not in VERIFY:
            why.append(f"verify {row['verify']!r} is not known")
        if not (isinstance(row["act"], str) and row["act"]):
            why.append("act must be a word")
        action = row["action"]
        if not isinstance(action, dict) or set(action) - {"log", "pass", "fail"}:
            why.append("action holds log, pass, fail only")
        else:
            for side in ("pass", "fail"):
                a = action.get(side, {})
                if not isinstance(a, dict) or set(a) - {"event", "escalate", "ends", "once"} or any(r not in LEDGER_ROLES for r in a.get("escalate", [])):
                    why.append(f"action {side}: event, escalate (roles), ends, once")
        key = (row["stage"], json.dumps(hour, sort_keys=True))
        if key in seen:
            why.append("a second row for the same stage and hour")
        seen.add(key)
        bad += [f"row {n}: {w}" for w in why]
    if bad:
        raise ValueError("the rules file is refused: " + "; ".join(bad))
    return rules


def open_read_only(path):
    """The ledger, read-only: this connection cannot write, and the file is never made."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"the ledger file {path} is not there")
    uri = "file:" + urllib.parse.quote(os.path.abspath(path)) + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.execute("SELECT count(*) FROM ticket_state").fetchone()
    except sqlite3.OperationalError:                                   # a folder nobody can write in: no writer can be at work there either
        con.close()
        con = sqlite3.connect(uri + "&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    return con


def _rung(rows, stage, hour):
    exact = [r for r in rows if r["stage"] == stage and r["hour"] == hour and not isinstance(r["hour"], dict)]
    if exact:
        return exact[0]
    for r in rows:
        if r["stage"] == stage and isinstance(r["hour"], dict) and hour >= r["hour"]["from"] and (hour - r["hour"]["from"]) % r["hour"]["every"] == 0:
            return r
    return None


def _checks_view(state):
    """Each check as the panel shows it: its result; "not checked" where a blocking check has none; "not run" where one that never blocks (a Mac shard) has none."""
    checks = state.get("checks")
    if not isinstance(checks, dict):
        return None
    return {name: c.get("result") or ("not checked" if c.get("blocking") else "not run") for name, c in sorted(checks.items())}


def sweep(path, now, rules=None, measure=None):
    """One sweep at `now` (seconds). -> the envelopes for Dum-E, in order, none of them numbered. Writes nothing."""
    rules, now = rules or load(), int(now)
    rows, live_roles = rules["rungs"], rules.get("live", [])
    out = []
    con = open_read_only(path)
    try:
        for row in con.execute("SELECT ticket, stage, work_state, state, since FROM ticket_state ORDER BY ticket").fetchall():
            ticket, stage, state = row["ticket"], row["stage"], json.loads(row["state"])
            done = {r[0] for r in con.execute("SELECT source_id FROM event_log WHERE ticket = ? AND source = 'sweep'", (ticket,))}

            def make(sid, event, result=None):
                env = {"ticket": ticket, "source": "sweep", "source_id": sid, "event": event, "stage": stage, "actor": "sweep", "role": "Sweep", "ts": now}
                if result:
                    env["result"] = result
                out.append(env)

            if row["work_state"] == "hold":
                hold = state.get("hold") or {}
                since = hold.get("since") or row["since"]
                days = (now - since) // DAY
                sid = f"{ticket}:held:{since}:{days}"
                if days >= 1 and sid not in done:
                    make(sid, {"kind": "HELD_LINE", "days": days, "line": f"held {days} day{'s' if days != 1 else ''}: {hold.get('reason') or 'no reason given'}"})
                continue
            if stage not in STAGES or (stage == 0 and state.get("active_sprint") is not True):
                continue
            kinds = rules.get("clocks", {}).get(str(stage), [])
            clock = row["since"]
            if kinds:
                got = con.execute(f"SELECT MAX(ts) FROM event_log WHERE ticket = ? AND kind IN ({', '.join('?' for _ in kinds)})", [ticket, *kinds]).fetchone()[0]
                clock = got if got is not None else clock
            hour = (now - clock) // H
            if hour < 0:
                continue
            base = f"{ticket}:{stage}:{clock}"
            ended = any(s.startswith(base + ":") and s.endswith(":end") for s in done)
            last = con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind = 'BUILD_PROGRESS_MEASURED' AND ts >= ? ORDER BY id DESC LIMIT 1", (ticket, clock)).fetchone()
            last_measure = json.loads(last[0]).get("measures") if last else None
            fixed = sorted({r["hour"] for r in rows if r["stage"] == stage and not isinstance(r["hour"], dict) and r["hour"] < hour})
            for h in [*fixed, hour]:
                if f"{base}:{h}:tick" in done:
                    continue
                rung = None if ended else _rung(rows, stage, h)
                if rung is None:
                    if h == hour:
                        make(f"{base}:{h}:tick", {"kind": "HOURLY_TICK", "hour": h, "act": "waiting"})
                    continue
                name = rung["gather"]
                gathered = None if name == "none" else _checks_view(state) if name == "checks" else measure(ticket, name) if measure else None
                ok, more = VERIFY[rung["verify"]]({"state": state, "gathered": gathered, "last_measure": last_measure})
                result = None if rung["verify"] == "always" else "not checked" if ok is None else "pass" if ok else "fail"
                seen = dict({"hour": h}, **({"gathered": gathered} if name != "none" else {}), **more)
                make(f"{base}:{h}:tick", dict({"kind": "HOURLY_TICK", "act": rung["act"], "verify": rung["verify"]}, **seen), result)
                action = rung["action"]
                if action.get("log"):
                    make(f"{base}:{h}:{action['log']}", dict({"kind": action["log"], "measures": gathered}, **seen), "not checked" if gathered is None else result)
                    last_measure = gathered if gathered is not None else last_measure
                side = action.get("pass" if ok else "fail") if ok is not None else None
                if not side:
                    continue
                if side.get("event"):
                    make(f"{base}:{h}:{side['event']}" + (":end" if side.get("ends") else ""), dict({"kind": side["event"]}, **seen), None if ok else "fail")
                    ended = ended or bool(side.get("ends"))
                to = side.get("escalate") or []
                sid = f"{base}:{'once' if side.get('once') else h}:ESCALATED"
                if to and sid not in done:
                    make(sid, dict({"kind": "ESCALATED", "to": to, "live": [r for r in to if r in live_roles],
                                    "why": f"stage {stage}, hour {h}: {rung['verify']} {'passed' if ok else 'failed'}"}, **seen))
                    done.add(sid)
    finally:
        con.close()
    return out


def feed_cut(ts):
    """The next 04:00 Dubai after `ts`: the cut that closes the retro day `ts` is in (the retro is at 05:00)."""
    d = datetime.datetime.fromtimestamp(int(ts), DUBAI)
    cut = int(d.replace(hour=4, minute=0, second=0, microsecond=0).timestamp())
    return cut if cut > ts else cut + DAY


def retro_feed(path, cut, out):
    """Write Wanda's daily retro feed: every escalation in the ledger of the 24 hours before `cut`, one JSON line each, in the order written. -> the number of lines."""
    con = open_read_only(path)
    try:
        got = con.execute("SELECT event_id, ticket, stage, ts, time_dubai, body FROM event_log WHERE kind = 'ESCALATED' AND ts >= ? AND ts < ? ORDER BY id", (cut - DAY, cut)).fetchall()
    finally:
        con.close()
    lines = []
    for r in got:
        body = json.loads(r["body"])
        lines.append(json.dumps({"event_id": r["event_id"], "ticket": r["ticket"], "stage": r["stage"], "ts": r["ts"], "time_dubai": r["time_dubai"], "hour": body.get("hour"),
                                 "to": body.get("to"), "live": body.get("live", []), "why": body.get("why")}, sort_keys=True, ensure_ascii=False))
    Path(out).write_text("".join(x + "\n" for x in lines), encoding="utf-8")
    return len(lines)


def main(argv=None):
    """python3 -m bifrost.sweep <ledger file> [--now SECONDS] [--rules FILE]: prints the envelopes, one a line, for Dum-E. Exit 0, or 2 when it could not run. No measuring
    script is wired here yet (P5): a measure is "not checked"."""
    import time
    args = list(sys.argv[1:] if argv is None else argv)
    opts = {}
    while len(args) >= 3 and args[-2] in ("--now", "--rules"):
        opts[args[-2]] = args[-1]
        args = args[:-2]
    try:
        if len(args) != 1:
            raise ValueError("usage: python3 -m bifrost.sweep <ledger file> [--now SECONDS] [--rules FILE]")
        for env in sweep(args[0], int(opts.get("--now", time.time())), rules=load(opts.get("--rules"))):
            print(json.dumps(env, sort_keys=True, ensure_ascii=False))
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
