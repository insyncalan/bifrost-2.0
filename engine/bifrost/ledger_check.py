"""P11 step A4 (docs/p11-cutover/steps.md): the three checks of a ledger file, read-only on every input. Standard library only.
`selfcheck`: counts, schema version, per-ticket sequence gaps, event id uniqueness, orphan rows, and the state table against the state computed again from the events.
`verify_backup`: the backup file against the ledger by event counts and by the chained checksum of the event log.
`rebuild`: the state table made again from the event log into a NEW file (never in place, never over a file that is there).
Each returns a dict with "code": 0 ok, 1 a problem was found, 2 not checked (the file is not a readable ledger, the backup is not there); "lines" are the readable findings.
Not copied by `rebuild`: inbox, outbox, rejected, watch_state (they are queues, not the log)."""
import json
import os
import sqlite3
import tempfile

from . import dume, seed

NOT_CHECKED = 2


def replay_decide(state, env):
    """The fold a ledger file is replayed with: seed.decide (the fold plus the release, seed and engine keys) for a ticket the seed wrote (its SEEDED_FROM_OLD_LEDGER event, or a state that carries the seed key),
    the plain fold for every other. Those keys are a pure function of the logged events, so a rebuild from the log equals the live table (C5)."""
    if env["event"].get("kind") == "SEEDED_FROM_OLD_LEDGER" or (state and "seed" in state):
        return seed.decide(state, env)
    return dume.fold(state, env)


def _open_ro(path):
    """-> (connection, None) or (None, why not). Opens read-only; makes nothing; a file that is not a ledger is refused."""
    if not os.path.isfile(path):
        return None, f"the ledger file {path} is not there"
    # immutable=1: sqlite makes no -wal/-shm beside the file, so the directory is the same before and after. The price: it does NOT read a live -wal,
    # so frames not yet checkpointed into the main file would be missed. A -wal with content is therefore refused as "not checked", never silently skipped.
    wal = os.path.abspath(path) + "-wal"
    if os.path.exists(wal) and os.path.getsize(wal) > 0:
        return None, f"{path} has a -wal file with content (frames not yet in the main file); immutable read would miss them. Close the writer or checkpoint, then run again (wal)"
    try:
        con = sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro&immutable=1", uri=True, isolation_level=None)
        con.row_factory = sqlite3.Row
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error as e:
        return None, f"{path} cannot be read as a sqlite file: {e}"
    missing = [t for t in ("event_log", "ticket_state") if t not in have]
    if missing:
        con.close()
        return None, f"{path} is a sqlite file but not a ledger (no table {', '.join(missing)})"
    return con, None


def _no(why):
    return {"code": NOT_CHECKED, "lines": [why if why.startswith("the ledger file") else f"not checked: {why}"]}


def _structure(con):
    gaps, dups = [], []
    for t, in con.execute("SELECT DISTINCT ticket FROM event_log ORDER BY ticket").fetchall():
        seqs = [r[0] for r in con.execute("SELECT seq FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]
        missing = sorted(set(range(1, max(seqs) + 1)) - set(seqs))
        if missing:
            gaps.append({"ticket": t, "missing": missing})
        if len(seqs) != len(set(seqs)):
            gaps.append({"ticket": t, "repeated_seq": sorted({s for s in seqs if seqs.count(s) > 1})})
    for eid, n in con.execute("SELECT event_id, count(*) FROM event_log GROUP BY event_id HAVING count(*) > 1 ORDER BY event_id"):
        dups.append({"event_id": eid, "count": n})
    return gaps, dups


def _recomputed(con):
    rows, states = {}, {}
    for r in con.execute("SELECT * FROM event_log ORDER BY id"):
        t = r["ticket"]
        states[t] = replay_decide(states.get(t), dume._envelope(r))
        rows[t] = dume._row(t, r["seq"], states[t])
    return rows


def _live(con):
    return {r["ticket"]: dict(r) for r in con.execute(f"SELECT {', '.join(dume._STATE_COLS)} FROM ticket_state")}


def _differences(live, again):
    out = []
    for t in sorted(set(live) | set(again)):
        if t not in again:
            continue                                                   # an orphan, reported as such
        if t not in live:
            continue
        diff = [f"{c} live {live[t][c]!r} != recomputed {again[t][c]!r}" for c in dume._STATE_COLS if live[t][c] != again[t][c]]
        if diff:
            out.append({"ticket": t, "diff": diff})
    return out


def selfcheck(path):
    con, why = _open_ro(path)
    if con is None:
        return _no(why)
    try:
        con.execute("BEGIN")
        try:
            events = con.execute("SELECT count(*) FROM event_log").fetchone()[0]
            tickets = con.execute("SELECT count(DISTINCT ticket) FROM event_log").fetchone()[0]
            names = [r[0] for r in con.execute("SELECT name FROM schema_migrations ORDER BY name")] if con.execute(
                "SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone() else []
            gaps, dups = _structure(con)
            live, again = _live(con), _recomputed(con)
        finally:
            con.execute("COMMIT")
    except sqlite3.Error as e:
        return _no(f"{path} could not be read to the end: {e}")
    finally:
        con.close()
    orphans = ([{"ticket": t, "kind": "events without a state row"} for t in sorted(set(again) - set(live))]
               + [{"ticket": t, "kind": "state row without events"} for t in sorted(set(live) - set(again))])
    diffs = _differences(live, again)
    lines = [f"gap: ticket {g['ticket']} {'misses seq ' + ', '.join(map(str, g['missing'])) if 'missing' in g else 'repeats seq ' + ', '.join(map(str, g['repeated_seq']))}" for g in gaps]
    lines += [f"duplicate event id {d['event_id']} ({d['count']} rows)" for d in dups]
    lines += [f"orphan: ticket {o['ticket']}: {o['kind']}" for o in orphans]
    lines += [f"ticket {d['ticket']}: " + "; ".join(d["diff"]) for d in diffs]
    version = names[-1] if names else None
    head = f"self-check: {events} event(s), {tickets} ticket(s), {len(live)} state row(s), schema {version or 'unknown'} ({len(names)} migration(s))"
    return {"code": 1 if lines else 0, "events": events, "tickets": tickets, "ticket_rows": len(live), "schema_version": version, "gaps": gaps, "duplicate_event_ids": dups,
            "orphans": orphans, "state_differences": diffs, "lines": lines or [head]}


def verify_backup(path, backup=None):
    backup = backup or str(path) + ".backup.jsonl"
    con, why = _open_ro(path)
    if con is None:
        return _no(why)
    try:
        rows = [dict(r) for r in con.execute("SELECT * FROM event_log ORDER BY id")]
    except sqlite3.Error as e:
        return _no(f"{path} could not be read to the end: {e}")
    finally:
        con.close()
    db_hash = ""
    for r in rows:
        db_hash = dume._chain(db_hash, r)
    try:
        with open(backup, "rb") as f:
            data = f.read()
    except OSError as e:
        return _no(f"the backup {backup} cannot be read: {e}")
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    problems, held, sha = [], 0, ""
    for n, line in enumerate(lines, 1):
        try:
            x = json.loads(line.decode("utf-8"))
            row, said = x["event"], x["sha256"]
        except (ValueError, KeyError, TypeError):
            problems.append(f"line {n} of the backup cannot be read")
            break
        sha = dume._chain(sha, row)
        if sha != said:
            problems.append(f"line {n} of the backup does not chain")
            break
        if n <= len(rows) and row != rows[n - 1]:
            problems.append(f"line {n} of the backup is not event {n} of the ledger")
            break
        held = n
    if data and not data.endswith(b"\n") and not problems:
        problems.append("the last line of the backup has no end: it was cut")
    if held != len(rows):
        problems.append(f"the ledger holds {len(rows)} event(s), the backup {held} whole one(s)")
    elif not problems and sha != db_hash:
        problems.append("the checksum of the backup is not the one of the ledger")
    detail = f"ledger {len(rows)} event(s) hash {db_hash or 'none'}; backup {held} event(s) hash {sha or 'none'}"
    return {"code": 1 if problems else 0, "db_events": len(rows), "backup_events": held, "db_hash": db_hash, "backup_hash": sha,
            "lines": problems + [detail] if problems else [f"backup: {len(rows)} event(s), checksum {db_hash}, the same as the ledger"]}


def rebuild(path, out=None):
    """The state table made again from the event log. With `out`: into that NEW file (kept). Without: into a scratch file that is removed (a dry rebuild).
    -> code 0 the old table equals the new one, 1 it differed (the new file is still right) or the log has a gap or a duplicate (no file is made), 2 not checked."""
    if out is not None and (os.path.lexists(out) or os.path.abspath(out) == os.path.abspath(path)):
        return _no(f"{out} is there already: a rebuild never writes over a file")
    con, why = _open_ro(path)
    if con is None:
        return _no(why)
    try:
        gaps, dups = _structure(con)
        if gaps or dups:
            return {"code": 1, "lines": [f"rebuild refused: the log has {len(gaps)} gap(s) and {len(dups)} duplicate event id(s); run selfcheck"]}
        rows = [dict(r) for r in con.execute("SELECT * FROM event_log ORDER BY id")]
        live = [v for _, v in sorted(_live(con).items())]
    except sqlite3.Error as e:
        return _no(f"{path} could not be read to the end: {e}")
    finally:
        con.close()
    target_dir = os.path.dirname(os.path.abspath(out)) if out else None
    with tempfile.TemporaryDirectory(prefix="rebuild-", dir=target_dir) as scratch:
        tmp = os.path.join(scratch, "ledger.db")
        new = dume._open(tmp)
        try:
            dume.put_events(new, rows)
        finally:
            new.close()
        gw = dume.Gateway(tmp, backup=False, catch_up=False, decide=replay_decide)
        try:
            _, again = gw.rebuild()
            again = gw._live()
            gw.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            gw.close()
        same = live == again
        if out:
            os.rename(tmp, out)                                        # scratch is in the target's own folder: one rename, never over a file (checked above)
    head = f"rebuild: {len(again)} ticket(s) from {len(rows)} event(s), {'the same as the state table' if same else 'the state table differed from the log'}" + (f"; written to {out}" if out else "; dry, nothing kept")
    return {"code": 0 if same else 1, "tickets": len(again), "events": len(rows), "lines": [head]}
