"""Items 7.1 and 7.2: import the old ledger's rows into `events`, one MIGRATED event each (with its source recorded), and check that a replay equals what was imported.
OFFLINE ONLY: it reads a JSON file that is a COPY of the old rows (a list of row objects, or {"<row>": {...}}) and writes its OWN database file. It never opens NATS, the tower
or GitHub. The old row's stage is kept as a recorded FACT about the import (`legacy`), shown as the stage until the first gate evidence arrives; it is never treated as proof.
  python3 -m bifrost.importer ROWS.json --db new.db [--apply]       dry run by default: reads, checks, prints; --apply writes `new.db` (refused when it already holds events unless --append)
The dry run works on a copy of `new.db` in memory and says what --apply would say of the file as it is now. It cannot say it of a file it would have to write to first (a journal that a killed writer left:
--apply takes it back and goes on, the dry run says NOT CHECKED), nor see what comes later (another process that writes, a machine that stops).
Exit: 0 clean, 1 refused, a row rejected or a mismatch, 2 NOT CHECKED: the copy or the database could not be read or written, or the machine stopped (the line says how many events were stored).
Idempotent: the order_ref is IMPORT-<row>-<hash of the row as read>, so importing the same copy twice adds nothing; a row that changed since adds one more MIGRATED event.
7.2 `verify`: rebuild the tickets table from the events, compare it with the live table, and compare every row's imported fields with the source: mismatches are LISTED."""
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from .envelope import digits, unstorable
from . import db, envelope, ledger, readapi
from .common import frozen_at, view
from .xengine import XEngine

COPIED = ("owner", "release", "pr", "size_reason", "disposition", "verdict", "pin", "hold", "src", "title")
# the events of our own that set a field the import also sets: the field (its name in the state) is then ours: a later copy WITHOUT a value takes nothing of it; one that has a value is written, as before (IMP on native rows: ALAN; C2, 25-11)
NATIVE = {"OWNER_SET": "owner", "RELEASE_SET": "release", "PR_SET": "ledger_pr", "SIZE_REASON": "size_reason", "DISPOSED": "disposition", "VERDICT": "verdict", "PIN": "pinned", "UNPIN": "pinned",
          "HOLD": "held", "RESUME": "held", "SET_HOLD": "held", "CLEAR_HOLD": "held"}


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


class Named(dict):
    """An object of the copy, with all its pairs: a key that is there twice is not lost."""

    def __init__(self, pairs):
        super().__init__(pairs)
        self.pairs = pairs


def load_rows(path):
    data = json.load(open(path, encoding="utf-8"), object_pairs_hook=Named)
    if isinstance(data, dict):
        data = [dict(v, row=v.get("row", k)) if isinstance(v, dict) else v for k, v in data.pairs]
    if not isinstance(data, list):
        raise ValueError("the copy must be a list of rows or an object keyed by row")
    return data


def stage_now(row):
    """The stage an imported row shows in the new numbering (24-11 fold: old stages 5 and 6 are ONE stage, id 5, and id 6 is retired). An old 5 or 6 keeps stage 5 only when the
    row records a green read on the exact head (`read_green_head` true); otherwise it shows 4 (In reads). Renumbered 24-11 (Human via Wanda M18014): the old 7 Merged
    shows as 6 and the old 8 Released as 7; stages 0 to 4 are unchanged. The ROW keeps the old ledger's ids (0 to 8): they are kept on the import side."""
    st = row.get("stage")
    if st in (5, 6):
        return 5 if row.get("read_green_head") is True else 4
    return {7: 6, 8: 7}.get(st, st)


def whole(v):
    """The number a field of the copy holds, as one or as plain digits; None for anything else (true is no number)."""
    return digits(str(v).strip())


def named(row):
    """How the lists name a row of the copy: its number as text, else its id as it stands; None when it has none."""
    r = row.get("row") if isinstance(row, dict) else None
    return r if r is None else str(r if whole(r) is None else whole(r))


def check(row):
    """-> (ticket id, problems). A row that cannot be imported is REJECTED with its reasons, never skipped silently."""
    why = []
    if not isinstance(row, dict):
        return None, ["the row is not an object"]
    r = row.get("row")
    if whole(r) is None:
        why.append(f"row id {r!r} is not a number")
    st = row.get("stage")
    if isinstance(st, bool) or not isinstance(st, int) or not 0 <= st <= 8:
        why.append(f"stage {st!r} is not a whole number from 0 to 8")
    if "prs" in row and row["prs"] is not None and not isinstance(row["prs"], list):
        why.append(f"prs {row['prs']!r} is not a list")
    if unstorable(row):
        why.append(f"the row cannot be stored ({unstorable(row)})")
    pin = row.get("pin")
    if isinstance(pin, dict) and not str(pin.get("reason") or "").strip():      # DECISIONS 36 = A (Jarvis 26-11 07:38): a pin object with an empty, missing or blank reason rejects the row
        why.append("the pin has no reason (%s): a pin is imported only with its reason (DECISIONS 36)" % ("missing" if "reason" not in pin else repr(pin["reason"])))
    elif not isinstance(pin, dict) and not (pin is None or pin == "" or (isinstance(pin, (int, float)) and (pin == 0 or pin != pin))):      # DECISIONS 36 (Jarvis 26-11 08:06): a pin the machine takes as a pin (true to JS, core.mjs:1128) that is no object rejects the row
        why.append("the pin is not an object (%r): a pin is imported only as an object with its reason (DECISIONS 36)" % (pin,))
    return (None if whole(r) is None else named(row)), why


EXACT_RELEASE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")      # with fullmatch: as strict as EXACT_TAG of core.mjs (M21052)
REAL_RELEASE = re.compile(r"^\d+(\.\d+)+$")           # 1.3, 1.3.6 ...: a release group the ledger tracks; none, blank or a backlog group is not one (Alan 24-11 via Wanda 13:53)


def real_release(row):
    rel = row.get("release")
    return isinstance(rel, str) and bool(REAL_RELEASE.match(rel.strip()))


def merged_pr(row):
    """The PR GitHub merged for an old row: its own `pr` (a number, or digits as text), else the last of `prs`. None when the row names none."""
    for v in (row.get("pr"), *reversed(row.get("prs") or [])):
        if whole(v):                                              # PR 0 is no PR, as a number and as text
            return whole(v)
    return None


def evidence_for(row):
    """7.1 (Wanda 13:23): the recorded FACTS that let an old row at stage 7 or 8 keep it. -> (events, why_not). Stage 7: the merged PR. Stage 8: the merged PR and the tag release.json shows
    (the row says `tagged` and has an exact release like 1.3.3, so the tag is v1.3.3). A row without a merged PR gets none: it drops, and is listed."""
    st = row.get("stage")
    if st not in (7, 8):
        return [], None
    pr = merged_pr(row)
    rel = row["release"] if isinstance(row.get("release"), str) else ""
    if pr is None and st == 8 and row.get("tagged") is True and EXACT_RELEASE.fullmatch(rel):
        # Wanda 13:51: released by release.json, no merged PR on the old row: kept at 8, the PR recorded as UNKNOWN and flagged in the report
        return [{"kind": "MERGE_FACT_IMPORTED", "pr": None, "unknown_pr": True, "final": False, "source": {"field": "release.json only", "of": row.get("src") or "release.json"}},
                {"kind": "RELEASE_FACT_IMPORTED", "tag": "v" + rel, "source": {"field": "tagged+release", "of": row.get("src") or "release.json"}}], "no merged PR on record (kept at 8 by the release.json fact)"
    if pr is None:
        return [], "no merged PR in the row (pr and prs hold none)"
    src = {"field": "pr" if row.get("pr") == pr or str(row.get("pr")).strip() == str(pr) else "prs", "of": row.get("src") or ""}
    merge = {"kind": "MERGE_FACT_IMPORTED", "pr": pr, "source": src, "final": st == 7}
    if st == 7:
        return [merge], None
    if row.get("tagged") is True and EXACT_RELEASE.fullmatch(rel):
        return [merge, {"kind": "RELEASE_FACT_IMPORTED", "tag": "v" + rel, "source": {"field": "tagged+release", "of": row.get("src") or "release.json"}}], None
    return [dict(merge, final=True)], "stage 8 but not tagged with an exact release: the evidence supports stage 7 only"


class HoldsEvents(RuntimeError):
    pass


def refuse_events(con):
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone() and con.execute("SELECT 1 FROM events").fetchone():
        raise HoldsEvents("the database already holds events: give append=True (--append) to add to it")


def can_be_written(dbfile):
    """OSError when the file system already says that a write would fail: the dry run and --apply then say the same."""
    try:
        p = Path(dbfile).resolve()
    except RuntimeError as e:                                             # (a loop of links, Python before 3.13)
        raise OSError(str(e)) from e
    try:
        os.stat(dbfile)                                                   # Python 3.13+ no longer raises in resolve() for a loop of links or a name that is too long
    except FileNotFoundError:
        pass
    except NotADirectoryError:
        pass
    # the journal is made beside the file itself, not beside a link to it
    if not p.parent.is_dir() or not os.access(p.parent, os.W_OK | os.X_OK):
        raise OSError("%s is no folder that can be written" % p.parent)
    if p.exists() and not os.access(p, os.W_OK):
        raise OSError("%s cannot be written" % p)


class _RowUnit:
    """The connection as ledger.submit sees it while one row of the copy is imported: its own BEGIN, COMMIT and ROLLBACK become a savepoint inside the row's one transaction, so a row is one unit
    (DECISIONS 36, Jarvis 26-11 08:13 (3): "Nested-99 partial import: reject the whole row, no partial import.")."""

    def __init__(self, con):
        self._con = con

    def execute(self, sql, *args):
        word = sql.strip().upper()
        if word.startswith("BEGIN"):
            return self._con.execute("SAVEPOINT import_event")
        if word == "COMMIT":
            return self._con.execute("RELEASE import_event")
        if word == "ROLLBACK":
            try:
                self._con.execute("ROLLBACK TO import_event")
                return self._con.execute("RELEASE import_event")
            except sqlite3.OperationalError:                              # (released already: what the event wrote is the row's, the error is what is said)
                return None
        return self._con.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._con, name)


def import_rows(con, rows, source, ts, engine=None, append=False, stored=None):
    """-> {"imported": n, "duplicate": n, "rejected": [(row, reasons)]}. One CREATED and one MIGRATED event for a new row. `stored`: a list that gets the seq of every event written, also when this ends with an error.
    One row is one unit (DECISIONS 36, Jarvis 26-11 08:13 (3)): when the machine refuses an event of a row after another event of it was stored in this import, none of the row's events of this
    import is kept; the row is listed in `rejected` with the machine's reason, and the machine's refusal record (table `rejected`) is kept. A stop (an error, not a refusal) keeps what was stored, as before."""
    if not append:
        refuse_events(con)
    engine, stored = engine or XEngine(), [] if stored is None else stored
    unit = _RowUnit(con)
    refused = []

    def send(ticket, ev, ref):
        env = {"ticket": ticket, "event": _as_recorded(con, ticket, ev, ref), "signed_by": "Head", "ts": ts, "order_ref": ref}
        res = ledger.submit(unit, env, engine, ts)
        stored.extend([res["seq"]] if res["status"] == "accepted" else [])
        refused.extend([(env, res.get("reason", res["status"]))] if res["status"] not in ("accepted", "duplicate") else [])
        return res
    out = {"imported": 0, "duplicate": 0, "rejected": [], "evidence": {}, "no_full_evidence": [], "skipped": []}
    seen = {}
    for row in rows:
        ticket, why = check(row)
        if why:
            out["rejected"].append((named(row), why))
            continue
        if ticket in seen and seen[ticket] != canon(row):
            out["rejected"].append((ticket, ["the same row number appears twice with different contents"]))
            continue
        seen[ticket] = canon(row)
        if not real_release(row):
            out["skipped"].append((ticket, "release %r is not a real release: the ledger does not track backlog rows" % (row.get("release"),)))
            continue
        first, mine = len(stored), {"imported": 0, "duplicate": 0, "rejected": [], "evidence": {}, "no_full_evidence": []}
        del refused[:]
        con.execute("BEGIN IMMEDIATE")
        try:
            _one_row(con, row, ticket, source, send, mine)
        except BaseException:
            if con.in_transaction:                                         # a stop, not a refusal: what was stored stays (D6: the next import sends what is missing)
                try:
                    con.execute("COMMIT")
                except BaseException:
                    con.execute("ROLLBACK")
                    del stored[first:]
                    raise
            raise
        if refused and len(stored) > first:                                # DECISIONS 36 (08:13 (3)): no partial import of the row
            con.execute("ROLLBACK")
            del stored[first:]
            env, reason = refused[-1]
            envelope._reject(con, env, [reason], ts)                        # the machine's refusal is on record, as it was
            out["rejected"].extend(mine["rejected"])
            continue
        con.execute("COMMIT")
        for k in ("imported", "duplicate"):
            out[k] += mine[k]
        for k, n in mine["evidence"].items():
            out["evidence"][k] = out["evidence"].get(k, 0) + n
        out["rejected"].extend(mine["rejected"])
        out["no_full_evidence"].extend(mine["no_full_evidence"])
    return out


def _as_recorded(con, ticket, ev, ref):
    """Box 4.3 (the Human 26-11 Q61, Q62; PROVISIONAL here, a question to the Head): the ledger says 'duplicate' only for the same op with the same content. An import order names the row
    and the hash of the row as read (the head of this file): the same kind under it, of the same row hash, is the same import, wherever the copy lay then (source.file) and whatever
    fields were our own then (native). -> the event as it is on record under this order when it is that import, else `ev` as it is (the ledger then refuses another one aloud)."""
    r = con.execute("SELECT event FROM events WHERE ticket = ? AND order_ref = ?", (ticket, ref)).fetchone()
    try:
        old = json.loads(r[0]) if r else None
    except ValueError:
        old = None
    sha = lambda e: e["source"].get("row_sha") if isinstance(e.get("source"), dict) else None
    return ledger._bare(old) if isinstance(old, dict) and old.get("kind") == ev["kind"] and sha(old) == sha(ev) else ev


def _one_row(con, row, ticket, source, send, out):
    """The events of one row of the copy (import_rows holds its transaction); `out` gets what came of it."""
    digest = hashlib.sha256(canon(row).encode()).hexdigest()[:12]
    if ledger.load_state(con, ticket) is None:
        res = send(ticket, {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None}, f"IMPORT-{ticket}-created")
        if res["status"] not in ("accepted", "duplicate"):
            out["rejected"].append((ticket, [res.get("reason", res["status"])]))
            return
    legacy = {k: row[k] for k in ("stage", *COPIED, "read_green_head") if k in row}      # read_green_head: a recorded green read on the exact head (none in the 1.3 copy: old 5 and 6 then import at 4)
    ev = {"kind": "MIGRATED", "row": int(ticket), "legacy": legacy, "source": {"file": source, "row_sha": digest}}
    log = [(r[0], json.loads(r[1])) for r in con.execute("SELECT order_ref, event FROM events WHERE ticket=? ORDER BY seq", (ticket,))]
    native = sorted({NATIVE[e["kind"]] for _, e in log if e["kind"] in NATIVE})
    if native:
        ev["native"] = native
    ref = f"IMPORT-{ticket}-{digest}"
    st = view(ledger.load_state(con, ticket))
    now_is = ((st.get("imported") or {}).get("source") or {}).get("row_sha")
    if now_is == digest:
        ref = [r for r, e in log if e["kind"] == "MIGRATED"][-1]                          # C3: the import the row is in, which may be one of words seen before: its own facts are the ones to look for
    elif now_is is not None and any(r == ref for r, _ in log):
        ref += "-@%d" % con.execute("SELECT MAX(seq) FROM events WHERE ticket=?", (ticket,)).fetchone()[0]      # D7: the row changed and changed back: a new import of words seen before
    res = send(ticket, ev, ref)
    again = res["status"] == "duplicate" and view(ledger.load_state(con, ticket)).get("legacy") is not None      # D6: the last import stopped between the row and its facts: send what is missing
    if res["status"] == "accepted" or again:
        out["duplicate" if again else "imported"] += 1
        facts, why = evidence_for(row)
        for i, f in enumerate(facts):
            r2 = send(ticket, f, f"{ref}-{f['kind']}")
            if r2["status"] not in ("accepted", "duplicate"):
                out["rejected"].append((ticket, [f"evidence {f['kind']}: {r2.get('reason', r2['status'])}"]))
                break
            if r2["status"] == "accepted":                                                # a duplicate is on record already: it is not recorded again
                out["evidence"][f["kind"]] = out["evidence"].get(f["kind"], 0) + 1
        if why:
            out["no_full_evidence"].append((ticket, why))
    elif res["status"] == "duplicate":
        out["duplicate"] += 1
    else:
        out["rejected"].append((ticket, [res.get("reason", res["status"])]))


def pin_diffs(row, mine):
    """The old row's pin against the stored one, part by part: a list of (field, old, mine). The old row's stage id is compared as it is shown now."""
    old = row.get("pin")
    if bool(old) != bool(mine) or (old and not isinstance(old, dict)):
        return [("pin", old, mine)]
    if not old:
        return []
    st = row["stage"] if old.get("stage") is None else old["stage"]
    want = {"owner": None, "expires": None, "by": None, "reason": "", **old, "stage": stage_now(row) if st == row["stage"] else {6: 5, 7: 6, 8: 7}.get(st, st) if isinstance(st, (int, float)) else st}
    out = [("pin." + k, v, mine.get(k)) for k, v in want.items() if v != mine.get(k)]
    if isinstance(mine, dict) and not str(mine.get("reason") or "").strip() and not any(d[0] == "pin.reason" for d in out):
        out.append(("pin.reason", old.get("reason"), mine.get("reason")))      # 7.2 (26-11): a pin imported with an empty reason is listed, not hidden (keep or reject: DECISIONS item 36)
    return out


def imported_title(con, ticket, s):
    """The title the import the replayed state is in recorded (the state holds no title): of the last MIGRATED event of the ticket with the row_sha the state names."""
    sha = ((s.get("imported") or {}).get("source") or {}).get("row_sha")
    for (e,) in con.execute("SELECT event FROM events WHERE ticket=? ORDER BY seq DESC", (ticket,)):
        e = json.loads(e)
        if e.get("kind") == "MIGRATED" and (e.get("source") or {}).get("row_sha") == sha:
            return (e.get("legacy") or {}).get("title")
    return None


def verify(con, rows, engine=None):
    """7.2 -> {"rebuilt_equal": bool, "mismatches": [(row, field, old, new)]}: the replay must equal the live table, and every imported row must read back as it was. A row of the copy that was never
    imported is listed as the field "row" (a row with no real release is SKIPPED by the ruling of 24-11, and is not one)."""
    engine = engine or XEngine()
    live, again = ledger.rebuild(con, engine)                    # both read inside its one transaction: what another process writes meanwhile is no difference (D8, 25-11)
    mism = []
    byrow = {}
    for row in rows:
        t, why = check(row)
        if why:
            mism.append((row.get("row") if isinstance(row, dict) else None, "row", "; ".join(why), "never imported"))
        else:
            byrow[t] = row
    there = {r["ticket"] for r in again}
    mism += [(t, "row", "in the copy", "never imported") for t, row in byrow.items() if t not in there and real_release(row)]
    stopped = [(r["ticket"], frozen_at(view(json.loads(r["snapshot"])))) for r in again]
    mism += [(t, "log", "every event folds", place) for t, place in stopped if place]      # R2: the row is the stored one, not a replay
    for r in again:
        row = byrow.get(r["ticket"])
        if row is None:
            continue
        s = json.loads(r["snapshot"])["context"]
        if s["stage"] != stage_now(row):
            mism.append((r["ticket"], "stage", stage_now(row), s["stage"]))
        elif row["stage"] != (s.get("imported") or {}).get("old_stage", row["stage"]):      # 7.2 (26-11): the old ledger's own id (5 and 6 apart, drops() reads it) when the stage shown does not tell them apart
            mism.append((r["ticket"], "old_stage", row["stage"], s["imported"]["old_stage"]))
        for field, mine in (("owner", s["owner"]), ("release", s["release"]), ("pr", s["ledger_pr"]), ("size_reason", s["size_reason"])):
            old = row.get(field)
            old = (str(old).lower() if field == "owner" and old else old) or None
            if old != (mine or None):
                mism.append((r["ticket"], field, row.get(field), mine))
        mism += [(r["ticket"], *d) for d in pin_diffs(row, s["pinned"])]
        for field, mine in (("title", imported_title(con, r["ticket"], s)), ("src", (s.get("imported") or {}).get("src"))):      # 7.2 (26-11, W1): title and src are compared too
            if row.get(field) != mine:
                mism.append((r["ticket"], field, row.get(field), mine))
        hold = row.get("hold") or None
        for field, old, mine in (("hold", hold if hold is None or isinstance(hold, str) else canon(hold), s["held"] and s["held"]["reason"]), ("disposition", row.get("disposition") or None, s["disposition"]),
                                 ("verdict", row.get("verdict") or None, s["verdict"])):
            if old != mine:
                mism.append((r["ticket"], field, old, mine))
        merged = s.get("merged") or {}
        for f in evidence_for(row)[0]:                                    # 7.2 (26-11): the PR the merge fact recorded (pr, else the last of prs), when both the copy and the state have an imported merge
            if f["kind"] == "MERGE_FACT_IMPORTED" and merged.get("imported") and f["pr"] != merged.get("pr"):
                mism.append((r["ticket"], "merged.pr", f["pr"], merged.get("pr")))
        for tag in (f["tag"] for f in evidence_for(row)[0] if f["kind"] == "RELEASE_FACT_IMPORTED"):
            if tag != (s["tag"] or {}).get("name"):
                mism.append((r["ticket"], "tag", tag, (s["tag"] or {}).get("name")))
    return {"rebuilt_equal": live == again and not any(place for _, place in stopped), "mismatches": mism, "rows": len(again), "drops": drops(con, engine)}


def drops(con, engine=None):
    """The effect of the hand-over, BEFORE cutover: for every imported row, the old stage against the stage the machine gives now. A row still carrying only the old stage (no
    evidence) is shown at its old stage until the first gate evidence arrives, and the gates then give the stage with the old one taken away: that is the stage it DROPS to.
    -> {"rows", "dropping", "staying", "from_to": {"5->0": n}, "kept_by_evidence": {"7": n, "8": n}, "dropped_rows": [(ticket, old, new)]}."""
    engine = engine or XEngine()
    from_to, total, kept, rows = {}, 0, {}, []
    for r in con.execute("SELECT ticket, snapshot FROM tickets ORDER BY CAST(ticket AS INTEGER)"):
        s = view(json.loads(r["snapshot"]))
        if not s.get("imported"):
            continue
        total += 1
        old = s["imported"]["stage"]
        new = engine.derive(dict(s, legacy=None))[0]
        if new == old:
            if old >= 6:                                             # NEW ids 6 Merged and 7 Released; the report names the OLD ledger's 7 and 8
                kept[str(old + 1)] = kept.get(str(old + 1), 0) + 1
            continue
        was = s["imported"].get("old_stage", old)                   # the old ledger's own number, so the report reads as the old ledger reads (5 and 6 stay apart here)
        shown = {6: 7, 7: 8}.get(new, new)                             # the report is of a hand-over FROM the old ledger: both ends in the old ledger's ids (the new 6 and 7 are its 7 and 8)
        from_to["%d->%d" % (was, shown)] = from_to.get("%d->%d" % (was, shown), 0) + 1
        rows.append((r["ticket"], was, shown))
    dropping = sum(from_to.values())
    return {"rows": total, "dropping": dropping, "staying": total - dropping, "from_to": dict(sorted(from_to.items())), "kept_by_evidence": dict(sorted(kept.items())), "dropped_rows": rows}


def main(argv=None, out=print):
    import time
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("--"):
        out("usage: python3 -m bifrost.importer ROWS.json --db new.db [--apply] [--append]")
        return 1
    path, dbfile, apply, append, rest = argv[0], "bifrost-import.db", "--apply" in argv, "--append" in argv, argv[1:]
    while rest:
        x = rest.pop(0)
        if x == "--db":
            if not rest or not rest[0] or rest[0].startswith("--"):
                out("REFUSED: --db needs a value")
                return 1
            dbfile = rest.pop(0)
        elif x not in ("--apply", "--append"):
            out("REFUSED: unknown argument %s" % x)
            return 1
    try:
        rows = load_rows(path)
    except Exception as e:  # noqa: BLE001
        out("REFUSED: the copy could not be read (%s)" % str(e)[:120])
        return 2
    try:
        can_be_written(dbfile)
        if apply:
            con = db.connect(dbfile)
        else:
            con = readapi.in_memory(dbfile) if Path(dbfile).exists() else db.connect()      # the dry run is on a copy of the file: the file is only read
        if not append:
            refuse_events(con)                                          # before the migrations: a refused file stays as it is
        db.migrate(con)                                                # an existing file gets what it lacks (a migrate may have been killed between two files)
    except (sqlite3.Error, OSError) as e:
        out("REFUSED: the database could not be opened, NOT CHECKED (%s)" % str(e)[:120])
        return 2
    except HoldsEvents as e:
        out("REFUSED: %s" % e)
        return 1
    stored = []
    try:
        res = import_rows(con, rows, path, int(time.time()), append=append, stored=stored)
        ver = verify(con, rows)
    except HoldsEvents as e:
        out("REFUSED: %s" % e)
        return 1
    except (RuntimeError, OSError, sqlite3.Error) as e:
        out("REFUSED: the import stopped, NOT CHECKED: %d events were stored (%s)" % (len(stored) if apply else 0, str(e)[:120]))
        return 2
    more = lambda items, top, what: len(items) > top and out("  ... and %d more %s, not shown" % (len(items) - top, what))      # nothing is cut in silence
    out("%s %d rows read: %d imported, %d duplicate, %d rejected, %d skipped (no real release)" % ("IMPORTED" if apply else "DRY RUN", len(rows), res["imported"], res["duplicate"], len(res["rejected"]), len(res["skipped"])))
    for t, why in res["skipped"][:40]:
        out("  SKIPPED row %s: %s" % (t, why))
    more(res["skipped"], 40, "SKIPPED")
    for r, why in res["rejected"]:
        out("  REJECTED row %s: %s" % (r, "; ".join(why)))
    out("replay equals the table: %s; mismatches against the source: %d" % (ver["rebuilt_equal"], len(ver["mismatches"])))
    for m in ver["mismatches"][:50]:
        out("  MISMATCH row %s %s: old %r, new %r" % m)
    more(ver["mismatches"], 50, "MISMATCH")
    d = ver["drops"]
    out("EVIDENCE RECORDED: %s" % (", ".join("%s: %d" % kv for kv in sorted(res["evidence"].items())) or "none"))
    for t, why in res["no_full_evidence"][:40]:
        out("  row %s: %s" % (t, why))
    more(res["no_full_evidence"], 40, "without full evidence")
    out("HAND-OVER EFFECT: %d imported rows; %d keep their stage (%s by recorded evidence), %d DROP when the gates take over: %s" % (d["rows"], d["staying"], ", ".join("stage %s: %d" % kv for kv in d["kept_by_evidence"].items()) or "none", d["dropping"], ", ".join("%s: %d" % kv for kv in d["from_to"].items()) or "none"))
    if not apply:
        out("Nothing written; add --apply to write %s." % dbfile)
    return 0 if ver["rebuilt_equal"] and not ver["mismatches"] and not res["rejected"] else 1


if __name__ == "__main__":
    sys.exit(main())
