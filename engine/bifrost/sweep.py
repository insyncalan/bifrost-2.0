"""P3 (Bifrost 2.0, design "The loop and the hourly sweep"): the hourly sweep. ONE rules file (engine/rules/sweep.json, one row per stage per rung: stage, hour, gather, act,
verify, action) drives every HOURLY_TICK. The sweep never writes: it opens the ledger read-only, and hands back envelopes for Dum-E (bifrost/dume.py), the one writer.
Hours count from the stage clock (the rules file names the events that start it). An hour with no row is logged "waiting". A rung of a fixed hour that was missed (an outage)
is made up at the next sweep, in order. A held row gets no rung, only one "held N days" line a day. Stages with no row (1 Ready for Build, 6, 7) get nothing.
Escalations: an ESCALATED envelope names who (`to`) and who is told live (`live`, Jarvis only); the rest reach Wanda through the retro feed file (cut 04:00 Dubai).
Measures the sweep cannot read from the ledger (build progress, the merge queue, the cut) come from the `measure(ticket, name)` function of the caller; None, or an
error, = not checked. In build_progress, `commits` is the commits since the last log (the design's measure 3). A measure is of NOW: a rung made up after an outage does not
measure (it is logged "not checked"), so a build is never stopped or reassigned on a number that was not taken at its hour; the "every 2 hours" rungs are not made up.
Every envelope's time is the hour it belongs to (clock + hour), so the same hour swept twice gives the same envelopes; each one is handed over until it is in the ledger.
One ticket that cannot be swept gives one SWEEP_NOT_CHECKED envelope; the others are swept all the same.
LIMITS: reading a ledger in WAL mode, SQLite itself may make its -shm and -wal side files; no row is written. The retro feed takes escalations by their own time: one
written by Dum-E after the feed of its day was made is in no feed (run the feed again for that cut). The Backlog failing items, the Rework nudge and the check lines of
Ready to Merge need facts of P4, P5 and P7 and are not in the rules file yet."""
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
FROM_STATE = ("none", "checks")                                        # the rest is measured now, by the caller's function
ROW_FIELDS = ("stage", "hour", "gather", "act", "verify", "action")


def _whole(v, low=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


# ---- verify: a rule, never an opinion. -> (True pass | False fail | None not checked, details for the log)

def _always(ctx):
    return True, {}


def _never(ctx):
    return False, {}


def _movement(ctx):
    """Design, "Build progress": more named tests pass than at the last log; new commits count when that number is the same as at the last log."""
    cur, prev = ctx["gathered"], ctx["last_measure"]
    if not isinstance(cur, dict) or not isinstance(prev, dict):
        return None, {}
    try:
        tests, commits = cur["tests_passing"] - prev["tests_passing"], cur["commits"]
        moved = tests > 0 or (tests == 0 and commits > 0)
    except (KeyError, TypeError):
        return None, {}
    return moved, {"movement": {"tests_passing": tests, "commits": commits, "moved": moved}}


def _blocking_checks(ctx):
    checks = ctx["state"].get("checks")
    if not isinstance(checks, dict) or not checks:
        if "seed" in ctx["state"] and "checks" not in ctx["state"]:
            return None, {}                                            # put in by the seed: nobody has read checks for it, so it is not checked, not failed
        return False, {}                                               # no check is known: none has a result
    return all(isinstance(c, dict) and c.get("result") in ("pass", "fail") for c in checks.values() if not isinstance(c, dict) or c.get("blocking")), {}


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
    try:
        return _checked(rules)
    except TypeError as e:
        raise ValueError(f"the rules file is refused: {e}") from None


def _checked(rules):
    bad, seen = [], set()
    if not isinstance(rules, dict) or not isinstance(rules.get("rungs"), list):
        raise ValueError("the rules file has no rungs list")
    clocks = rules.get("clocks")
    if not isinstance(clocks, dict) or any(not isinstance(v, list) or any(not isinstance(k, str) for k in v) for v in clocks.values()):
        bad.append("clocks must give, per stage, the list of event names that start its clock")
    if not isinstance(rules.get("live", []), list) or any(r not in LEDGER_ROLES for r in rules.get("live", [])):
        bad.append("live must be a list of roles")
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
        if not isinstance(action, dict) or set(action) - {"log", "pass", "fail"} or not isinstance(action.get("log", ""), str):
            why.append("action holds log (an event name), pass, fail only")
        else:
            for side in ("pass", "fail"):
                a = action.get(side, {})
                if (not isinstance(a, dict) or set(a) - {"event", "escalate", "ends", "once", "stop"} or a.get("stop", "first") not in ("first", "hard_8h") or not isinstance(a.get("escalate", []), list)
                        or any(r not in LEDGER_ROLES for r in a.get("escalate", [])) or not isinstance(a.get("event"), (str, type(None)))
                        or any(not isinstance(a.get(k, False), bool) for k in ("ends", "once")) or (a.get("ends") and not a.get("event"))):
                    why.append(f"action {side}: event (a name), escalate (roles), ends and once (true or false; ends needs an event)")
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
    except sqlite3.OperationalError:
        con.close()
        wal = os.path.abspath(path) + "-wal"
        if os.access(os.path.dirname(os.path.abspath(path)), os.W_OK) or (os.path.exists(wal) and os.path.getsize(wal)):
            raise                                                      # locked, or writes wait in the WAL: never read around them
        # a folder nobody can write in and no WAL: SQLite cannot make its side files, and nothing waits to be read from them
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


def _one_ticket(con, row, rows, clocks, live_roles, now, measure):
    """The envelopes of one ticket at `now`, in order, those already in the ledger left out."""
    ticket, stage, state, out = row["ticket"], row["stage"], json.loads(row["state"]), []
    done = {r[0] for r in con.execute("SELECT source_id FROM event_log WHERE ticket = ? AND source = 'sweep'", (ticket,))}

    def make(sid, ts, event, result=None):
        if sid in done:
            return
        env = {"ticket": ticket, "source": "sweep", "source_id": sid, "event": event, "stage": stage, "actor": "sweep", "role": "Sweep", "ts": ts}
        if result:
            env["result"] = result
        out.append(env)

    if row["work_state"] == "hold":
        hold = state.get("hold") or {}
        since = hold.get("since") or row["since"]
        days = (now - since) // DAY
        if days >= 1:
            make(f"{ticket}:held:{since}:{days}", since + days * DAY,
                 {"kind": "HELD_LINE", "days": days, "line": f"held {days} day{'s' if days != 1 else ''}: {hold.get('reason') or 'no reason given'}"})
        return out
    if stage not in STAGES or (stage == 0 and state.get("active_sprint") is not True):
        return out
    kinds, clock = clocks.get(str(stage), []), row["since"]
    if kinds:
        got = con.execute(f"SELECT MAX(ts) FROM event_log WHERE ticket = ? AND kind IN ({', '.join('?' for _ in kinds)})", [ticket, *kinds]).fetchone()[0]
        clock = got if got is not None else clock
    hour = (now - clock) // H
    if hour < 0:
        return out
    base = f"{ticket}:{stage}:{clock}"
    ended = any(s.startswith(base + ":") and s.endswith(":end") for s in done)
    last = con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind = 'BUILD_PROGRESS_MEASURED' AND ts >= ? ORDER BY id DESC LIMIT 1", (ticket, clock)).fetchone()
    last_measure = json.loads(last[0]).get("measures") if last else None
    fixed = sorted({r["hour"] for r in rows if r["stage"] == stage and not isinstance(r["hour"], dict) and r["hour"] < hour})
    for h in [*fixed, hour]:
        ts, late = clock + h * H, h < hour
        rung = None if ended else _rung(rows, stage, h)
        if rung is None:
            if not late:
                make(f"{base}:{h}:tick", ts, {"kind": "HOURLY_TICK", "hour": h, "act": "waiting"})
            continue
        name, gathered = rung["gather"], None
        if name == "checks":
            gathered = _checks_view(state)
        elif name != "none" and measure and not late:                  # a measure is of now: a rung made up late has none
            try:
                gathered = measure(ticket, name)
                json.dumps(gathered, allow_nan=False)
            except Exception:                                          # the measuring script failed: not checked, never a guess
                gathered = None
        ok, more = VERIFY[rung["verify"]]({"state": state, "gathered": gathered, "last_measure": last_measure})
        if late and name not in FROM_STATE:
            ok, more = None, {}
        result = None if rung["verify"] == "always" and not late else "not checked" if ok is None else "pass" if ok else "fail"
        seen = dict({"hour": h}, **({"gathered": gathered} if name != "none" else {}), **({"missed": True} if late else {}), **more)
        make(f"{base}:{h}:tick", ts, dict({"kind": "HOURLY_TICK", "act": rung["act"], "verify": rung["verify"]}, **seen), result)
        action = rung["action"]
        if action.get("log") and not late:
            make(f"{base}:{h}:{action['log']}", ts, dict({"kind": action["log"], "measures": gathered}, **seen), "not checked" if gathered is None else result)
            last_measure = gathered if gathered is not None else last_measure
        side = action.get("pass" if ok else "fail") if ok is not None else None
        if not side:
            continue
        if side.get("event"):
            body = dict({"kind": side["event"]}, **seen)
            if side["event"] == "BUILD_STOPPED":                       # the engine sends a second stop of a ticket to Backlog, a first one to Ready for Build
                again = con.execute("SELECT 1 FROM event_log WHERE ticket = ? AND kind = 'BUILD_STOPPED' LIMIT 1", (ticket,)).fetchone()
                body["stop"] = "second" if again else side.get("stop", "first")
            make(f"{base}:{h}:{side['event']}" + (":end" if side.get("ends") else ""), ts, body, None if ok else "fail")
            ended = ended or bool(side.get("ends"))
        to = side.get("escalate") or []
        if to:
            make(f"{base}:{'once' if side.get('once') else h}:ESCALATED", ts, dict({"kind": "ESCALATED", "to": to, "live": [r for r in to if r in live_roles],
                 "why": f"stage {stage}, hour {h}: {rung['verify']} {'passed' if ok else 'failed'}"}, **seen))
            done.add(f"{base}:once:ESCALATED")
    return out


def _checks_view(state):
    """Each check as the panel shows it: its result; "not checked" where a blocking check has none; "not run" where one that never blocks (a Mac shard) has none."""
    checks = state.get("checks")
    if not isinstance(checks, dict):
        return None
    return {name: (c.get("result") or ("not checked" if c.get("blocking") else "not run")) if isinstance(c, dict) else "not checked" for name, c in sorted(checks.items())}


def sweep(path, now, rules=None, measure=None):
    """One sweep at `now` (seconds). -> the envelopes for Dum-E, in order, none of them numbered. Writes nothing."""
    rules, now = rules or load(), int(now)
    out = []
    con = open_read_only(path)
    try:
        for row in con.execute("SELECT ticket, stage, work_state, state, since FROM ticket_state ORDER BY ticket").fetchall():
            try:
                out += _one_ticket(con, row, rules["rungs"], rules["clocks"], rules.get("live", []), now, measure)
            except Exception as e:                                     # this ticket only; said, never silent
                hour = now // H
                out.append({"ticket": row["ticket"], "source": "sweep", "source_id": f"{row['ticket']}:not-checked:{hour}", "stage": row["stage"], "actor": "sweep", "role": "Sweep",
                            "ts": hour * H, "result": "not checked", "event": {"kind": "SWEEP_NOT_CHECKED", "error": f"{type(e).__name__}: {str(e)[:200]}"}})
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


def options(args, valued, flags=("--queue",)):
    """The command line of a Bifrost script. -> (the plain arguments, {option: value}). ValueError: an option given twice, or one with no value (the next
    option is not a value)."""
    args, opts, plain = list(args), {}, []
    while args:
        a = args.pop(0)
        if a not in valued and a not in flags:
            plain.append(a)
            continue
        if a in opts:
            raise ValueError(f"{a} is given twice")
        if a in valued and (not args or args[0].startswith("--")):
            raise ValueError(f"{a} needs a value")
        opts[a] = True if a in flags else args.pop(0)
    return plain, opts


def queue(path, env, ts):
    """Put one envelope in the outbox for Dum-E. ValueError when the outbox refuses it (the same id is there with other content): it is NOT queued."""
    from . import dume                                                 # here, not at the top: this module only reads the ledger; the outbox is Dum-E's door
    answer = dume.queue_out(path, env, ts)
    if answer == "rejected":
        raise ValueError(f"not queued: the outbox already holds {env.get('source')}:{env.get('source_id')} with other content (it is in the refused list)")
    return answer


def main(argv=None):
    """python3 -m bifrost.sweep <ledger file> [--now SECONDS] [--rules FILE] [--repo CLONE --bundles FOLDER [--tests FILE]] [--queue]: prints the envelopes, one a line,
    for Dum-E. Exit 0, or 2 when it could not run. --repo: the Build measures are taken by script from that clone (bifrost/build.py; the caller fetches first);
    --tests: a JSON object, ticket -> named tests passing (a ticket not in it, or no file: that measure is "not checked"). Without --repo a measure is "not checked".
    --queue: each envelope is put in the outbox of the ledger file, where `python3 -m bifrost.dume <ledger file> replay` takes it in; a BUILD_STOPPED is carried
    out first (its bundle is made in --bundles). Without --queue nothing is written anywhere and no bundle is made. An envelope the outbox refuses (the same hour
    swept before with other numbers) is said on stderr, the rest are queued, and the exit is 2."""
    import time
    refused = []
    try:
        plain, opts = options(sys.argv[1:] if argv is None else argv, ("--now", "--rules", "--repo", "--bundles", "--tests"))
        if len(plain) != 1 or ("--repo" in opts) != ("--bundles" in opts) or ("--tests" in opts and "--repo" not in opts):
            raise ValueError("usage: python3 -m bifrost.sweep <ledger file> [--now SECONDS] [--rules FILE] [--repo CLONE --bundles FOLDER [--tests FILE]] [--queue]")
        now, measure, carry = int(opts.get("--now", time.time())), None, None
        if "--repo" in opts:
            from . import build                                          # here, not at the top: build.py imports this module
            counts = json.loads(Path(opts["--tests"]).read_text(encoding="utf-8")) if "--tests" in opts else {}
            if not isinstance(counts, dict):
                raise ValueError("--tests must hold a JSON object, ticket -> named tests passing")
            measure = build.progress_measure(opts["--repo"], plain[0], lambda ticket: counts.get(str(ticket)))
            carry = lambda env: build.carry_out(env, opts["--repo"], opts["--bundles"])
        for env in sweep(plain[0], now, rules=load(opts.get("--rules")), measure=measure):
            if opts.get("--queue"):
                env = carry(env) if carry else env
                try:
                    queue(plain[0], env, now)
                except ValueError as e:
                    refused.append(str(e))
                    continue
            print(json.dumps(env, sort_keys=True, ensure_ascii=False))
        if refused:
            raise ValueError("; ".join(refused))
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
