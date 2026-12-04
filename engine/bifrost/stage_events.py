"""stage_events: the engine event log of row 1879 (AP4 to AP10), PURE over a store the caller hands in. The log replaces the feed's own movements.jsonl, prev.json and snapshots: the NATS KV bucket ITEMS stays the one ledger and the feed keeps no ticket state.
Where it lives (ruling 01-12, Q1 a): a JetStream stream ENGINE_EVENTS, one subject per ticket (SUBJECT % ticket). Who writes (Q2): ledger_guard.write, after a successful update, with the new KV revision. Only stage events (Q3). `hist` stays on fix_log (Q4).
The store is any object with append(subject, payload_bytes, msg_id) -> True when stored, False when the stream already holds msg_id (JetStream Nats-Msg-Id dedup), and read_all() -> [(subject, payload_bytes)]; either may raise. This module opens no file, no network and no clock.
EVENT: {ticket, from, to, ts, actor, role, basis, pr, source_rev}. The key is ticket + source_rev (the KV revision of the write): one event per revision, never two. An import line has source_rev 'imp:<hash of its own t, row, from, to>'.
LIMIT: the tower files (ledger_guard.py publish call, bifrost_feed.py reading) are patched in a later piece against copies of the LIVE files; this module is what those patches call. Nothing here is live.
LIMIT: `dt` of a movement line is made by the feed's own stage_hist.dt_full (not on this box): the caller passes it in; the default is a stand-in and is NOT CHECKED against the live text."""
import datetime
import hashlib
import inspect
import json
import math
import os
from zoneinfo import ZoneInfo

NC = "stage moves not checked"
SUBJECT = "ENGINE_EVENTS.stage.%s"
TYPED_PREFIX = "ENGINE_EVENTS.event."
IMPORT_BASIS = "imported movements.jsonl"
KEYS = ("ticket", "from", "to", "ts", "actor", "role", "basis", "pr", "source_rev")
MOVE_KEYS = ("t", "hm", "dt", "row", "title", "release", "from", "to", "basis", "pr")
OUT_LAST = 3000
KEEP_DAYS = 14
DUBAI = ZoneInfo("Asia/Dubai")


def _whole(x, lo=0):
    return isinstance(x, int) and not isinstance(x, bool) and x > lo


def _stamp(x):
    """True for a clock time in epoch seconds: an int or a float (the feed passes time.time()), not a bool, finite, from 1 to 1e11 (the year 5138): a tiny float (1e-9, stored as 0) and a huge int are no time."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 1 <= x < 1e11


def key_of(ev):
    """-> 'ticket:source_rev' or None when the event has no usable ticket or source_rev."""
    if not isinstance(ev, dict) or not isinstance(ev.get("ticket"), str) or not ev["ticket"].strip():
        return None
    r = ev.get("source_rev")
    if _whole(r) or (isinstance(r, str) and r.startswith("imp:") and len(r) > 4):
        return "%s:%s" % (ev["ticket"], r)
    return None


def event_of(ticket, old, new, rev, by, role, now):
    """-> the stage event of one successful KV write, or None when the stage did not change (an update of another field is no move). old is None for a new row (from = None). Raises ValueError when the write cannot give an event: no stage in the new row, no revision above 0, no writer."""
    if not isinstance(new, dict) or not _whole(new.get("stage"), -1):
        raise ValueError("not checked: the new row has no whole stage")
    if not _whole(rev):
        raise ValueError("not checked: no KV revision above 0, so no event key")
    if not isinstance(by, str) or not by.strip():
        raise ValueError("not checked: no writer")
    frm = old.get("stage") if isinstance(old, dict) and _whole(old.get("stage"), -1) else None
    if frm == new["stage"]:
        return None
    return {"ticket": str(ticket), "from": frm, "to": new["stage"], "ts": int(now), "actor": by.strip(), "role": role if isinstance(role, str) else None,
            "basis": "ledger write rev %d" % rev, "pr": new.get("pr") if _whole(new.get("pr")) else None, "source_rev": rev}


def record(store, ev):
    """-> 'written' | 'duplicate' | 'FLAGGED: <why>'. NEVER raises: a failed publish must not fail the ledger write; it is flagged (ledger_guard.audit finds the revision with no log line). A duplicate (same ticket + source_rev) is not stored twice."""
    k = key_of(ev)
    if k is None:
        return "FLAGGED: the event has no ticket or no source_rev"
    try:
        stored = store.append(SUBJECT % ev["ticket"], json.dumps(ev, sort_keys=True).encode(), k)
        if inspect.isawaitable(stored):                       # an async store called without await stores NOTHING and a coroutine is truthy: never 'written'
            getattr(stored, "close", lambda: None)()
            return "FLAGGED: the store's append is a coroutine: use arecord (nothing was stored)"
    except Exception as e:
        return "FLAGGED: %s: %s" % (type(e).__name__, str(e)[:80])
    return "written" if stored else "duplicate"


async def arecord(store, ev):
    """Same as record for a store whose append is a coroutine (the live JetStream publish). NEVER raises; the same three results."""
    k = key_of(ev)
    if k is None:
        return "FLAGGED: the event has no ticket or no source_rev"
    try:
        stored = await store.append(SUBJECT % ev["ticket"], json.dumps(ev, sort_keys=True).encode(), k)
    except Exception as e:
        return "FLAGGED: %s: %s" % (type(e).__name__, str(e)[:80])
    return "written" if stored else "duplicate"


def read_events(store):
    """-> (events oldest first, None) or (None, why). Any read failure, or a stored line that is not an event, is NOT CHECKED: never an empty list. Order: ts, then ticket, then source_rev as a number (an import key after the numbers, by text)."""
    try:
        raw = store.read_all()
    except Exception as e:
        return None, "the event log could not be read: %s" % type(e).__name__
    out, seen = [], set()
    for subj, b in raw:
        if isinstance(subj, str) and subj.startswith(TYPED_PREFIX):
            continue                                           # row 2031: a typed record (event_writers_tick) is not a stage move
        try:
            ev = json.loads(b)
        except Exception:
            return None, "a stored line is not JSON"
        k = key_of(ev)
        if k is None or not all(x in ev for x in KEYS) or not _whole(ev.get("ts"), -1) or not _whole(ev.get("to"), -1):
            return None, "a stored line is not a stage event"
        if k in seen:
            continue                                           # the stream keeps one per key; a second copy is read once
        seen.add(k)
        out.append(ev)
    out.sort(key=lambda e: (e["ts"], e["ticket"], not _whole(e["source_rev"]), e["source_rev"] if _whole(e["source_rev"]) else 0, str(e["source_rev"])))      # a whole revision as a NUMBER (99999 before 100000); an import key after, by text
    return out, None


def _hm(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%H:%M")


def _dt(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%d-%m-%Y %H:%M")


def movement_of(ev, title="", release=None, dt_full=None, hm=None):
    """-> the OUT movements.jsonl line of one event: exactly MOVE_KEYS. row is the ticket as the feed writes it (int when whole digits)."""
    t = ev["ts"]
    row = int(ev["ticket"]) if ev["ticket"].isascii() and ev["ticket"].isdigit() else ev["ticket"]
    return {"t": t, "hm": (hm or _hm)(t), "dt": (dt_full or _dt)(t), "row": row, "title": str(title or "")[:90], "release": release, "from": ev["from"], "to": ev["to"], "basis": ev["basis"], "pr": ev["pr"]}


def feed_moves(store, titles=None, releases=None, dt_full=None, hm=None):
    """-> (moves, None) or (None, NC). The feed's moves come from the log ONLY: no file is opened here, so a feed run with movements.jsonl, prev.json and snapshots/ deleted gives the same moves (AP5). A log that cannot be read gives NC and the caller keeps the last good OUT copy (AP9)."""
    evs, why = read_events(store)
    if evs is None:
        return None, NC
    titles, releases = titles or {}, releases or {}
    return [movement_of(e, titles.get(e["ticket"], ""), releases.get(e["ticket"]), dt_full, hm) for e in evs], None


def out_text(moves):
    """-> the text of OUT/movements.jsonl: the last OUT_LAST moves, one JSON line each (the old rule)."""
    return "".join(json.dumps(m) + "\n" for m in moves[-OUT_LAST:])


def import_event(line):
    """-> the event of one movements.jsonl line (a dict with t, row, from, to), basis IMPORT_BASIS, or None when the line lacks one of them. source_rev = 'imp:' + the first 16 hex of sha256 over t, row, from, to: the same line is the same key."""
    if not isinstance(line, dict) or not _whole(line.get("t"), -1) or line.get("row") in (None, "") or "to" not in line or "from" not in line:
        return None
    h = hashlib.sha256(json.dumps([line["t"], str(line["row"]), line["from"], line["to"]]).encode()).hexdigest()[:16]
    return {"ticket": str(line["row"]), "from": line["from"], "to": line["to"], "ts": line["t"], "actor": "import", "role": None, "basis": IMPORT_BASIS,
            "pr": line.get("pr") if _whole(line.get("pr")) else None, "source_rev": "imp:" + h}


def import_lines(store, lines):
    """-> {'in': N lines given, 'written': n, 'duplicate': n, 'bad': n, 'flagged': [why]}. A second import of the same lines writes 0. A line that is not an object with t, row, from, to is counted bad and left out, never guessed."""
    rep = {"in": 0, "written": 0, "duplicate": 0, "bad": 0, "flagged": []}
    for ln in lines:
        rep["in"] += 1
        ev = import_event(ln)
        if ev is None:
            rep["bad"] += 1
            continue
        r = record(store, ev)
        if r in ("written", "duplicate"):
            rep[r] += 1
        else:
            rep["flagged"].append(r)
    return rep


FEED_BEFORE_S, FEED_AFTER_S, PENDING_S = 60, 1200, 1200      # the feed stamps a move when it DETECTS it: its t is from 1 minute before to 20 minutes after the log's ts (ruling 01-12)


def compare(old_moves, log_moves, now=None, start=None):
    """-> {'only_old', 'only_log', 'pending', 'collapsed', 'matched', 'baselined'}; all but matched are sorted lists of (row text, to, t), matched is a count.
    Rule (ruling 01-12, AP8): only moves from `start` on (the first dual run) are compared, on both sides. A feed move and a log move are ONE pair when row (as text) and to are equal and the feed t is from FEED_BEFORE_S before to FEED_AFTER_S after the log ts; a move is in at most one pair (the oldest log move takes the earliest feed move still free). A feed move with no log move is only_old, except a first-seen one (its 'from' key is None: the feed saw the row for the first time, row 2069), which is listed as baselined and is never a difference. A log move with no feed move is: pending when it is younger than PENDING_S at `now` (the feed has not had its 20 minutes yet); collapsed when the same row has a LATER log move within PENDING_S that is itself matched or collapsed (checked newest to oldest; the feed saw only the later one: listed, never a difference); in the SAME second a later move is the one with a different to that stands later in the input list of log moves (row 1979); else only_log. Only only_old and only_log are differences. now=None: nothing is pending."""
    def keep(ms):
        return [m for m in ms if start is None or m["t"] >= start]
    feed, kept = keep(old_moves), keep(log_moves)
    pos = {id(m): i for i, m in enumerate(kept)}                       # the input order of the log list: the tie-break for moves of one row in the same second
    log = sorted(kept, key=lambda m: (m["t"], str(m["row"]), pos[id(m)]))
    free = sorted(range(len(feed)), key=lambda i: feed[i]["t"])
    used, ok, rest = set(), [], []
    for lm in log:
        hit = next((i for i in free if i not in used and str(feed[i]["row"]) == str(lm["row"]) and feed[i]["to"] == lm["to"] and lm["t"] - FEED_BEFORE_S <= feed[i]["t"] <= lm["t"] + FEED_AFTER_S), None)
        if hit is None:
            rest.append(lm)
        else:
            used.add(hit)
            ok.append(lm)
    matched = len(ok)
    pending, collapsed, only_log, seen = [], [], [], list(ok)          # seen = log moves already known as matched or collapsed
    for lm in sorted(rest, key=lambda m: (m["t"], str(m["row"]), pos[id(m)]), reverse=True):          # newest to oldest: a move is collapsed only by a LATER move that is matched or collapsed itself
        k = (str(lm["row"]), lm["to"], lm["t"])
        if now is not None and now - lm["t"] < PENDING_S:
            pending.append(k)
        elif any(str(o["row"]) == str(lm["row"]) and (0 < o["t"] - lm["t"] <= PENDING_S or (o["t"] == lm["t"] and o["to"] != lm["to"] and pos[id(o)] > pos[id(lm)])) for o in seen):
            collapsed.append(k); seen.append(lm)
        else:
            only_log.append(k)
    left = [i for i in range(len(feed)) if i not in used]
    key = lambda i: (str(feed[i]["row"]), feed[i]["to"], feed[i]["t"])
    first = lambda i: "from" in feed[i] and feed[i]["from"] is None          # the feed writes "from": None for a row it sees the first time; a move with no 'from' key at all is not first seen
    return {"only_old": sorted(key(i) for i in left if not first(i)), "only_log": sorted(only_log),
            "pending": sorted(pending), "collapsed": sorted(collapsed), "matched": matched, "baselined": sorted(key(i) for i in left if first(i))}


def cut_ready(daily_diffs, days=3):
    """-> True only when the last `days` daily compare results are all 0 differences. daily_diffs = [int count per day, oldest first, a day with no result is None]. A None or too few days is False (never a cut on a day not checked)."""
    d = daily_diffs[-days:] if isinstance(daily_diffs, list) else []
    return len(d) == days and all(_whole(x, -1) and x == 0 for x in d)


def cut_ready_report(daily, today, start, days=2, window=2):
    """-> (ready, why). The cut rule (row 2100: at least 2 days of dual write with 0 differences), on the compare file, by CALENDAR day (dd-mm-YYYY, Dubai): ready only when (1) `today` is at least `window` days after the day the dual run started (`start`, epoch seconds), (2) EVERY day from the day after the start to `today` has a result in `daily` ({day: differences}; a run with an unreadable log records no day, so such a day is a gap and blocks the cut), (3) each of the `days` whole days before today is 0 and today as it stands is 0. A day not in the dd-mm-YYYY form, a missing start or a non-whole count = not ready, with the reason (not checked, never ready). cut_ready (a bare list of counts) is kept for the old callers; nothing cuts on it."""
    try:
        end = datetime.datetime.strptime(str(today), "%d-%m-%Y").date()
    except ValueError:
        return False, "today is not a dd-mm-YYYY day"
    if not _stamp(start) or not isinstance(daily, dict):
        return False, "no start of the dual run or no daily results: not checked"
    try:
        sd = datetime.datetime.fromtimestamp(start, DUBAI).date()
    except (OverflowError, OSError, ValueError):
        return False, "the start is not a clock time: not checked"
    if (end - sd).days < window:
        return False, "the dual run started on %s: %d days are needed, %d passed" % (sd.strftime("%d-%m-%Y"), window, (end - sd).days)
    n_days = (end - sd).days
    for i in range(1, n_days + 1):
        d = (sd + datetime.timedelta(days=i)).strftime("%d-%m-%Y")
        if not _whole(daily.get(d), -1):
            return False, "no result for %s: not checked" % d
    for i in range(days + 1):
        d = (end - datetime.timedelta(days=days - i)).strftime("%d-%m-%Y")
        v = daily.get(d)
        if not _whole(v, -1):
            return False, "no result for %s: not checked" % d
        if v != 0:
            return False, "%d difference(s) on %s" % (v, d)
    return True, "%d days of dual write, the last %d at 0 differences" % (n_days, days)


def day_counts(only_old, only_log):
    """-> {dd-mm-YYYY: number of differences whose move time falls on that Dubai day}: a difference belongs to the day of its OWN move, so an old one never counts on a later day."""
    out = {}
    for x in list(only_old) + list(only_log):
        t = x[2] if isinstance(x, (list, tuple)) and len(x) > 2 else None
        if _whole(t, -1):
            k = datetime.datetime.fromtimestamp(t, DUBAI).strftime("%d-%m-%Y")
            out[k] = out.get(k, 0) + 1
    return out


def mode_gate(mode, compare):
    """-> (mode, why). 'log' is honoured only when the compare file says cut_ready is True; otherwise the feed stays in 'dual' and `why` says so (the cut is not waived). Any other mode passes through with why None."""
    if mode != "log":
        return mode, None
    if isinstance(compare, dict) and compare.get("cut_ready") is True:
        return "log", None
    why = compare.get("cut_why") if isinstance(compare, dict) and isinstance(compare.get("cut_why"), str) else "no compare result"
    return "dual", "log mode refused, the cut rule is not met: %s" % why


def source(flag, log_ok=True):
    """-> 'log' or 'file': which moves the feed reads. The ONE flag (AP10): 'file' (the exact text) reads movements.jsonl again; any other value, or none, reads the log; an unreadable log (log_ok False) reads NOTHING new: the caller keeps the last good copy, so this returns 'not checked'."""
    if flag == "file":
        return "file"
    return "log" if log_ok else "not checked"


def old_files_deletable(cut_ts, now):
    """-> True only when now is at least KEEP_DAYS days after the cut (AP10: the three old state files stay until then). No cut time = False."""
    return _stamp(cut_ts) and _stamp(now) and now - cut_ts >= KEEP_DAYS * 86400


CUT_FILE = "stage_events_cut.json"


def cut_mark(state_dir, mode, now):
    """-> 'marked' | 'kept' | 'removed' | 'none' | 'FLAGGED: why'. The cut time of AP10, kept in <state_dir>/stage_events_cut.json as {"ts": int}: written by the FIRST feed run in mode 'log' and never changed after (the 14 days count from it); removed on any run in another mode (the flag went back: there is no cut). NEVER raises: a failure is a FLAGGED line and the old files stay (nothing deletes them without this file)."""
    path = os.path.join(state_dir, CUT_FILE)
    try:
        if mode == "log":
            if os.path.exists(path):
                return "kept"
            if not _stamp(now):
                return "FLAGGED: no clock time for the cut"
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"ts": int(now)}, f)
            os.replace(tmp, path)
            return "marked"
        if os.path.exists(path):
            os.remove(path)
            return "removed"
        return "none"
    except Exception as e:
        return "FLAGGED: %s: %s" % (type(e).__name__, str(e)[:80])


def cut_time(state_dir):
    """-> (ts, None) or (None, why): the cut time of the cut file; a missing or unreadable file, a corrupt one (not json, or json that is not an object) or a bad time is NOT CHECKED, never a time."""
    try:
        try:
            from . import regfile      # imported here, not at the top: the tower copies THIS pure module alone next to ledger_guard.py, without regfile
        except ImportError:
            import regfile
        ts = json.loads(regfile.read_regular_text(os.path.join(state_dir, CUT_FILE))).get("ts")      # opened once: a FIFO is not read, never a hang
    except Exception as e:
        return None, "the cut file could not be read: %s" % type(e).__name__
    return (ts, None) if _stamp(ts) else (None, "the cut file holds no clock time")


def mode_of(text):
    """-> 'file' | 'log' | 'dual': the feed's mode from the text of its one mode file (AP10). Only the exact words 'file' and 'log' (trimmed) change it; a missing file, an empty one or any other text is 'dual' (the old files stay written AND the log is read and compared)."""
    t = text.strip() if isinstance(text, str) else ""
    return t if t in ("file", "log") else "dual"


def prev_of(events):
    """-> {ticket: {'stage', 'since', 'since_src'}} from the log: the newest event of each ticket (events oldest first, as read_events gives them). What prev.json held, made from the log so the feed keeps no state file."""
    out = {}
    for e in events:
        out[e["ticket"]] = {"stage": e["to"], "since": e["ts"], "since_src": "moved %s (event log)" % _dt(e["ts"])}
    return out


def compare_report(old_moves, log_moves, day, prior=None, now=None):
    """-> {'day', 'diffs', 'only_old', 'only_log', 'baselined', 'baselined_count', 'pending', 'collapsed', 'matched', 'start', 'daily', 'cut_ready', 'cut_why'}: compare() of the two lists from the first dual run on (`start` = prior['start'], else now: the first run opens the window), with 'daily' = prior['daily'] {day text: diff count} plus this day (the last run of a day wins). Differences = only_old + only_log; pending, collapsed and baselined (first 50, plus baselined_count) are listed, never counted. cut_ready(list(daily.values()) ordered by day) is the AP8 cut rule; cut_ready (bool) and cut_why (reason text) are its answer from cut_ready_report. A prior that is not a dict is dropped, never trusted."""
    pr = prior if isinstance(prior, dict) else {}
    start = int(pr["start"]) if _stamp(pr.get("start")) else (int(now) if _stamp(now) else None)
    c = compare(old_moves, log_moves, now, start)
    n = len(c["only_old"]) + len(c["only_log"])
    daily = dict(pr.get("daily")) if isinstance(pr.get("daily"), dict) else {}
    per = day_counts(c["only_old"], c["only_log"])
    for k, v in per.items():                                   # the compare runs over every move since `start`, so each day's count is recomputed whole; a difference counts on the day of its OWN move only
        daily[k] = v
    daily[str(day)] = per.get(str(day), 0)
    ready, why = cut_ready_report(daily, day, start)
    return {"day": str(day), "diffs": n, "only_old": c["only_old"][:50], "only_log": c["only_log"][:50], "baselined": c["baselined"][:50], "baselined_count": len(c["baselined"]), "pending": c["pending"][:50], "collapsed": c["collapsed"][:50], "matched": c["matched"], "start": start, "daily": daily, "cut_ready": ready, "cut_why": why}
