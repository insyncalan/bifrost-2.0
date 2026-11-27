"""Item 8.1: the READ API. Current state, history, rejected, stuck, pinned, per-gate counts, PARTIAL rows. Everything a page or a report needs, from the new database and nothing else.
Read-only by construction: the functions only SELECT, the HTTP server opens the database with mode=ro and answers GET only (any other method is 405). When the database cannot be read the answer is 503 with the reason.
  python3 -m bifrost.readapi --db new.db [--port 8780]        serves http://127.0.0.1:<port>/api/...  (loopback only)
Routes: /api/health  /api/ticket/<id>  /api/tickets?stage=&owner=&release=&blocked=&limit=&offset=  /api/history/<id>?since=  /api/rejected?ticket=&limit=
        /api/report?since=&now=  /api/human_report?since=&now=  /api/pipeline  /api/stuck  /api/pinned  /api/held  /api/alarms  /api/escalations  /api/rule_changed  /api/gates  /api/partial  /api/sweep_paused  /api/no_progress"""
import contextlib
import json
import os
import re
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, unquote

from . import db
from . import rulesets as _rulesets
from .common import GATE_ORDER, STAGE_NAMES, done_void, frozen_at, work_state_of, work_text
from .envelope import digits
from .xengine import view

MAX_LIMIT = 500
FILTERS = {"tickets": ("stage", "owner", "release", "blocked", "limit", "offset"), "history": ("since",), "rejected": ("ticket", "limit"), "report": ("since", "now"), "human_report": ("since", "now")}      # the other routes take none


class OldFile(Exception):
    """The stored row holds a stage that does not exist today (a file of 24-11 holds an id 8): what today's names would say of it is not a fact."""


class EngineDown(Exception):
    """3.7: the report needs the engine's fold (escalations among events of the same second) and the engine cannot start: the report is refused, never made without it."""


class BadFilter(ValueError):
    """A filter this route does not have, or has no one value for: the answer would be of another question."""


class GateFilesUnread(Exception):
    """X.2 (Jarvis 26-11 08:30): the stage a gate reaches is read from the gate files (rulesets/*.json, stage_to: what the machine's generator reads), never from a copy here.
    When they could not be read at the start the read API answers nothing (503), never from old values."""


ENGINE_REFUSAL = "the report cannot be made: the engine cannot start (%s). /api/report answers only when the engine starts: it places an escalation among events of the same second"
REFUSAL = "the gate files cannot be read: %s. The read API answers nothing until it is started on gate files it can read (no gate's stage is taken from anywhere else)"


def _js_order(s):
    return s.encode("utf-16-be", "surrogatepass")                       # the order of JS Array.prototype.sort (UTF-16 code units): both readers meet files and keys in one order


MAX_DEPTH = 100                                                            # R-P7: the same number in generate.mjs


def _name_esc(b):
    return "".join(chr(c) if 0x20 <= c < 0x7f and c != 0x5c else "\\x%02x" % c for c in b)


def _name_why(names):
    """R-P6: the first (by bytes) name of a gate file that is not UTF-8 -> '<name escaped>: file name is not UTF-8', else None. Looked at before any file is read."""
    for n in sorted(names):
        if n.endswith(b".json") and n != b"schema.json":
            try:
                n.decode("utf-8")
            except UnicodeDecodeError:
                return "%s: file name is not UTF-8" % _name_esc(n)
    return None


def _too_deep(text):
    """R-P7: True when [ and { are open more than MAX_DEPTH deep at some point. A plain scan, no recursion: it stands before json.loads (RecursionError)."""
    depth, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "[" or c == "{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c == "]" or c == "}":
            depth -= 1
        i += 1
    return False


def _no_constant(name):
    raise ValueError("%s is no JSON" % name)                              # NaN, Infinity: Python reads them, JSON (and generate.mjs) does not


def gate_files_why(folder=None):
    """X.2 (Jarvis 26-11 11:03, WO-M23230): the gate files, strict. -> ({gate: body}, None), or (None, the first thing that is wrong). The same rules, in the same order and
    the same words, as xstate/generate.mjs gateFilesWhy: the two readers refuse a malformed file with ONE line. No default: no gate is read from a file name or another file.
    Jarvis 26-11 11:23 (WO-M23268), verbatim:
      "(1) Use your patch's per-cause words ('<FILE>: not JSON', '<FILE>: "stage_to" is not a whole number 0 to 7', 'no gate file for TAG'), byte-identical in readapi and generate.mjs; that IS 'the same line' of my 11:03. Readapi stays 503. (2) Two files for the same gate: REFUSE (no fallback = no picking one), same words in both, add it to your table. (3) loadRulesets (machine, worker, diagram) and rulesets.load_all: NOT in this change; my 11:03 named readapi and generate.mjs only. List them in your report as a follow-up for Hawkeye. R4: your own test_lang_x2_regions:115 you move; Hawkeye's test_x2_readapi_one_source_26_11.py :140, :168, :184 (x6) need Romanoff's sign, asked now. One change, sha + Ran/OK line to her."
    Two files for one gate (11:23 (2)): refused with '<FILE>: gate <GATE> is also in <FILE read before it>', the same words in generate.mjs; neither file is picked.
    LIMITS (Romanoff as PM, 26-11 13:27, WO-M23582, quoted in the docstring of tests/test_lang_x2_one_source_26_11d.py: the reader disagreements below are LIMITs, Python validate is the gate,
    JS being looser is no fault). This reader is the gate; neither reader is edited for these:
      1. An integer of more than 4300 digits: json.loads raises ValueError (Python's int/str limit), so here '<FILE>: not JSON'. generate.mjs (JSON.parse reads it as Infinity)
         refuses the same file with the per-cause words of the key that holds it ('"stage_to" is not a whole number 0 to 7', 'unknown key "x"', ...). Both refuse; the words differ.
      2. A lone surrogate (\\ud800) in a key or a gate value, written in 'unknown key ...' / 'unknown gate ...': json.dumps(ensure_ascii=False) writes the character, JSON.stringify writes
         the escape \\ud800. Both refuse; the words differ in those bytes only.
      3. (closed, Parker 26-11 14:12 R-P6: no LIMIT any more) a file name that is not UTF-8 is refused by both readers, see _name_why.
      4. GATE_REACHED (xstate/core.mjs:13) is a table of the same numbers, read by tests only; it is not the gate files' stage_to (core.mjs:11-12 LIMIT). A LIMIT, left as it is.
    Parker 26-11 14:12 (R-P6, R-P7, both provisional [P]), verbatim:
      "R-P6 (a) [P]: DEFECT, fix in this change. X.2's point is one strict reading: readapi and generate.mjs give the same answer on the same file. A rule file whose FILE NAME is not UTF-8 is refused by BOTH, with the same words, e.g. "<name as bytes, escaped>: file name is not UTF-8", before its content is read."
      "R-P7 (b) [P]: FIX IN THIS CHANGE, not a follow-up (a crash with no refusal line is not strict). One depth cap, the same number in both readers, set well under what either can reach: 100 levels (rule files today are a few levels deep). Deeper than the cap: both refuse "<f>: nested too deep (over 100 levels)", no RecursionError/RangeError."
    The name is shown as its bytes: every byte that is not a printable ASCII one (0x20 to 0x7e) or is a backslash is written \\xHH (lower-case hex); generate.mjs writes the same text.
    Depth: the number of [ and { open at once, read from the text (strings skipped) before any parse; the top-level object is level 1."""
    d = Path(folder or _rulesets.RULESETS)
    if not d.is_dir():
        return None, "no folder %s" % (folder or _rulesets.RULESETS)
    names = os.listdir(os.fsencode(d))
    why = _name_why(names)
    if why is not None:
        return None, why
    bodies, seen = {}, {}
    for f in sorted((n.decode("utf-8") for n in names if n.endswith(b".json") and n != b"schema.json"), key=_js_order):
        try:
            raw = (d / f).read_bytes()
        except OSError:                                                    # a folder or a dangling link named X.json, no read rights: one line in both readers, no error class
            return None, f"{f}: cannot be read"
        try:
            text = raw.decode("utf-8")                                     # a BOM is kept: JSON has none, so it is "not JSON" below, as in generate.mjs
        except UnicodeDecodeError:
            return None, f"{f}: not UTF-8"
        if _too_deep(text):
            return None, f"{f}: nested too deep (over {MAX_DEPTH} levels)"
        try:
            b = json.loads(text, parse_constant=_no_constant)
        except ValueError:
            return None, f"{f}: not JSON"
        if not isinstance(b, dict):
            return None, f"{f}: not a JSON object"
        if "gate" not in b:
            return None, f'{f}: no "gate"'
        g = b["gate"]
        if not isinstance(g, str):
            return None, f'{f}: "gate" is not a gate name (a string)'
        if g not in GATE_ORDER:
            return None, f"{f}: unknown gate {json.dumps(g, ensure_ascii=False)}"
        if g in seen:                                                      # two files for one gate: refused, no file picked (Jarvis 26-11 11:23 (2))
            return None, f"{f}: gate {g} is also in {seen[g]}"
        for k in ("stage_to", "stage_from"):                               # type(...) is int: True is no stage (True == 1); 7.0 is a float here
            v = b.get(k)
            if type(v) is not int or v not in STAGE_NAMES:
                return None, f'{f}: "{k}" is not a whole number 0 to 7'
        vb = b.get("voided_by")
        for x in (vb if isinstance(vb, list) else [vb]):                    # to_stage: the same range, or 'stays' (rulesets.py:210-212); Romanoff 26-11 12:01-12:02
            if isinstance(x, dict) and not (x.get("to_stage") == "stays" or (type(x.get("to_stage")) is int and x["to_stage"] in STAGE_NAMES)):
                return None, f'{f}: voided_by: "to_stage" is not a whole number 0 to 7 or "stays"'
        for place, known in _rulesets.KEYS.items():                        # the keys the machine reads (rulesets.KEYS = generate.mjs KEYS, tests/test_unknown_key_25_11.py)
            v = b if place == "" else b.get(place)
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, dict):
                    for k in sorted(x, key=_js_order):
                        if k not in known:
                            return None, f"{f}: {place + ': ' if place else ''}unknown key {json.dumps(k, ensure_ascii=False)}"
        seen[g], bodies[g] = f, b
    missing = [g for g in GATE_ORDER if g not in bodies]
    if missing:
        return None, "no gate file for %s" % ", ".join(missing)
    return bodies, None


def load_reached(folder=None):
    """{gate: the stage it reaches} from the gate files of `folder` (the shipped rulesets/ by default), read strict (gate_files_why). -> (map, None), or (None, the reason)."""
    bodies, why = gate_files_why(folder)
    if why is not None:
        return None, why
    return {g: bodies[g]["stage_to"] for g in GATE_ORDER}, None


GATE_REACHED, GATE_FILES_WHY = load_reached()                              # read once, at the start (import): no map is written here


def _stage(row):
    if row["stage"] not in STAGE_NAMES:
        raise OldFile(f"row {row['ticket']} is stored at stage {row['stage']}, which is no stage: the file was saved under another numbering, NOT CHECKED")
    return row["stage"]


def open_readonly(path):
    con = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def in_memory(path):
    """A copy of the file in memory, for a dry run: the file is opened read-only, never made, migrated or written. Raises sqlite3.Error when it cannot be read (not there, no database, locked)."""
    if Path(path).exists() and not Path(path).is_file():
        raise sqlite3.OperationalError("%s is no file" % path)        # (a FIFO would be waited for without an end)
    con = db.connect()
    with contextlib.closing(open_readonly(path)) as stored:
        stored.execute("BEGIN")
        stored.execute("SELECT 1 FROM sqlite_master").fetchone()        # the read lock, or 'locked' at the timeout: backup() alone asks for it again and again, without end
        stored.backup(con)
    return con


def _ctx(row):
    return view(json.loads(row["snapshot"]))


def _brief(row):
    s = _ctx(row)
    return {"ticket": row["ticket"], "stage": _stage(row), "stage_name": STAGE_NAMES[row["stage"]], "blocked_by": frozen_at(s) or row["blocked_by"], "since": row["state_since"],
            "owner": s.get("owner"), "release": s.get("release"), "pr": (s.get("pr") or {}).get("number"), "ledger_pr": s.get("ledger_pr"),
            "pinned": bool(s.get("pinned")), "pin": {k: s["pinned"].get(k) for k in ("owner", "by", "reason", "expires", "stage", "ts")} if s.get("pinned") else None, "held": bool(s.get("held")), "closed": (s.get("closed") or {}).get("kind"), "github": (s.get("gh") or {}).get("state"), "rule_changed": s.get("rule_changed") or [], "alarm": (s.get("gh_alarm") or {}).get("text"), "stuck": (s.get("flags") or {}).get("stuck_level"),
            "partial": {"x": row["part_x"], "y": row["part_y"], "follow_up_id": row["follow_up_id"], "merged": len((s.get("parts") or {}).get("merged", []))} if row["partial"] else None,
            "imported": bool(s.get("legacy")), "ready_escalated": None if s.get("closed") else (s.get("flags") or {}).get("ready_escalated"), "done_void": done_void(s),
            "work_state": work_state_of(s), "shown": work_text(dict(s, stage=row["stage"]))}      # 8.6 (design 10.2): "Stage · work-state" with the reason, never "no output"


def _reached(reached=None):
    if reached is not None:
        return reached
    if GATE_REACHED is None:
        raise GateFilesUnread(REFUSAL % GATE_FILES_WHY)
    return GATE_REACHED


def gate_approved(s, stage, g, reached=None):
    """What a gate says now (core.mjs gateApproved): reached by the stage, except in the wait at 4 for a new head, where the scan counts when it is on that head and the checks never do."""
    if stage < _reached(reached)[g]:
        return False
    if s.get("new_head_at_3"):                                            # R5a: the wait at 3 for the scan of a new head
        return g != "CI_SCAN"
    if not s.get("new_head_at_5"):
        return True
    return (s.get("ci_scan") or {}).get("head") == (s.get("pr") or {}).get("head") if g == "CI_SCAN" else g != "PT_MAP_CI"


def ticket(con, t, reached=None):
    """Current state of one ticket: the brief plus the evidence the gates hold. None when unknown."""
    reached = _reached(reached)
    row = con.execute("SELECT * FROM tickets WHERE ticket=?", (str(t),)).fetchone()
    if row is None:
        return None
    s = _ctx(row)
    out = _brief(row)
    out["gates"] = {g: gate_approved(s, row["stage"], g, reached) for g in reached}
    out["evidence"] = {k: s.get(k) for k in ("lint", "builder", "pr", "map", "ci_scan", "checks", "read", "merge_state", "parts", "merged", "done", "tag", "size_reason", "disposition", "verdict", "last_void", "legacy")}
    out["version"] = row["version"]
    return out


def _int(v):
    """The number a caller gives, in plain digits 0 to 9, or ValueError (400): int() takes other alphabets, spaces and underscores too."""
    if not re.fullmatch("-?[0-9]+", str(v)):
        raise ValueError("not a number")
    return int(v)


def _page(limit, offset=0, since=0):
    """The three numbers a caller pages with, or ValueError (400): a page starts at 0 or later and has one row or more; `since` is a seq SQLite can hold."""
    limit, offset, since = _int(limit), _int(offset), _int(since)
    if limit < 1 or offset < 0 or not 0 <= since < 2 ** 63:
        raise ValueError("bad paging")
    return min(limit, MAX_LIMIT), offset, since


def tickets(con, stage=None, owner=None, release=None, blocked=None, limit=100, offset=0):
    limit, offset, _ = _page(limit, offset)
    rows = [_brief(r) for r in con.execute("SELECT * FROM tickets ORDER BY CAST(ticket AS INTEGER), ticket")]
    if stage is not None:
        if _int(stage) not in STAGE_NAMES:
            raise ValueError("no such stage")
        rows = [r for r in rows if r["stage"] == _int(stage)]
    if owner is not None:
        rows = [r for r in rows if (r["owner"] or "") == owner.lower()]
    if release is not None:
        rows = [r for r in rows if r["release"] == release]
    if blocked is not None:
        rows = [r for r in rows if blocked.lower() in (r["blocked_by"] or "").lower()]
    return {"total": len(rows), "limit": limit, "offset": offset, "tickets": rows[offset:offset + limit]}


def history(con, t, since=0):
    """Every event of one ticket, oldest first: what happened, who signed it, the order that caused it, and the stage before and after."""
    return [{"seq": r["seq"], "ts": r["ts"], "kind": json.loads(r["event"]).get("kind"), "signed_by": r["signed_by"], "order_ref": r["order_ref"],
             "from": r["from_state"], "to": r["to_state"], "event": json.loads(r["event"])}
            for r in con.execute("SELECT * FROM events WHERE ticket=? AND seq>? ORDER BY seq", (str(t), _page(1, 0, since)[2]))]


def rejected(con, ticket=None, limit=100):
    limit = _page(limit)[0]
    q, a = "SELECT * FROM rejected" + (" WHERE ticket=?" if ticket else "") + " ORDER BY id DESC LIMIT ?", ([ticket] if ticket else []) + [limit]
    return [{"id": r["id"], "ts": r["ts"], "ticket": r["ticket"], "signed_by": r["signed_by"], "reason": r["reason"], "payload": json.loads(r["payload"])} for r in con.execute(q, a)]


def stuck(con):
    """Tickets with a stuck alert on them (alert or super), worst first."""
    out = [r for r in (_brief(x) for x in con.execute("SELECT * FROM tickets")) if r["stuck"] and not r["closed"]]
    return sorted(out, key=lambda r: (r["stuck"] != "super", r["since"]))


def pinned(con):
    return [dict(_brief(r), pin=_ctx(r)["pinned"]) for r in con.execute("SELECT * FROM tickets ORDER BY ticket") if _ctx(r).get("pinned")]


def held(con):
    return [dict(_brief(r), hold=_ctx(r)["held"]) for r in con.execute("SELECT * FROM tickets ORDER BY ticket") if _ctx(r).get("held")]


def escalations(con):
    """Every open escalation, whoever owns it: the loops' (a cap hit), the second return from Ready to merge and a Ready row's hours (R4). Wanda sees them all (ruling 25-11 00:35); `to` is who acts first."""
    out = []
    for r in con.execute("SELECT * FROM tickets ORDER BY ticket"):
        s = _ctx(r)
        for k, lp in sorted((s.get("loops") or {}).items()):
            e = lp.get("escalated")
            if e:
                out.append(dict(_brief(r), kind="loop", loop_stage=int(k), to=e["to"], visible_to=e.get("visible_to") or ["wanda"], since_ts=e["since"], why=e["action"]))
        e = (s.get("flags") or {}).get("escalated")
        if e:
            out.append(dict(_brief(r), kind="back_to_4_from_5", loop_stage=None, to=e["role"], visible_to=e.get("visible_to") or ["wanda"], since_ts=e["ts"], why=e["reason"]))
        e = (s.get("flags") or {}).get("ready_escalated")
        if e and not s.get("closed"):                                     # R4 (ALAN 25-11 12:47): a line for Wanda, nothing holds the row
            out.append(dict(_brief(r), kind="ready", loop_stage=None, to=e["to"], visible_to=["wanda"], since_ts=e["since"], why=f"{e['hours']} h in Ready to build with no builder and no activity; nothing holds the row"))
    return out


def alarms(con):
    """4.5: every row whose closed state and the observed GitHub state disagree, with since when and to whom."""
    rows = [(r, _ctx(r)) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
    return [dict(_brief(r), alarm=s[k]) for r, s in rows for k in ("gh_alarm", "late_alarm", "edit_alarm") if s.get(k)]


def rule_changed(con):
    """X4 (b): every row that a replay on today's rules shows differently from what its log recorded; R2: and every row that is stopped because its log does not fold ("frozen", with its place)."""
    return [r for r in (_brief(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")) if r["rule_changed"]]


def sweep_paused(con):
    """Item 6: every open pause of the sweep, on the row that carries it. One is enough: the scheduler sends nothing until each is resumed (SWEEP_RESUMED on that row)."""
    rows = [(r, (_ctx(r).get("flags") or {}).get("sweep_pause")) for r in con.execute("SELECT * FROM tickets WHERE snapshot LIKE '%sweep_pause%' ORDER BY ticket")]
    return [dict(_brief(r), pause=p) for r, p in rows if p]


def no_progress(con):
    """Item 6, the no-progress counter per row: how many sweeps (different times of the Scheduler's events) have said something about the row since its last evidence on this visit to its stage; most first.
    Read from the log, stored nowhere. No number and no action are ruled: it is shown only. A held, a waiting, a closed and a Released row are not listed (looped-stages section 10: never 'no output')."""
    out = []
    for r in con.execute("SELECT * FROM tickets WHERE stage < 7 ORDER BY ticket"):
        s = _ctx(r)
        if s.get("closed") or s.get("held") or s.get("waiting_on"):
            continue
        n = con.execute("SELECT count(DISTINCT ts) FROM events WHERE ticket=? AND signed_by='Scheduler' AND ts > ? AND json_extract(event, '$.kind') <> 'SWEEP_PAUSED'",
                        (r["ticket"], max(s["stage_since"], s.get("evidence_ts") or 0))).fetchone()[0]
        if n:
            out.append(dict(_brief(r), no_progress=n))
    return sorted(out, key=lambda r: -r["no_progress"])


def partial(con):
    """PARTIAL x of y rows (the pipeline report of 8.2 reads this): parts merged so far, parts in all."""
    return [r for r in (_brief(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")) if r["partial"] and r["stage"] <= 5]      # gates-5-8:90: a merged row is never listed as partial


def gates(con, reached=None):
    """Per-gate counts: how many tickets have each gate approved now, and how many tickets sit in each stage; `reached`: the stage each gate reaches, as the gate files say."""
    reached = _reached(reached)
    stages, approved, total = [0] * 9, {g: 0 for g in reached}, 0
    for r in con.execute("SELECT * FROM tickets"):
        s = _ctx(r)
        stages[_stage(r)] += 1
        total += 1
        for g in reached:
            approved[g] += gate_approved(s, r["stage"], g, reached)
    return {"total": total, "per_stage": {str(i): {"name": STAGE_NAMES[i], "count": stages[i]} for i in sorted(STAGE_NAMES)},
            "per_gate": {g: {"approved": approved[g], "open": total - approved[g]} for g in reached}, "reached": dict(reached)}


def scheduler_events(con, since_seq=0):
    """8.1 (Lang NO on 6a3ee89, point 7): the Scheduler's events after `since_seq`, oldest first: [{seq, ticket, event}]. The report lines (scheduler.report_lines, 3.7) are made from these and nothing else."""
    return [{"seq": r["seq"], "ticket": r["ticket"], "event": json.loads(r["event"])}
            for r in con.execute("SELECT seq, ticket, event FROM events WHERE signed_by='Scheduler' AND seq > ? ORDER BY seq", (since_seq,))]


def state(con, t):
    """The machine's view of one ticket now (what a report line adds of its pin and its void), None when unknown."""
    row = con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (str(t),)).fetchone()
    return None if row is None else _ctx(row)


def states(con):
    """The machine's view of every ticket now (the lead load an UNASSIGNED_ALERT line names)."""
    return [_ctx(r) for r in con.execute("SELECT snapshot FROM tickets")]


def ledger_states(con):
    """P10: every row of ticket_state (the P1 ledger), by ticket number: [{ticket, seq, stage, sub_state, work_state, state (the stored JSON, as a dict), since}]. Read only."""
    return [dict(r, state=json.loads(r["state"])) for r in con.execute("SELECT ticket, seq, stage, sub_state, work_state, state, since FROM ticket_state ORDER BY CAST(ticket AS INTEGER), ticket")]


def ledger_events(con, ticket=None):
    """P10: the rows of event_log (the P1 ledger), oldest first (all tickets, or one): each row as a dict, `body` read as a dict. Read only."""
    q, a = "SELECT id, ticket, seq, kind, body, stage, head, actor, role, ts, time_dubai, result, evidence, run_id, finished_ts, source FROM event_log" + (" WHERE ticket = ?" if ticket is not None else "") + " ORDER BY id", ([str(ticket)] if ticket is not None else [])
    return [dict(r, body=json.loads(r["body"])) for r in con.execute(q, a)]


def report(con, since=0, now=None):
    """/api/report: the report lines after seq `since`, as scheduler.report_lines makes them from this module's reads; `now` (seconds, from the caller) lets a pin say EXPIRED.
    3.7 (ruling of the box owner 26-11 13:47, PROVISIONAL): merged in time (seq) order with scheduler.escalation_lines, one line per open escalation that has no Scheduler event of its own;
    at the same seq the event's own line comes first, then the escalation its fold set."""
    from . import scheduler                                                # (scheduler reads from here: imported at the call, not at the start)
    both = [(q, 0, t, x) for q, t, x in scheduler.report_lines(con, since, now)] + [(q, 1, t, x) for q, t, x in scheduler.escalation_lines(con, since, now)]
    seen = {}

    def shown(t):                                                          # 8.6: "Stage · work-state" beside each line (None only for a ticket the read API does not know); one read per ticket
        if t not in seen:
            st = state(con, t)
            seen[t] = None if st is None else work_text(st)
        return seen[t]
    return [{"seq": q, "ticket": t, "text": x, "shown": shown(t)} for q, _, t, x in sorted(both, key=lambda r: (r[0], r[1]))]


def fold_steps(con, t, upto, engine=None):
    """3.7: one ticket's log folded again up to seq `upto`, as the ledger folds it: [(seq, state after that event)]; [] when it does not fold. (scheduler.escalation_seq reads here.)"""
    from . import ledger                                                    # (as report: imported at the call)
    if engine is None:
        try:                                                                # 3.7 (box owner 26-11 14:23, PROVISIONAL): the read server starts the engine for this fold only
            engine = ledger.default_engine()
        except (OSError, RuntimeError) as e:
            raise EngineDown(ENGINE_REFUSAL % " ".join(str(e).split())[:200]) from e
    try:
        res, _, _ = ledger._refold(con, str(t), engine, upto)
    except RuntimeError as e:                                               # 3.7 (box owner 26-11 14:49, [P]): an engine that starts and dies during the fold gives the same refusal, never a partial report
        raise EngineDown(ENGINE_REFUSAL % " ".join(str(e).split())[:200]) from e
    return [(ev["seq"], st) for ev, st in (res[1] if res else [])]


def pipeline_report(con):
    """Item 8.2: the pipeline report as lines (`python3 -m bifrost.cli report --db DB` prints them). Words are the builder's until ruled (done contract 8.2 LIMIT).
    1. the count of open rows per stage 0 to 7 (a closed row is said once and not counted; the counts add up to the open rows); an old stage id raises OldFile;
    2. each PARTIAL row of `partial` (a merged row, stage 6/7, never: gates-5-8:90); 3. the stuck alerts of `stuck`, worst first (a closed row never); 4. the open escalations of `escalations`."""
    per, closed = {i: 0 for i in sorted(STAGE_NAMES)}, 0
    for r in con.execute("SELECT * FROM tickets"):
        if (_ctx(r).get("closed") or {}).get("kind"):
            closed += 1
        else:
            per[_stage(r)] += 1
    out = ["pipeline report: %d open rows (%d closed, not counted)" % (sum(per.values()), closed)]
    out += ["stage %d %s: %d" % (i, STAGE_NAMES[i], n) for i, n in per.items()]
    p = partial(con)
    out.append("PARTIAL rows: %d" % len(p))
    out += ["ticket %s: PARTIAL %s of %s (stage %d)" % (r["ticket"], r["partial"]["x"], r["partial"]["y"], r["stage"]) for r in p]
    s = stuck(con)
    out.append("stuck alerts: %d" % len(s))
    out += ["ticket %s: STUCK %s at stage %d (%s) since %s" % (r["ticket"], r["stuck"], r["stage"], r["stage_name"], r["since"]) for r in s]
    e = escalations(con)
    out.append("open escalations: %d" % len(e))
    out += ["ticket %s: ESCALATED %s, to %s: %s" % (r["ticket"], r["kind"], r["to"], r["why"]) for r in e]
    return out


HUMAN_SCOPE = "release 1.3 or 1.3.x, open (not closed) and not delivered (Released with the tag check passed, core.mjs delivered)"


def delivered(s):
    """core.mjs `delivered` (core.mjs:318), the same words: Released (7), the tag check passed, the tag not wrong, the done-check not void."""
    tag, flags = s.get("tag") or {}, s.get("flags") or {}
    return s.get("stage") == 7 and bool(s.get("tag")) and tag.get("verified") is True and not tag.get("wrong") and not flags.get("done_void")


def in_human_scope(s):
    """8.3 (design 23-11, stage review rules section 3, the Report row: 'quarter-hour report and the morning report, release 1.3 only, open and not delivered'): is this row's line for the Human?
    The row as it is now: its release is 1.3 or 1.3.x (the test of ledger.py:324), it is not closed, it is not delivered. An unknown row, or one with no release, is not."""
    if not isinstance(s, dict):
        return False
    rel = s.get("release")
    return isinstance(rel, str) and (rel == "1.3" or rel.startswith("1.3.")) and not s.get("closed") and not delivered(s)


def human_report(con, since=0, now=None):
    """8.3: /api/human_report, the report lines of /api/report (scheduler.report_lines, nothing else) whose row is in the Human's scope now (in_human_scope); the others are left out, counted in `left_out`."""
    lines = report(con, since, now)
    keep = {t: in_human_scope(state(con, t)) for t in {x["ticket"] for x in lines}}
    return {"scope": HUMAN_SCOPE, "lines": [x for x in lines if keep[x["ticket"]]], "left_out": sum(1 for x in lines if not keep[x["ticket"]])}


def health(con):
    r = con.execute("SELECT (SELECT count(*) FROM tickets), (SELECT count(*) FROM events), (SELECT count(*) FROM rejected), (SELECT COALESCE(MAX(seq),0) FROM events)").fetchone()      # one statement: one moment
    return {"ok": True, "tickets": r[0], "events": r[1], "rejected": r[2], "last_seq": r[3]}


LISTS = {"stuck": stuck, "pinned": pinned, "held": held, "partial": partial, "alarms": alarms, "escalations": escalations, "rule_changed": rule_changed, "sweep_paused": sweep_paused, "no_progress": no_progress}
ROUTES = {"health", "ticket", "gates", "pipeline", *FILTERS, *LISTS}


def _filters(name, query):
    """The filters of a URL, each known to the route and with one value, or BadFilter (400) with its name."""
    q = parse_qs(query, keep_blank_values=True)
    for k, v in q.items():
        why = "is not known here" if k not in FILTERS.get(name, ()) else "is given twice" if len(v) > 1 else "is empty" if not v[0] else None
        if why:
            raise BadFilter("filter '%s' %s" % (k[:60], why))
    return {k: v[0] for k, v in q.items()}


def route(con, path, reached=None):
    """-> (status, body). The one place a URL becomes an answer. `reached`: the gate files read at the start (make_server); without it, those read at import."""
    if reached is None and GATE_REACHED is None:
        return 503, {"ok": False, "error": REFUSAL % GATE_FILES_WHY}
    reached = _reached(reached)
    try:
        u = urlparse(path)
    except ValueError:
        return 400, {"ok": False, "error": "not a path"}
    parts = [unquote(p) for p in u.path.split("/") if p]
    try:
        if parts[:1] != ["api"] or len(parts) < 2:
            return 404, {"ok": False, "error": "not found"}
        name, rest = parts[1], parts[2:]
        q = _filters(name, u.query) if name in ROUTES else {}
        if name == "health" and not rest:
            return 200, health(con)
        if name == "ticket" and len(rest) == 1:
            t = ticket(con, rest[0], reached)
            return (200, t) if t else (404, {"ok": False, "error": "no such ticket"})
        if name == "tickets" and not rest:
            return 200, tickets(con, q.get("stage"), q.get("owner"), q.get("release"), q.get("blocked"), q.get("limit", 100), q.get("offset", 0))
        if name == "history" and len(rest) == 1:
            return 200, {"ticket": rest[0], "events": history(con, rest[0], q.get("since", 0))}
        if name == "rejected" and not rest:
            return 200, {"rejected": rejected(con, q.get("ticket"), q.get("limit", 100)), "limit": _page(q.get("limit", 100))[0]}
        if name == "report" and not rest:
            _, _, since = _page(1, 0, q.get("since", 0))
            return 200, {"since": since, "lines": report(con, since, _int(q["now"]) if "now" in q else None)}
        if name == "human_report" and not rest:
            _, _, since = _page(1, 0, q.get("since", 0))
            return 200, dict(human_report(con, since, _int(q["now"]) if "now" in q else None), since=since)
        if name == "pipeline" and not rest:
            return 200, {"lines": pipeline_report(con)}
        if name in LISTS and not rest:
            return 200, {name: LISTS[name](con)}
        if name == "gates" and not rest:
            return 200, gates(con, reached)
        return 404, {"ok": False, "error": "not found"}
    except BadFilter as e:
        return 400, {"ok": False, "error": str(e)}
    except (ValueError, TypeError):
        return 400, {"ok": False, "error": "bad request"}
    except OldFile as e:
        return 503, {"ok": False, "error": str(e)}
    except EngineDown as e:
        return 503, {"ok": False, "error": str(e)}


def make_server(dbfile, port=0, rulesets=None):
    """A loopback server over a read-only connection per request. port 0 picks a free one (the tests do). The gate files (`rulesets`, the shipped folder by default) are read
    here, once: when they cannot be, every request is answered 503 with the reason (`refused` says it), never from old values."""
    reached, why = load_reached(rulesets)

    class H(BaseHTTPRequestHandler):
        def _send(self, status, body):
            data = json.dumps(body, sort_keys=True).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":                                  # the answer to a HEAD has no body
                self.wfile.write(data)

        def do_GET(self):
            if why is not None:
                return self._send(503, {"ok": False, "error": REFUSAL % why})
            try:
                con = open_readonly(dbfile)
                try:
                    got = route(con, self.path, reached)
                finally:
                    con.close()
            except Exception as e:  # noqa: BLE001  (gone, locked, no database, a table or column of another version: said, never a dropped connection)
                got = 503, {"ok": False, "error": f"the database cannot be read now: {type(e).__name__}: {e}"}
            self._send(*got)

        def _no(self):
            self._send(405, {"ok": False, "error": "read only: GET is the only method"})

        def __getattr__(self, name):                                    # any other method, whatever its name (the base class asks for do_<METHOD>)
            if name.startswith("do_"):
                return self._no
            raise AttributeError(name)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.refused = None if why is None else REFUSAL % why
    return srv


def main(argv=None, out=print):
    argv, o = list(sys.argv[1:] if argv is None else argv), {"--db": "bifrost.db", "--port": "8780"}
    while argv:
        x = argv.pop(0)
        if x not in o:
            out("REFUSED: unknown argument %s" % x)
            return 1
        if not argv or not argv[0] or argv[0].startswith("--"):
            out("REFUSED: %s needs a value" % x)
            return 1
        o[x] = argv.pop(0)
    port = digits(o["--port"])
    if port is None or port > 65535:
        out("REFUSED: --port %r is no port (0 to 65535)" % o["--port"])
        return 1
    srv = make_server(o["--db"], port)
    if getattr(srv, "refused", None):
        srv.server_close()
        out("REFUSED: " + srv.refused)
        return 1
    out("read API on http://127.0.0.1:%d/api/health (database %s, read only)" % (srv.server_address[1], o["--db"]))
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
