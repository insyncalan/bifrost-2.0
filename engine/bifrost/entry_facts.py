"""The entry-check fact gatherer: one facts.json per ticket, the input of `bifrost.entry_check`. Read-only: it opens the ledger with mode=ro, runs only `git rev-parse` and `git show` on origin/main, never calls gh or the network,
never writes the ledger and reads no clock (the caller gives --ts). A fact it did not read is the string "not checked: <reason>", never a guess, never "no change".
The board is read ONLY from --board-json, a file someone else made: {"queue_top": "<ticket>", "tickets": {"<ticket>": {..., "claim": {"owners": [..]}}}}; without it the board facts are not checked.
--stamps is a JSON file {"<ticket>": "<five-items hash the REVIEW APPROVE stamp names>"}: the stamp is current only when it names the exact hash of the body (ready.five_items_hash), stale when it names another, none when the ticket has no entry; without the file the stamp is not checked.
--bodies is a JSON file {"<ticket>": "<ticket body>"}; without it the facts that come from the body (files, depends_on, busy, five_hash.now) are not checked.
facts.json keys (PROPOSED shape, the entry check's own keys plus evidence): ticket, ts, head, pickup, queue_top, depends_on, files, busy, claim, five_hash{now,ready}, files_on_main{path: sha256}, lint{pass,codes}, stamp, tests, already_on_main, board, ledger{state, last_events, body_hash}, summary.
tests, lint and already_on_main come from the body: the names after `| test:` in the Five items, ready.ready_lint, and the test files of the cases marked (NEW) that already exist on origin/main.

    python3 -m bifrost.entry_facts --repo <git dir or worktree> --ledger <db> [--board-json FILE] [--bodies FILE] [--stamps FILE] --ticket 1233,1252 --out DIR --ts "29-11-2026 18:30"
    exit 0 every fact read, 1 some not checked, 2 usage"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys

from . import ready

NC = "not checked: "
MAIN = "origin/main"
FILE = re.compile(r"`([\w.\-]+(?:/[\w.\-]+)+\.\w+)`")
TESTNAME = re.compile(r"\|\s*test\s*:\s*([\w./:#\[\]-]+)\s*$", re.I)
NEW_TEST = re.compile(r"\(NEW\)\s*\|\s*test\s*:\s*([\w.\-]+(?:/[\w.\-]+)+\.\w+)", re.I)
DEPS = re.compile(r"(?im)^\s*depends on:?\s*(.+)$")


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
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), None
    except (OSError, ValueError) as e:
        return None, "%s file not read (%s)" % (what, type(e).__name__)


def ledger_rows(con, t):
    return con.execute("SELECT seq, kind, result, head, actor, time_dubai, body, evidence FROM event_log WHERE ticket = ? ORDER BY seq", (t,)).fetchall()


def stage_of_state(con, t):
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
    return None if r is None else r[0]


def body_dict(row):
    try:
        v = json.loads(row[6])
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def gather(t, ts, repo, con, why_db, bodies, why_bodies, board, why_board, stamps=None, why_stamps=None):
    f = {"ticket": t, "ts": ts}
    ok, out = git(repo, "rev-parse", "--verify", MAIN + "^{commit}")
    f["head"] = out.decode().strip() if ok and re.fullmatch(r"[0-9a-f]{40}", out.decode().strip()) else NC + ("%s did not give a sha" % MAIN if ok else out)
    # ledger
    led = {"state": NC + (why_db or "no ledger row for the ticket"), "last_events": NC + (why_db or "no ledger row for the ticket"), "body_hash": NC + (why_db or "no ledger row for the ticket")}
    f["pickup"] = f["five_hash"] = None
    pk = NC + (why_db or "no PICKUP_REQUESTED with a by field in the ledger")
    ready_hash = NC + (why_db or "no READY_CHECK_PASSED with a body_hash in the ledger")
    if con is not None:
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
        files = sorted(set(FILE.findall(body)))
        f["files"] = files
        f["files_on_main"] = {p: (hashlib.sha256(o).hexdigest() if ok_ else NC + o) for p in files for ok_, o in [_show(repo, p)]}
        deps = sorted({d for m in DEPS.findall(body) for d in re.findall(r"\d+", m)})
        f["depends_on"] = [{"ticket": d, "merged": _merged(con, d, why_db)} for d in deps]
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
    if con is None:
        f["busy"] = NC + why_db
    elif not isinstance(bodies, dict):
        f["busy"] = NC + why_bodies
    else:
        busy, miss = [], []
        for (o, st) in con.execute("SELECT ticket, stage FROM ticket_state WHERE stage BETWEEN 2 AND 4 ORDER BY ticket").fetchall():
            if o == t:
                continue
            if isinstance(bodies.get(o), str):
                busy.append({"ticket": o, "stage": st, "files": sorted(set(FILE.findall(bodies[o])))})
            else:
                miss.append(o)
        f["busy"] = NC + "no body for ticket(s) in stages 2-4: " + ", ".join(miss) if miss else busy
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
    f["summary"] = {"read": sorted(k for k in leaves if k not in nc), "not_checked": nc, "not_checked_top": sorted(k for k, v in f.items() if isnc(v)),
                    "counts": {"read": len(leaves) - len(nc), "not_checked": len(nc)}}
    return f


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
    for a in ("repo", "ledger", "ticket", "out", "ts"):
        ap.add_argument("--" + a, required=True)
    ap.add_argument("--board-json")
    ap.add_argument("--bodies")
    ap.add_argument("--stamps")
    try:
        a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit:
        return 2
    tickets = a.ticket.split(",")
    if not all(re.fullmatch(r"\d+", t) for t in tickets) or not a.ts.strip():
        print("usage: --ticket takes comma separated ticket numbers", file=sys.stderr)
        return 2
    con, why_db = None, None
    if not os.path.isfile(a.ledger):
        why_db = "ledger file not found"
    else:
        try:
            con = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(a.ledger), uri=True)
            con.execute("SELECT 1 FROM event_log LIMIT 1")
        except sqlite3.Error as e:
            con, why_db = None, "ledger not read (%s)" % type(e).__name__
    bodies, why_bodies = read_json(a.bodies, "bodies")
    board, why_board = read_json(a.board_json, "board")
    stamps, why_stamps = read_json(a.stamps, "stamps")
    some = False
    try:
        for t in sorted(set(tickets)):
            f = gather(t, a.ts, a.repo, con, why_db, bodies, why_bodies, board, why_board, stamps, why_stamps)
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
