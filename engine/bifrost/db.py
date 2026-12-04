"""Open a database, apply the migrations in name order, append events. Standard library only."""
import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "migrations"


def connect(path=":memory:"):
    if isinstance(path, (str, os.PathLike)) and str(path) != ":memory:":      # row 2041 (BIF-02): a ledger file is private to its owner (0600); the -wal and -shm files sqlite makes take the mode of the db file
        path = os.path.realpath(path)      # a symlink: the TARGET is made or tightened, not the link
        if not os.path.lexists(path):
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        elif os.path.isfile(path) and os.stat(path).st_mode & 0o077:
            try:
                os.chmod(path, 0o600)      # a file made before this fix is tightened; one that is not ours cannot be, and stays as it is
            except OSError:
                pass
    con = sqlite3.connect(path, isolation_level=None, uri=False)      # explicit transactions below
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def migrate(con, folder=None):
    """Apply, in name order, every *.sql of the folder that this file does not have yet; the names applied are kept in schema_migrations, so a saved file opens again unchanged.
    Each file and its name are ONE transaction that holds the write lock: a process that is killed, and a second process that migrates at the same time, leave no half (D4, 25-11). A migration that fails raises,
    leaves nothing and is not recorded. A file the code before this left half way (a kill in the middle) is reported, never repaired."""
    if _is_notifier_file(con):
        raise sqlite3.DatabaseError("this file holds a notifier outbox and no ledger tables: nothing was written")
    if not _applied(con):
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
            if not _applied(con):
                con.executemany("INSERT INTO schema_migrations (name) VALUES (?)", [(n,) for n in sorted(_already_there(con))])
            con.execute("COMMIT")
        except BaseException:      # an interrupt too: never a transaction left open
            con.execute("ROLLBACK")
            raise
    for f in sorted(Path(folder or MIGRATIONS).glob("*.sql")):
        if f.name not in _applied(con):
            _apply(con, f)
    return con


def _is_notifier_file(con):
    """A file with the table outbox, no table events and no name in schema_migrations (table absent or empty) is a notifier file (row 1900). Reads only."""
    has = lambda name: con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
    return has("outbox") and not has("events") and not _applied(con)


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


def _already_there(con):
    """The names of the first five migrations a file saved before schema_migrations existed already has, by what each one leaves in it. Raises for a file in which one of them is half there."""
    has = lambda kind, name: con.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?", (kind, name)).fetchone() is not None
    trig = con.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='events_signer_is_a_role'").fetchone()
    sql = trig[0] if trig else ""
    cols = {r[1] for r in con.execute("PRAGMA table_info(tickets)")}
    half = None
    if has("table", "events") and not has("table", "tickets"):              # the first and the last thing of 0001
        half = "0001"
    elif "partial" in cols and not (has("table", "gh_facts") and sql):      # of 0002; without the trigger: 0003 or 0005, which drop it and make it again
        half = "0003 or 0005" if has("table", "gh_facts") else "0002"
    elif "work_state" in cols and "waiting_on_set_by" not in cols:
        half = "0004"
    if half:
        raise sqlite3.DatabaseError(f"migration {half}: the file holds half of it, from a migrate that was killed; it is not repaired")
    found = {"0001": has("table", "events"), "0002": bool(sql), "0003": "'Scheduler'" in sql, "0004": "work_state" in cols, "0005": "'wanda'" in sql}
    return {f.name for f in MIGRATIONS.glob("*.sql") if found.get(f.name[:4])}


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
