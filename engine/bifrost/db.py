"""Open a database, apply the migrations in name order, append events. Standard library only."""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "migrations"


def connect(path=":memory:"):
    con = sqlite3.connect(path, isolation_level=None)      # explicit transactions below
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def migrate(con, folder=None):
    """Apply, in name order, every *.sql of the folder that this file does not have yet; the names applied are kept in schema_migrations, so a saved file opens again unchanged.
    Each file and its name are ONE transaction that holds the write lock: a process that is killed, and a second process that migrates at the same time, leave no half (D4, 25-11). A migration that fails raises,
    leaves nothing and is not recorded. A file the code before this left half way (a kill in the middle) is reported, never repaired."""
    if not _applied(con):
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
            con.execute("COMMIT")
        except BaseException:      # an interrupt too: never a transaction left open
            con.execute("ROLLBACK")
            raise
    for f in sorted(Path(folder or MIGRATIONS).glob("*.sql")):
        if f.name not in _applied(con):
            _apply(con, f)
    return con


def _applied(con):
    listed = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
    return {r[0] for r in con.execute("SELECT name FROM schema_migrations")} if listed else set()


def _apply(con, f):
    name = f.name.replace("'", "''")
    try:
        con.executescript(f"BEGIN IMMEDIATE;\nINSERT INTO schema_migrations (name) VALUES ('{name}');\n{f.read_text(encoding='utf-8')}")      # the name first: two processes cannot both apply it
        con.execute("COMMIT")
    except BaseException as e:
        if con.in_transaction:
            con.execute("ROLLBACK")
        if isinstance(e, sqlite3.IntegrityError) and f.name in _applied(con):
            return                                                 # another process applied it between our look and our lock
        if isinstance(e, sqlite3.Error):
            raise type(e)(f"{f.name}: {e} (nothing of it was kept{'; the file holds half of it, from a migrate that was killed, and is not repaired' if 'already exists' in str(e) or 'duplicate column' in str(e) else ''})") from e
        raise


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def append_event(con, ticket, event, signed_by, order_ref, ts, from_state=None, to_state=None, rulesets=None):
    """One event and the ticket row it changes, in ONE transaction (the design: the log and the derived row never disagree)."""
    from .replay import apply_to_row
    con.execute("BEGIN IMMEDIATE")
    try:
        cur = con.execute(
            "INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state) VALUES (?,?,?,?,?,?,?,?)",
            (ticket, canon(event), signed_by, order_ref, int(ts), canon(rulesets or {}), from_state, to_state))
        seq = cur.lastrowid
        row = con.execute("SELECT * FROM tickets WHERE ticket = ?", (ticket,)).fetchone()
        new = apply_to_row(dict(row) if row else None, ticket, json.loads(canon(event)), int(ts), to_state)
        con.execute(
            "INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, blocked_by) VALUES (:ticket,:snapshot,:stage,:flags,:state_since,:version,:blocked_by) "
            "ON CONFLICT(ticket) DO UPDATE SET snapshot=:snapshot, stage=:stage, flags=:flags, state_since=:state_since, version=:version, blocked_by=:blocked_by", new)
        con.execute("COMMIT")
        return seq
    except BaseException:      # an interrupt too: never a transaction left open
        con.execute("ROLLBACK")
        raise
