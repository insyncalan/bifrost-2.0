#!/usr/bin/env python3
"""G13 F4 caller (row 1826): ONE release tick, for cron. Reads the ledger, builds the inputs of bifrost.release_trigger.release_tick and, with --apply, lets it move stage-5 tickets of the newest published tag to 6.

    python3 tools/release_tick.py --db LEDGER --state FILE [--repo GITDIR] [--lock-file FILE] [--apply] [--json]

Inputs, all from the ledger (read-only unless --apply): tickets = every ticket_state row with its events (kind, evidence); events = the NEWEST RELEASE_PUBLISHED only (event_log, and the feed's inbox: the ledger refuses it, it has no ticket row) (an older tag is never re-checked: a ticket merged after it would be written as failed);
newest_tag_fact = the same row, so the backstop and the event path agree. checked_for = engine/release/in_tag.check_tag on --repo (default: the repo this file is in), git injected (`git=`).
DRY is the default: nothing is written, the state file is not touched, the ledger is opened read-only. --apply: live=True, the writer sends the "ledger" step (RELEASE_CHECK_PASSED) through Collector -> feed.envelope -> ledger.submit;
the "board" and "issue_close" steps go to the injected board= / close= callables. No --board-cmd exists in the tree, so by default they raise "not wired: NOT CHECKED": the ledger event lands, the ticket is listed as moved, board and close are NOT CHECKED.
--state: json {"done": [[ticket, tag]], "moved": [[ticket, tag]]}, rewritten after an --apply so a second run repeats nothing. A missing file is empty; an unreadable one is exit 2.
One line is printed (with --json the report json first). Exit 0 ran (also a no-op), 1 something is NOT CHECKED or failed (git unreadable, a write failed, board/close not wired, a ticket not in the tag), 2 the ledger or state could not be read, or a crash.
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('release-tick'); tower python) instead of --db, DRY ONLY: --kv with --db is REFUSED (exit 2, nothing opened), --kv with --apply is "NOT CHECKED: --apply is not built for --kv" (exit 2). Tickets and their engine stage come from the KV rows by name (kv_ledger.row_engine_stage: engine 5 Merged = KV 7); only engine 5 is wired.
The merge sha is NOT in the KV row: it is read as a plain dict field row["gh_state"]["merge_sha"] when the row has one, else the ticket is "NOT CHECKED: no merge sha" (release_wire says it). The published tag is NOT in the KV: --published FILE (json {tag, actor, when}, made by the caller; the tool never calls GitHub), absent or unreadable = NOT CHECKED, exit 2.
--state is optional with --kv (read for done/moved, never written); without it done/moved are taken as empty and the line says so. A key whose read failed and a row with a stage outside 0..8 or a pair outside the rules are NOT CHECKED (listed, exit 2). The tag-in-git check (--repo) is unchanged.
LIMIT: the live KV path is NOT CHECKED here (no NATS access in the build); the live board, the issue close and the real git tag are NOT CHECKED here (tests stub them). The moved tickets leave stage 5, so release_tick does not redrive their board/close: the daily drift's release_fix covers the board."""
import argparse
import datetime
import fcntl
import json
import os
import sqlite3
import subprocess
import sys

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import db, feed, kv_ledger, ledger, release_trigger  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
from release import in_tag  # noqa: E402


def not_wired(item):
    raise RuntimeError("not wired: NOT CHECKED (%s)" % item["kind"])


def read_inputs(path):
    """-> (events, tickets, newest_tag_fact) from a read-only ledger."""
    con = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(path), uri=True)
    con.row_factory = sqlite3.Row
    try:
        tickets = {}
        for r in con.execute("SELECT ticket, stage FROM ticket_state ORDER BY ticket"):
            tickets[r["ticket"]] = {"stage": r["stage"], "events": []}
        for r in con.execute("SELECT ticket, kind, evidence FROM event_log WHERE kind = 'MERGED' ORDER BY id"):
            if r["ticket"] in tickets:
                tickets[r["ticket"]]["events"].append({"kind": r["kind"], "evidence": r["evidence"]})
        pubs = [(r["ts"], r["id"], r["evidence"], r["actor"], r["time_dubai"]) for r in con.execute(
            "SELECT id, ts, evidence, actor, time_dubai FROM event_log WHERE kind = 'RELEASE_PUBLISHED' AND evidence IS NOT NULL")]
        for r in con.execute("SELECT id, payload FROM inbox WHERE payload LIKE '%RELEASE_PUBLISHED%'"):      # the ledger refuses it (no ticket row): the feed's inbox still holds the envelope
            try:
                e = json.loads(r["payload"])
                ev = e["event"]
                if ev.get("type") == "RELEASE_PUBLISHED" and isinstance(ev.get("evidence"), str) and ev["evidence"]:
                    pubs.append((int(e["ts"]), r["id"], ev["evidence"], e.get("actor"), datetime.datetime.fromtimestamp(int(e["ts"]), DUBAI).isoformat()))
            except (ValueError, KeyError, TypeError):
                continue
        p = max(pubs, key=lambda x: (x[0], x[1])) if pubs else None
    finally:
        con.close()
    if not p:
        return [], tickets, None
    return ([{"type": "RELEASE_PUBLISHED", "evidence": p[2], "actor": p[3], "when": p[4]}], tickets, {"tag": p[2], "published": True, "actor": p[3], "when": p[4]})


def kv_tickets(rows):
    """PURE. rows = {ticket: KV row dict} -> ({ticket: {"stage": engine stage, "events": [MERGED event when gh_state.merge_sha is there]}}, [NOT CHECKED line]).
    A row outside the stage rules is NOT CHECKED and left out; a non-dict row is no row. A row without gh_state.merge_sha has no MERGED event (release_wire then says "no merge sha")."""
    tickets, nc = {}, []
    split, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(split, key=lambda x: (len(str(x)), str(x))):
        gh = kv_ledger.field_of(rows[t], "gh_state")
        sha = gh.get("merge_sha") if isinstance(gh, dict) else None
        tickets[str(t)] = {"stage": split[t], "events": [{"kind": "MERGED", "evidence": sha}] if isinstance(sha, str) and sha else []}
    return tickets, nc


def kv_published(pub):
    """PURE. The caller's published-tag json {tag, actor, when} -> (events, newest_tag_fact, NOT CHECKED line or None). None or a bad shape is NOT CHECKED."""
    if pub is None:
        return [], None, "NOT CHECKED: no --published file: the published tag is not in the KV"
    if not isinstance(pub, dict) or not isinstance(pub.get("tag"), str) or not pub["tag"]:
        return [], None, "NOT CHECKED: the --published file has no tag"
    when = pub.get("when")
    return ([{"type": "RELEASE_PUBLISHED", "evidence": pub["tag"], "actor": pub.get("actor"), "when": when}],
            {"tag": pub["tag"], "published": True, "actor": pub.get("actor"), "when": when}, None)


def run_kv(kvl, pub, done, checked_for):
    """I/O wrapper: the one read is kvl.rows(). DRY: live is never True and no writer exists. -> (report, [NOT CHECKED line of the read])."""
    rows = kvl.rows()
    tickets, nc = kv_tickets(rows)
    events, fact, why = kv_published(pub)
    nc = kvl.failed_lines() + nc + ([why] if why else [])
    rep = release_trigger.release_tick(events, tickets, fact, done, checked_for, live=False)
    return rep, nc


def main_kv(a, out, git):
    if a.apply:
        print("NOT CHECKED: --apply is not built for --kv", file=sys.stderr)
        return 2
    done = moved = set()
    pub = None
    try:
        if a.state and os.path.isfile(a.state):
            with open(a.state) as f:
                st = json.load(f)
            if not isinstance(st, dict):
                raise ValueError("state")
            done, moved = {tuple(x) for x in st.get("done", [])}, {tuple(x) for x in st.get("moved", [])}
    except (OSError, ValueError, TypeError):
        out("release_tick not_checked (the state file is not readable)")
        return 2
    if a.published:
        try:
            with open(a.published) as f:
                pub = json.load(f)
        except (OSError, ValueError):
            pub = {}
    kvl = kv_ledger.cli_open("release-tick")
    if kvl is None:
        return 2
    try:
        rep, nc = run_kv(kvl, pub, done, lambda tag, rows: in_tag.check_tag(rows, tag, a.repo, run=git))
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    if not a.state:
        nc.append("NOT CHECKED: --state not given: done/moved taken as empty")
    if a.json:
        out(json.dumps(rep, sort_keys=True, default=list))
    for x in nc:
        out(x)
    for n in rep["not_checked"]:
        out("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
    out(line(rep, False).replace("dry-run", "kv dry-run") + " kv_not_checked=%d" % len(nc))
    return 2 if nc else (1 if rep["not_checked"] or rep["failed"] else 0)


def ledger_writer(path, board, close):
    state = {}

    def write(item):
        if item["kind"] == "ledger":
            if "con" not in state:
                state["con"] = db.migrate(db.connect(path))
            evs = Collector().ingest(item["item"])
            if not evs:
                raise RuntimeError("the collector took no event from the release check")
            for e in evs:
                res = ledger.submit(state["con"], feed.envelope(e), 1)
                if res["status"] not in ("accepted", "duplicate"):
                    raise RuntimeError("ledger refused: %s" % (res,))
        elif item["kind"] == "board":
            board(item)
        elif item["kind"] == "issue_close":
            close(item)
        else:
            raise RuntimeError("unknown step %r" % item["kind"])
    return write, state


def line(rep, applied):
    return "release_tick trigger=%s tag=%s writes=%d done=%d moved=%d listed=%d not_checked=%d %s" % (
        rep["trigger"], rep["tag"], rep["writes"], len(rep["done"]), len(rep["moved"]), len(rep["listed"]), len(rep["not_checked"]), "applied" if applied else "dry-run")


def main(argv=None, out=print, git=subprocess, board=not_wired, close=not_wired):
    ap = argparse.ArgumentParser(description="G13 F4: one release tick")
    ap.add_argument("--db")
    ap.add_argument("--state")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; dry only; tower python only")
    ap.add_argument("--published", help="with --kv: json {tag, actor, when} of the published release, made by the caller")
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--lock-file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and not (a.db and a.state):
        ap.error("--db and --state are required (or --kv)")
    if a.published and not a.kv:
        ap.error("--published is for --kv")
    lock = open(a.lock_file, "a") if a.lock_file else None
    try:
        if lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                out("release_tick skipped: another run holds the lock")
                return 0
        if a.kv:
            return main_kv(a, out, git)
        if not os.path.isfile(a.db):
            out("release_tick not_checked (the ledger file is not there)")
            return 2
        try:
            st = {}
            if os.path.isfile(a.state):
                with open(a.state) as f:
                    st = json.load(f)
            if not isinstance(st, dict):
                raise ValueError("state")
            done, moved = {tuple(x) for x in st.get("done", [])}, {tuple(x) for x in st.get("moved", [])}
        except (OSError, ValueError, TypeError):
            out("release_tick not_checked (the state file is not readable)")
            return 2
        events, tickets, fact = read_inputs(a.db)
        write, wstate = ledger_writer(a.db, board, close) if a.apply else (None, {})
        rep = release_trigger.release_tick(events, tickets, fact, done, lambda tag, rows: in_tag.check_tag(rows, tag, a.repo, run=git), live=a.apply, write=write, moved=moved)
        if a.apply:
            done |= set(map(tuple, rep["done"]))
            moved = (moved | set(map(tuple, rep["moved"]))) - done
            tmp = a.state + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"done": sorted(done), "moved": sorted(moved)}, f)
            os.replace(tmp, a.state)
        if a.json:
            out(json.dumps(rep, sort_keys=True, default=list))
        for n in rep["not_checked"]:
            out("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
        out(line(rep, a.apply))
        return 1 if rep["not_checked"] or rep["failed"] else 0
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("release_tick not_checked (crash: %s)" % type(e).__name__)
        return 2
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    sys.exit(main())
