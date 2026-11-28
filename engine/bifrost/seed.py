"""P9b seed step: put the old live ledger's rows into the SHADOW ledger (the Dum-E gateway file the hourly drift job reads), so every board card has a ledger row (an empty shadow ledger makes
every card "no-ledger-row"). OFFLINE: reads one file, writes only the shadow ledger file. No token, no network, no board, no old-ledger write.
  python3 ~/wo/ledger.py list --json > ~/bifrost-shadow/ledger-rows.json          (read only, on the box that holds the old ledger)
  cd ~/bifrost-2.0/engine && python3 -m bifrost.seed ~/bifrost-shadow/ledger-rows.json --ledger ~/bifrost-shadow/ledger.db [--apply]
Input: that `list --json` output ({"rows": [...]}) or a plain list of rows ({"row", "stage", "release", ...}). Each row becomes ONE event through Gateway.append (source `oldledger`, role Dum-E,
the stage in the NEW numbering, the release kept in the ticket's state). Dry run by default (--apply writes). Run it again when the old ledger moved on: a row whose stage and release are
already in the shadow ledger adds nothing; a changed row adds one event. Exit: 0 clean, 1 an event was refused, 2 NOT CHECKED (input unreadable or the ledger file could not be opened).
Stage numbers (fixed 27-11, order M25208: the first version copied importer.stage_now, whose 24-11 numbering is NOT the ledger's): the ledger's stages are 3 QA, 4 Ready to Merge, 5 Merged, 6 Released
(rules/transitions.json). Old 5 and 6 -> 4 (green read or not), old 7 Merged -> 5, old 8 Released -> 6; 0 to 4 stay as they are (no row has an old 4 now; whether it should be 3 is NOT decided). Each seeded
state carries the state engine's own state ({"state", "work", "done_check_failed"}), so the engine gate takes the sweep's and the collector's events on it; the old row's title and owner are in the event
body (the views read them there), a non-empty old `hold` is one HOLD_SET event (a hold that is gone on a later run is a HOLD_RELEASED).
LIMITS: a row with no real release (1.3, 1.3.6 ...) is not seeded, as the importer does (Alan 24-11), and is listed here as SKIPPED; the drift check ignores such cards (Wanda 27-11 09:46). The old stage is a
recorded fact, not proof.
Change of 27-11-2026 ~14:40, for the shadow ledger only ("seed change yes"): a row IN WORK (old stage 2 to 6) whose release is the old ledger's word "none" IS seeded, with no release
in its state; and each seeded event is dated by the old row's own time (`ts`: a whole number of seconds, above 0 and not ahead of now), so a ticket's clock starts where the row's
did. A row whose time is not such a number is dated now and counted in the "dated now" line. A row outside work with release "none", and any other release that is not a real one
("", null, a word), is skipped as before. A row already in the shadow ledger with the same stage and release adds nothing: its date is not corrected by a later run. Only an accepted event counts as written.
The row's time is taken as it is: no lower bound (a row dated 1970 gives a ticket that old), and a moved row's time may be older than the ticket's last event (since goes back).
The sweep reads these dates: the first sweep after a seed flags every seeded ticket that is overdue by its old time, all at once. Own file, not importer.py, so D4 (delete the importer at cutover) does not touch it; this step ends with the shadow run."""
import hashlib
import json
import re
import sqlite3
import sys
import time

from . import dume

REAL_RELEASE = re.compile(r"^\d+(\.\d+)+$")
IN_WORK = (2, 3, 4, 5, 6)          # old stage numbers
SOURCE, ACTOR = "oldledger", "old-ledger-seed"


STAGE_MAP = {5: 4, 6: 4, 7: 5, 8: 6}      # old -> the LEDGER's stages (rules/transitions.json: 3 QA, 4 Ready to Merge, 5 Merged, 6 Released); 0 to 4 stay as they are (an old 4, In reads, is kept as 4: no row has it now)
MAX_TEXT = 300


def new_stage(row):
    st = row.get("stage")
    return STAGE_MAP.get(st, st) if type(st) is int else st


def _text(v):
    """the old row's title, owner or hold as one line of text the ledger can keep: any control or other non-printable character (tab, newline, NUL, a lone surrogate) becomes a space, runs of spaces
    are one, the first MAX_TEXT characters are kept; "" for a value that is not text or has no text in it."""
    return " ".join("".join(c if c.isprintable() else " " for c in v).split())[:MAX_TEXT] if isinstance(v, str) else ""


def old_pr(r):
    """the PR of an old row: its own `pr` (a whole number above 0, or digits as text), else the last such of `prs`; None when it names none (as importer.merged_pr, not imported: the importer goes at cutover)."""
    for v in (r.get("pr"), *reversed(r["prs"] if isinstance(r.get("prs"), list) else [])):
        if type(v) is int and v > 0:
            return v
        if isinstance(v, str) and v.strip().isascii() and v.strip().isdigit() and int(v) > 0:
            return int(v)
    return None


def decide(state, env):
    """The gateway's fold: the release, seed and engine keys are in `dume.fold` itself, so the live write and the replay are one reducer."""
    return dume.fold(state, env)


def read_rows(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("rows")
    if not isinstance(data, list):
        raise ValueError('the file holds no list of rows (expected `ledger.py list --json` output with "rows", or a list)')
    return data


def usable_row(r):
    """-> (row, ticket, stage, usable): the row's number as the ledger's ticket text, its new stage, and whether both are usable. The one check plan() and the P8 epic feed share."""
    row = r.get("row") if isinstance(r, dict) else None
    ticket = str(row).strip() if isinstance(row, (int, str)) and not isinstance(row, bool) and str(row).strip().isdigit() else None
    stage = new_stage(r) if ticket else None
    return row, ticket, stage, not (ticket is None or isinstance(stage, bool) or stage not in dume.STAGES)


def release_ok(r):
    """True when the row's release is a real release, or "none" on a row in work (the ledger does not track backlog rows)."""
    return isinstance(r.get("release"), str) and bool(REAL_RELEASE.match(r["release"].strip()) or (r["release"].strip().lower() == "none" and r.get("stage") in IN_WORK))


def takeable(r):
    """True when plan() would take this row (its first time in a file): usable number and stage, and a release the ledger tracks."""
    return usable_row(r)[3] and release_ok(r)


def plan(rows, have):
    """-> (to_write [(ticket, stage, release, the row's time or None)], already_there [ticket], skipped [(row, why)]). have: {ticket: (stage, release)} already in the shadow ledger.
    release is None for a row in work whose release is "none"."""
    todo, same, skipped, seen = [], [], [], set()
    for r in rows:
        row, ticket, stage, usable = usable_row(r)
        if not usable:
            skipped.append((row, "no usable row number or stage"))
        elif ticket in seen:
            skipped.append((ticket, "the row number is in the file a second time: only the first is taken"))
        elif not release_ok(r):
            skipped.append((ticket, "release %r is not a real release: the ledger does not track backlog rows (a row in work with release none is taken)" % (r.get("release"),)))
        else:
            seen.add(ticket)
            release = r["release"].strip() if REAL_RELEASE.match(r["release"].strip()) else None
            if have.get(ticket) == (stage, release, _text(r.get("title")), _text(r.get("owner")), _text(r.get("hold")), old_pr(r)):
                same.append(ticket)
            else:
                todo.append((ticket, stage, release, r["ts"] if type(r.get("ts")) is int and r["ts"] > 0 else None, _text(r.get("title")), _text(r.get("owner")), _text(r.get("hold")), old_pr(r)))
    return todo, same, skipped


def held(path):
    """{ticket: (stage, release, title, owner, hold reason)} of a shadow ledger that exists, read only; {} when there is no file."""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    except sqlite3.Error:
        return {}
    try:
        out = {}
        for t, s, st in con.execute("SELECT ticket, stage, state FROM ticket_state"):
            st = json.loads(st) or {}
            out[t] = (s, st.get("release"), (st.get("seed") or {}).get("title", ""), (st.get("seed") or {}).get("owner", ""), (st.get("hold") or {}).get("reason") or "", (st.get("seed") or {}).get("pr"))
        return out
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def main(argv=None, out=print, now=time.time):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("--"):
        out("usage: python3 -m bifrost.seed ROWS.json --ledger SHADOW_LEDGER.db [--apply]")
        return 2
    path, rest, ledger, apply = argv[0], argv[1:], None, False
    while rest:
        x = rest.pop(0)
        if x == "--ledger" and rest and not rest[0].startswith("--"):
            ledger = rest.pop(0)
        elif x == "--apply":
            apply = True
        else:
            out("REFUSED: unknown or incomplete argument %s" % x)
            return 2
    if not ledger:
        out("REFUSED: --ledger is required")
        return 2
    try:
        rows = read_rows(path)
    except (OSError, ValueError) as e:
        out("NOT CHECKED: the rows could not be read (%s): nothing written" % str(e)[:140])
        return 2
    have = held(ledger)
    todo, same, skipped = plan(rows, have)
    refused = []
    undated = [t[0] for t in todo if t[3] is None or t[3] > int(now())]
    if apply and todo:
        try:
            gw = dume.Gateway(ledger, now=lambda: int(now()), decide=decide)
        except (sqlite3.Error, OSError) as e:
            out("NOT CHECKED: the ledger file could not be opened (%s): nothing written" % str(e)[:140])
            return 2
        try:
            for ticket, stage, release, at, title, owner, hold, pr in todo:
                ts = int(now()) if ticket in undated else at
                events = [({"kind": "SEEDED_FROM_OLD_LEDGER", "release": release, "title": title, "owner": owner, "pr": pr}, stage)]
                if hold and hold != have.get(ticket, (0, 0, 0, 0, ""))[4]:          # a hold that is already set is not set again (its time would move)
                    events.append(({"kind": "HOLD_SET", "actor": ACTOR, "reason": hold}, None))
                elif not hold and have.get(ticket, (0, 0, 0, 0, ""))[4]:
                    events.append(({"kind": "HOLD_RELEASED", "actor": ACTOR}, None))        # the old row's hold is gone: the ticket is active again
                for event, st in events:
                    seq = gw.last_seq(ticket) + 1
                    body = json.dumps([ticket, stage, release, title, owner, hold, pr, event["kind"], seq])          # the seq too: a row that goes back to a stage it had is a new event, not the old one again
                    env = {"ticket": ticket, "seq": seq, "source": SOURCE, "source_id": "%s-%s" % (ticket, hashlib.sha1(body.encode()).hexdigest()[:12]),
                           "event": event, "actor": ACTOR, "role": "Dum-E", "ts": ts}
                    if st is not None:
                        env["stage"] = st
                    res = gw.append(env)
                    if res["status"] != "accepted":
                        refused.append((ticket, res.get("reason") or res["status"]))
                        break
        finally:
            gw.close()
    undated = [t for t in undated if t not in {r for r, _ in refused}]
    out("%s %d rows read: %d %s, %d already there, %d skipped" % ("SEEDED" if apply else "DRY RUN", len(rows), len(todo) - len(refused), "written" if apply else "would be written", len(same), len(skipped)))
    if undated:
        out("  %d dated now (the row's time is no usable time): %s" % (len(undated), ", ".join(undated[:40]) + (" ..." if len(undated) > 40 else "")))
    for t, why in skipped[:40]:
        out("  SKIPPED row %s: %s" % (t, why))
    if len(skipped) > 40:
        out("  ... and %d more SKIPPED, not shown" % (len(skipped) - 40))
    for t, why in refused:
        out("  REFUSED row %s: %s" % (t, str(why)[:160]))
    if not apply:
        out("Nothing written; add --apply to write %s." % ledger)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
