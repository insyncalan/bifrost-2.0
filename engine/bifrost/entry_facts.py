"""The entry-check fact gatherer: one facts.json per ticket, the input of `bifrost.entry_check`. Read-only: it opens the ledger with mode=ro, runs only `git rev-parse` and `git show` on origin/main, never calls gh or the network,
never writes the ledger and reads no clock (the caller gives --ts). A fact it did not read is the string "not checked: <reason>", never a guess, never "no change".
The board is read ONLY from --board-json, a file someone else made: {"queue_top": "<ticket>", "tickets": {"<ticket>": {..., "claim": {"owners": [..]}}}}; without it the board facts are not checked.
--stamps is a JSON file {"<ticket>": "<five-items hash the REVIEW APPROVE stamp names>"}: the stamp is current only when it names the exact hash of the body (ready.five_items_hash), stale when it names another, none when the ticket has no entry; without the file the stamp is not checked.
--bodies is a JSON file {"<ticket>": "<ticket body>"}; without it the facts that come from the body (files, depends_on, busy, five_hash.now) are not checked.
facts.json keys (PROPOSED shape, the entry check's own keys plus evidence): ticket, ts, head, pickup, queue_top, depends_on, files, busy, claim, five_hash{now,ready}, files_on_main{path: sha256}, lint{pass,codes}, stamp, tests, already_on_main, board, ledger{state, last_events, body_hash}, summary.
tests, lint and already_on_main come from the body: the names after `| test:` in the Five items, ready.ready_lint, and the test files of the cases marked (NEW) that already exist on origin/main.

    python3 -m bifrost.entry_facts --repo <git dir or worktree> (--ledger <db> | --kv) [--board-json FILE] [--bodies FILE] [--stamps FILE] --ticket 1233,1252 --out DIR --ts "29-11-2026 18:30"
    exit 0 every fact read, 1 some not checked, 2 usage"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys

from . import regfile, entry_check, kv_ledger, kv_pickup_plan, ready

NC = "not checked: "
MAIN = "origin/main"
FILE = re.compile(r"`([\w.\-]+(?:/[\w.\-]+)+\.\w+)`")
NOT_EDITED = re.compile(r"(?i)^\W*not\s+(edited|touched|changed)\b")


# Row 2161: the real forms. PATHREF finds a path with or without backticks, a line number (:12 or :12-40) or a glob after it, an optional ./, and a root file with a known extension.
# Linear: no nested quantifier. The old FILE pattern is kept as it was (row 2118 pins it).
ROOT_EXT = "py|js|jsx|ts|tsx|json|md|txt|yml|yaml|css|html|sh|toml|cfg|ini|csv"
SLASHPATH = r"(?<![\w./:\-])(\./)?((?:[\w.\-*?]+/)+[\w.\-*?]+\.\w+)(?::\d+(?:-\d+)?)?(?![\w/])"
PATHREF = re.compile(SLASHPATH)
ROOTREF = re.compile(r"(?<![\w./:\-])()([\w\-]+\.(?:" + ROOT_EXT + r"))(?::\d+(?:-\d+)?)?(?![\w/])")      # a root file (CLAUDE.md) counts only inside backticks: bare names in prose are not paths (row 1415 pins that)
TICKS = re.compile(r"`([^`\n]*)`")
FILES_HEAD = re.compile(r"(?i)^[ \t]*(?:[#>]+|[-*+]|[0-9]+[.)])?[ \t]*(?:\*\*|__|_)?(files(?:[ \t]+(?:changed|to[ \t]+edit|touched|edited))?|touches|touched[ \t]+files)(?:\*\*|__|_)?[ \t]*:(?:\*\*|__)?[ \t]*(.*)$")      # a Files-like header: the word, then a colon (no nested quantifier)
BULLET = re.compile(r"^[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+")
NONE_WORDS = re.compile(r"(?i)^\W*(none|nothing|no|n/a|na|nobody|no one)\b")


def _norm_path(p):
    if "*" in p or "?" in p:
        return p.rsplit("/", 1)[0] + "/" if "/" in p else p      # a glob stands for its directory (LIMIT: the clash check compares whole paths)
    return p


def path_refs(line):
    out = [_norm_path(m.group(2)) for m in PATHREF.finditer(TICKS.sub(lambda t: " " + t.group(1) + " ", line))]
    for t in TICKS.findall(line):
        out += [_norm_path(m.group(2)) for m in ROOTREF.finditer(t.strip())]
    return out


LEFT_SKIP = {"and", "or", "also", "plus", "etc", "none", "nothing", "na", "n/a"}


def _leftover(text):
    """True when a Files value names a bare word or dot-name (`Makefile`, `x.py`) beside a path that was read: the word is dropped, so the line is NOT CHECKED (Hawkeye M1)."""
    rest = TICKS.sub(lambda t: " " + t.group(1) + " ", text)
    rest = re.sub(r"\([^()]*\)", " ", rest)      # a parenthetical such as (new) is a remark
    rest = PATHREF.sub(" ", rest)
    rest = ROOTREF.sub(" ", rest)
    rest = KEYTAIL.sub(" ", rest)      # row 2205: `path::key` names a key or section, not a bare word
    for item in re.split(r"[,;&+]|\band\b|\bor\b", rest):
        w = item.strip(" \t*_:()\"'.`")
        if w and w.lower() not in LEFT_SKIP and re.fullmatch(r"[\w.\-]+", w):
            return True
    return False


def files_status(body):
    """-> (paths, why). paths = touched_files(body) widened to the real forms (path_refs; the old FILE paths still count); why = None, or "not checked: ..." when a Files-like header (`Files:`, `Files changed:`, `Files to edit:`, `Touches:` ...)
    has no readable path on its line or in the lines under it up to the next blank line (never [] for that). A header with the path on the next line, such as `Files:` then `- `engine/x.py``, is read and is NOT a reason (Hawkeye, #1012).
    LIMIT: `Files: a b/c.py` reads only b/c.py (a bare name without a slash or a known extension in backticks is no path)."""
    lines = body.split("\n")
    out = {m for ln in lines for m in FILE.findall(ln)} | {m for ln in lines for m in path_refs(ln)}
    drop = {m for ln in lines if NOT_EDITED.search(ln) for m in FILE.findall(ln) + path_refs(ln)}
    why = None
    for i, ln in enumerate(lines):
        m = FILES_HEAD.match(ln)
        if not m:
            continue
        val = m.group(2).strip(" *:_")
        got = lambda x: bool(path_refs(x) or FILE.findall(x))      # noqa: E731
        bad = None      # PER LINE: every Files value that gives no path stays NOT CHECKED, even when another line gives one (Hawkeye M1-M4)
        if val:
            if (not got(ln) and not NONE_WORDS.match(val)) or (got(ln) and _leftover(val)):
                bad = ln
        else:
            items = []
            for nxt in lines[i + 1:i + 41]:
                if not nxt.strip():
                    break
                items.append(nxt)
            bullets = [x for x in items if BULLET.match(x)]
            if not items:
                bad = ln
            elif bullets:
                bad = next((x for x in bullets if (not got(x) and not NONE_WORDS.match(BULLET.sub("", x, 1).strip(" *:_"))) or (got(x) and _leftover(BULLET.sub("", x, 1)))), None)
            elif not any(got(x) for x in items) and not NONE_WORDS.match(items[0].strip(" *:_")):
                bad = ln
        if bad is not None:
            why = NC + "a Files line is there but no path can be read from it (%r)" % bad.strip()[:60]
    return sorted(out - drop), why


SCOPE_LINES = re.compile(r"(?<![0-9])([0-9]+)(?:-([0-9]+))?(?![0-9])")
KEYTAIL = re.compile(r"::([\w.\-]+)")


def files_scoped(body):
    """-> (specs, why). Same paths as files_status, but a path that a Files line gives with a line range (`path:A-B`, `path:A`) or a key or section (`path::key`) is returned as that spec text, one per range or key; a path with no scope on a Files line (or one the body only
    names elsewhere) stays the bare path = the whole file (row 2205: file_clash compares the scopes, a bare path clashes with every row on the file). Read-only, pure."""
    paths, why = files_status(body)
    known = set(paths)      # membership on a set: a list made this quadratic on a huge Files line (round 5)
    lines = body.split("\n")
    scoped = {}
    for i, ln in enumerate(lines):
        m = FILES_HEAD.match(ln)
        if not m:
            continue
        block = [ln]
        if not m.group(2).strip(" *:_"):
            for nxt in lines[i + 1:i + 41]:
                if not nxt.strip():
                    break
                block.append(nxt)
        for text in block:
            ex = TICKS.sub(lambda t: " " + t.group(1) + " ", text)
            for pm in PATHREF.finditer(ex):
                path = _norm_path(pm.group(2))
                if "*" in pm.group(2) or "?" in pm.group(2) or path not in known:
                    continue
                k = KEYTAIL.match(ex, pm.end())      # no slice of the rest of the line per match (quadratic on a huge Files line, round 5 read)
                if k:
                    scoped.setdefault(path, set()).add(path + "::" + k.group(1))
                    continue
                if ex.startswith("::", pm.end()):
                    scoped.setdefault(path, set()).add(path + "::")
                    continue
                whole = pm.group(0)
                r = whole[whole.index(pm.group(2)) + len(pm.group(2)):]
                if r.startswith(":"):
                    scoped.setdefault(path, set()).add(path + r)
    out = []
    for p_ in paths:
        out += sorted(scoped[p_]) if p_ in scoped else [p_]
    return out, why


def touched_files(body):
    """The paths the ticket says it touches: every backticked path (FILE) in the body, MINUS the paths named on lines that START `Not edited` / `Not touched` / `Not changed` (path level: the path is
    dropped from the set). No other line is skipped, a Guarded line included, and a mixed line such as `Edits a.py; b.py is not edited` keeps both paths (it does not start with the words).
    clark-plan #2118: row 1415 named store.py as not edited and was held for a clash with an open PR on store.py. LIMIT: a path named on a `Not edited` line is dropped even if another line says it is
    edited (Hawkeye read, Jarvis 06-12 20:24)."""
    lines = body.split("\n")
    return files_status(body)[0]


TESTNAME = re.compile(r"\|\s*test\s*:\s*([\w./:#\[\]-]+)\s*$", re.I)
NEW_TEST = re.compile(r"\(NEW\)\s*\|\s*test\s*:\s*([\w.\-]+(?:/[\w.\-]+)+\.\w+)", re.I)
DEPS = re.compile(r"(?i)[ \t]*depends on:?[ \t]*(.+)")                    # matched on ONE line: the number is on the same line as the words
DEPNUMS = re.compile(r"[ \t:*_)]*#?[^\sA-Za-z,;&+]+(?:(?:[ \t,;&+]|and)+#?[^\sA-Za-z,;&+]+)*")      # the items straight after the words: no ASCII letter starts an item, so `the weather in 2026` is no list; a non-ASCII digit item (`#\uff17`, `\u0669`) is skipped, the ASCII numbers on the line are read (row 2089 pin)
DEPS_ANY = re.compile(r"(?i)depends[ \t_*-]*on")      # row 2161: ANY line that has the words (any prefix, any case, `Depends-on`, `_Depends on_`), used by depends_status only (depends_lines and DEPS are pinned by row 2090)


def depends_lines(body):
    """The text after `depends on` of every line that has it (same line only; linear in the body)."""
    return [m.group(1) for ln in body.split("\n") for m in [DEPS.match(ln)] if m]


def depends_status(body):
    """-> (numbers, why): the dependency numbers (as text, sorted) after `depends on` on every line that has the words (any prefix, any case: `- Depends on 9`, `**Depends on:** 9`, `1. depends on #9`, `Depends-on 9`); why = None, or "not checked: ..." when
    such a line has no number after the words and does not say none: it FAILS CLOSED, never []. The number on the NEXT line is not read (row 2090 AP2 stays). [] only when no line has the words or it says none."""
    nums, why = set(), None
    for ln in body.split("\n"):
        w = DEPS_ANY.search(ln)
        if not w:
            continue
        lead = DEPNUMS.match(ln[w.end():]) if w.start() <= 24 else None      # numbers only straight after the words (a prefix such as `- **`, `1.`, `Note:` before them is fine); `Depends on the weather in 2026` gives none: NOT CHECKED (Hawkeye M5)
        m = lead.group(0) if lead else ""
        found = re.findall(r"[0-9]+", m)
        if found:
            nums.update(found)
        elif not NONE_WORDS.match(ln[w.end():].strip(" *:_)-")):
            why = NC + "a Depends on line is there but names no ticket number (%r)" % ln.strip()[:60]
    return sorted(nums), why


def busy_facts(pairs, bodies, t):
    """PURE. pairs = [(ticket, stage)] of the tickets in stages 2-4; bodies = {ticket: text}. -> [{ticket, stage, files}] or "not checked: ..." (a body missing, or a Files-like header with no readable path: the clash check cannot be done, never a vacuous []; row 2161)."""
    busy, miss, unread = [], [], []
    for (o, st) in pairs:
        if o == t:
            continue
        if isinstance(bodies.get(o), str):
            paths, why = files_scoped(bodies[o])
            if why:
                unread.append("%s (%s)" % (o, why.replace(NC, "", 1)))
            else:
                busy.append({"ticket": o, "stage": st, "files": paths})
        else:
            miss.append(o)
    if miss or unread:
        return NC + "; ".join(([("no body for ticket(s) in stages 2-4: " + ", ".join(miss))] if miss else []) + (["files not readable for " + ", ".join(unread)] if unread else []))
    return busy


def isnc(v):
    return isinstance(v, str) and v.startswith(NC)


def git(repo, *args):
    """-> (True, bytes) or (False, reason). A git error is never an empty answer."""
    try:
        p = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "git did not run (%s)" % type(e).__name__
    if p.returncode:
        return False, "git %s failed: %s" % (args[0], (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["no message"])[0][:120])
    return True, p.stdout


def read_json(path, what):
    if not path:
        return None, "no %s file given" % what
    try:
        return json.loads(regfile.read_regular_text(path)), None
    except (OSError, ValueError) as e:
        if type(e) in (OSError, ValueError):      # not a regular file, or over the cap (regfile): ONE line, the approved wording
            print("NOT CHECKED: %s file not read (%s)" % (what, type(e).__name__), file=sys.stderr)
        return None, "%s file not read (%s)" % (what, type(e).__name__)


def ledger_rows(con, t):
    return con.execute("SELECT seq, kind, result, head, actor, time_dubai, body, evidence FROM event_log WHERE ticket = ? ORDER BY seq", (t,)).fetchall()


def stage_of_state(con, t):
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
    return None if r is None else r[0]


def kv_ledger_facts(rows, t):
    """PURE. (ledger dict, pickup, ready hash) of ticket t from rows = {ticket: row dict} of the KV: the stage by name and the row's ready_hash; the event facts (last events, body hash, who asked for the pick-up) are not in a KV row: not checked, never guessed."""
    row = rows.get(t)
    if not isinstance(row, dict):
        w = NC + "no row for the ticket in the KV"
        return {"state": w, "last_events": w, "body_hash": w}, w, w
    nev = NC + "the KV row holds no event log"
    state = kv_ledger.kv_stage_name(row) + (" (%s)" % row["sub_state"] if row.get("sub_state") else "")
    rh = row.get("ready_hash")
    return {"state": state, "last_events": nev, "body_hash": nev}, nev, rh if rh not in (None, "") else NC + "the KV row has no ready_hash"


def kv_merged(rows, dep):
    """PURE. True when the dependency's engine stage is 5 or more, False below; not checked without a row."""
    if not isinstance(rows.get(dep), dict):
        return NC + "ticket %s is not in the KV" % dep
    return kv_ledger.row_engine_stage(rows[dep], dep)[0] >= 5


def kv_busy(rows, t):
    """PURE. [(ticket, engine stage)] of the tickets in engine stages 2-4 other than t, in ticket (text) order."""
    st = kv_ledger.engine_stages_of(rows)
    return [(o, st[o]) for o in sorted(st) if o != t and 2 <= st[o] <= 4]


def kv_read(kvl):
    """I/O wrapper: the one read is kvl.rows(). -> (rows, NOT CHECKED lines): keys whose read failed and rows outside the stage rules."""
    rows = kvl.rows()
    outside = kv_ledger.engine_stages_split(rows)[1]
    return rows, kvl.failed_lines() + kv_ledger.outside_lines(outside)


def body_dict(row):
    try:
        v = json.loads(row[6])
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def gather(t, ts, repo, con, why_db, bodies, why_bodies, board, why_board, stamps=None, why_stamps=None, kv=None, _row=False):
    """kv: rows = {ticket: row dict} of the KV instead of con (the ledger facts then come from kv_ledger_facts, kv_merged, kv_busy).
    _row: the facts of a queue row ahead of the ticket (no queue_rows of its own, no summary); the caller gives it the ticket's pickup."""
    f = {"ticket": t, "ts": ts}
    ok, out = git(repo, "rev-parse", "--verify", MAIN + "^{commit}")
    f["head"] = out.decode().strip() if ok and re.fullmatch(r"[0-9a-f]{40}", out.decode().strip()) else NC + ("%s did not give a sha" % MAIN if ok else out)
    # ledger
    led = {"state": NC + (why_db or "no ledger row for the ticket"), "last_events": NC + (why_db or "no ledger row for the ticket"), "body_hash": NC + (why_db or "no ledger row for the ticket")}
    f["pickup"] = f["five_hash"] = None
    pk = NC + (why_db or "no PICKUP_REQUESTED with a by field in the ledger")
    ready_hash = NC + (why_db or "no READY_CHECK_PASSED with a body_hash in the ledger")
    if kv is not None:
        led, pk, ready_hash = kv_ledger_facts(kv, t)
    elif con is not None:
        rows = ledger_rows(con, t)
        st = con.execute("SELECT state FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
        if rows and st:
            try:
                led["state"] = json.loads(st[0])["state"]
            except (ValueError, KeyError, TypeError):
                led["state"] = NC + "ticket_state row not readable"
            led["last_events"] = [{"seq": r[0], "kind": r[1], "result": r[2], "head": r[3], "actor": r[4], "time": r[5]} for r in reversed(rows[-3:])]
            hs = [body_dict(r).get("body_hash") for r in rows if body_dict(r).get("body_hash")]
            led["body_hash"] = hs[-1] if hs else NC + "no event of the ticket carries a body_hash"
            rh = [body_dict(r).get("body_hash") for r in rows if r[1] == "READY_CHECK_PASSED" and body_dict(r).get("body_hash")]
            ready_hash = rh[-1] if rh else NC + "no READY_CHECK_PASSED with a body_hash in the ledger"
            for r in reversed(rows):
                b = body_dict(r)
                if r[1] == "PICKUP_REQUESTED" and b.get("by"):
                    pk = {"by": b["by"], "quote": b.get("quote"), "actor": r[4], "time": r[5], "pr": b.get("pr")}
                    break
    f["ledger"], f["pickup"] = led, pk
    # body facts
    body = bodies.get(t) if isinstance(bodies, dict) else None
    nb = NC + (why_bodies or "no body for ticket %s in the bodies file" % t)
    now = nb
    if isinstance(body, str):
        h = ready.five_items_hash(body)
        now = h if h else NC + "the body has no Five items section"
    f["five_hash"] = {"now": now, "ready": ready_hash}
    if not isinstance(body, str):
        f["files"] = f["files_on_main"] = f["depends_on"] = nb
    else:
        files, fwhy = files_status(body)
        f["files"] = fwhy or files_scoped(body)[0]
        f["files_unreadable"] = {} if fwhy else unreadable_scopes(repo, f["files"])
        f["files_on_main"] = fwhy or {p: (hashlib.sha256(o).hexdigest() if ok_ else NC + o) for p in files for ok_, o in [_show(repo, p)]}
        deps, dwhy = depends_status(body)
        f["depends_on"] = dwhy or [{"ticket": d, "merged": kv_merged(kv, d) if kv is not None else _merged(con, d, why_db)} for d in deps]
    # the ticket's own facts: lint, named tests, the stamp on the exact hash, new files already on main
    nbs = NC + (why_bodies or "no body for ticket %s in the bodies file" % t)
    if isinstance(body, str):
        ok_, _n, codes = ready.ready_lint(body)
        f["lint"] = {"pass": ok_, "codes": codes}
        f["tests"] = [m.group(1) for m in (TESTNAME.search(ln) for ln in (ready.section_lines(body) or [])) if m]
        adds = sorted({m.group(1) for ln in (ready.section_lines(body) or []) for m in [NEW_TEST.search(ln)] if m})
        f["already_on_main"] = [p for p in adds if _show(repo, p)[0]] if f["head"] and not isnc(f["head"]) else NC + "main was not read"
    else:
        f["lint"] = f["tests"] = f["already_on_main"] = nbs
    if not isinstance(stamps, dict):
        f["stamp"] = NC + (why_stamps or "no stamps file given")
    elif isnc(now):
        f["stamp"] = now
    elif stamps.get(t) is None:
        f["stamp"] = "none"
    else:
        f["stamp"] = "current" if stamps[t] == now else "stale"
    # busy: tickets in stages 2-4 and the files their bodies name
    if con is None and kv is None:
        f["busy"] = NC + why_db
    elif not isinstance(bodies, dict):
        f["busy"] = NC + why_bodies
    else:
        f["busy"] = busy_facts(kv_busy(kv, t) if kv is not None else con.execute("SELECT ticket, stage FROM ticket_state WHERE stage BETWEEN 2 AND 4 ORDER BY ticket").fetchall(), bodies, t)
    # board
    tk = board.get("tickets") if isinstance(board, dict) and isinstance(board.get("tickets"), dict) else None
    if board is None or tk is None:
        w = NC + (why_board or "the board file has no tickets object")
        f["board"] = f["queue_top"] = f["claim"] = w
    else:
        f["board"] = tk[t] if t in tk else NC + "ticket %s is not in the board file" % t
        f["queue_top"] = str(board["queue_top"]) if board.get("queue_top") is not None else NC + "the board file has no queue_top"
        c = tk[t].get("claim") if isinstance(tk.get(t), dict) else None
        f["claim"] = c if c is not None else NC + "the board entry has no claim"
    if not _row:
        rows = queue_rows(t, f, ts, repo, con, why_db, bodies, why_bodies, board, stamps, why_stamps, kv)
        if rows is not None:
            f["queue_rows"] = rows
    leaves = {}
    for k in sorted(f):
        if k in ("ticket", "ts"):
            continue
        v = f[k]
        if k in ("ledger", "five_hash", "files_on_main") and isinstance(v, dict):
            for kk in v:
                leaves[k + "." + kk] = v[kk]
        else:
            leaves[k] = v
    nc = sorted(k for k, v in leaves.items() if isnc(v))
    if _row:
        return f
    f["summary"] = {"read": sorted(k for k in leaves if k not in nc), "not_checked": nc, "not_checked_top": sorted(k for k, v in f.items() if isnc(v)),
                    "counts": {"read": len(leaves) - len(nc), "not_checked": len(nc)}}
    return f


def queue_rows(t, own, ts, repo, con, why_db, bodies, why_bodies, board, stamps, why_stamps, kv):
    """The `queue_rows` fact: the facts of the queue rows ahead of ticket t, in queue order, from the board file's optional `queue` list (ranked, top first), each built by gather() itself (the same code as the ticket's own facts)
    and given the ticket's pickup and head (the pickup is asked for the ticket, not for the rows ahead). A row that is past stage 1 is left out (it is not waiting). COST: nothing leaves the machine (no gh, no network); a built row costs
    one git rev-parse, one git show per file its body names, a few ledger reads (or none in --kv: the one KV read is shared); the walk is bounded by the rows AHEAD of t and stops at the first row that passes its other gates
    (later rows do not matter) or whose gates cannot be read (NOT CHECKED, the top is undecided). None (key absent, the old `queue_top` stays) without a `queue` list or when t is not in it."""
    q = board.get("queue") if isinstance(board, dict) else None

    def passed_stage_1(x):
        s = kv_pickup_plan.row_stage(kv.get(x))[0] if kv is not None else (stage_of_state(con, x) if con is not None else None)
        return s not in (None, 1)

    def build(x):
        r = gather(x, ts, repo, con, why_db, bodies, why_bodies, board, None, stamps, why_stamps, kv=kv, _row=True)
        r["pickup"], r["head"] = own["pickup"], own["head"]
        return r
    return entry_check.collect_queue_rows(q, t, dict(own), build, passed_stage_1)


SHOW_CAP = 4 * 1024 * 1024      # a file bigger than this at the base is unreadable for a scope check, never read whole into the check
CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def unreadable_scopes(repo, specs):
    """-> {path: short reason} for the entries of `specs` (files_scoped output) whose scope is a line range or a key and whose file cannot be used at the base: missing, not read (a failed git read fails closed),
    over SHOW_CAP, a path with a control character, a range that starts past the last line, a ::key on a *.json file that is not parseable JSON with a top-level object. A whole-file entry is never read.
    One git read per distinct path, read-only. Reasons are escaped and capped; nothing raises on hostile content."""
    want = {}
    for e in specs if isinstance(specs, list) else []:
        raw, scope, _why = entry_check._spec0(e)
        if isinstance(raw, str) and scope not in (None, "bad"):
            path, nwhy = entry_check.norm_path(raw)
            if path:
                want.setdefault(path, []).append(scope)
            elif CTRL.search(raw):      # scope_clash treats it as a bad entry (a clash); the escaped key stays for the readers of this fact
                want.setdefault(raw, []).append(scope)
    out = {}
    for path, scopes in want.items():
        if CTRL.search(path):
            out[entry_check._esc(path, 60)] = "the path has a control character"
            continue
        ok, data = _show(repo, path)
        if not ok:
            out[path] = entry_check._esc(data, 100) if isinstance(data, str) else "the file could not be read at the base"
            continue
        if len(data) > SHOW_CAP:
            out[path] = "the file is over %d bytes" % SHOW_CAP
            continue
        text = data.decode("utf-8", "replace")
        why = None
        for sc in scopes:
            if sc[0] == "lines" and text.count("\n") + (0 if text.endswith("\n") or not text else 1) < sc[1]:
                why = "the file has fewer lines than the range start %d" % sc[1]
            elif sc[0] == "key" and path.endswith(".json"):
                try:
                    doc = json.loads(text)
                except (ValueError, RecursionError):
                    why = "the JSON could not be parsed"
                else:
                    if not isinstance(doc, dict):
                        why = "the JSON has no top-level keys"
            if why:
                break
        if why:
            out[path] = why
    return out


def _show(repo, path):
    ok, out = git(repo, "show", "%s:%s" % (MAIN, path))
    return (ok, out)


def _merged(con, dep, why_db):
    if con is None:
        return NC + why_db
    st = stage_of_state(con, dep)
    return NC + "ticket %s is not in the ledger" % dep if st is None else st >= 5


def main(argv=None):
    ap = argparse.ArgumentParser(prog="entry_facts")
    for a in ("repo", "ticket", "out", "ts"):
        ap.add_argument("--" + a, required=True)
    ap.add_argument("--ledger")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS, kv_ledger.cli_open('entry-facts'); tower python) instead of --ledger; read only")
    ap.add_argument("--board-json")
    ap.add_argument("--bodies")
    ap.add_argument("--stamps")
    try:
        a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit:
        return 2
    rc = kv_ledger.refuse_cli(a.kv, a.ledger)
    if rc:
        return rc
    if not a.kv and not a.ledger:
        print("usage: --ledger is required (or --kv)", file=sys.stderr)
        return 2
    tickets = a.ticket.split(",")
    if not all(re.fullmatch(r"[0-9]+", t) for t in tickets) or not a.ts.strip():
        print("usage: --ticket takes comma separated ticket numbers", file=sys.stderr)
        return 2
    con, why_db, kv, kvl = None, None, None, None
    if a.kv:
        kvl = kv_ledger.cli_open("entry-facts")
        if kvl is None:
            return 2
        try:
            kv, lines = kv_read(kvl)
        finally:
            kvl.close()
        if lines:
            print("\n".join(lines), file=sys.stderr)
            return 2
    else:
        fd = None
        try:
            fd = regfile.open_fd(a.ledger)      # opened once, never blocks; a symlink, a FIFO, a folder is refused; sqlite reads THIS file, not the path again
            con = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
            con.execute("SELECT 1 FROM event_log LIMIT 1")
        except FileNotFoundError:
            con, why_db = None, "ledger file not found"
        except (sqlite3.Error, OSError) as e:
            con, why_db = None, "ledger not read (%s)" % type(e).__name__
            if type(e) is OSError:
                print("NOT CHECKED: ledger file not read (OSError)", file=sys.stderr)
        finally:
            if fd is not None:
                os.close(fd)
    bodies, why_bodies = read_json(a.bodies, "bodies")
    board, why_board = read_json(a.board_json, "board")
    stamps, why_stamps = read_json(a.stamps, "stamps")
    some = False
    try:
        for t in sorted(set(tickets)):
            try:
                f = gather(t, a.ts, a.repo, con, why_db, bodies, why_bodies, board, why_board, stamps, why_stamps, kv=kv)
            except sqlite3.OperationalError as e:
                if con is None or "no such table: ticket_state" not in str(e):
                    raise
                con.close()      # the ledger has no ticket_state table: ONE line, then the facts without a ledger
                con, why_db = None, "ledger not read (OperationalError)"
                print("NOT CHECKED: ledger file not read (OperationalError)", file=sys.stderr)
                f = gather(t, a.ts, a.repo, con, why_db, bodies, why_bodies, board, why_board, stamps, why_stamps, kv=kv)
            some = some or bool(f["summary"]["not_checked"])
            d = os.path.join(a.out, t)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "facts.json"), "w", encoding="utf-8") as fh:
                fh.write(json.dumps(f, sort_keys=True, indent=1) + "\n")
            print("%s read=%d not_checked=%d" % (t, f["summary"]["counts"]["read"], f["summary"]["counts"]["not_checked"]))
    finally:
        if con is not None:
            con.close()
    return 1 if some else 0


if __name__ == "__main__":
    raise SystemExit(main())
