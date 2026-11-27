"""P9b seed step: put the old live ledger's rows into the SHADOW ledger (the Dum-E gateway file the hourly drift job reads), so every board card has a ledger row (an empty shadow ledger makes
every card "no-ledger-row"). OFFLINE: reads one file, writes only the shadow ledger file. No token, no network, no board, no old-ledger write.
  python3 ~/wo/ledger.py list --json > ~/bifrost-shadow/ledger-rows.json          (read only, on the box that holds the old ledger)
  cd ~/bifrost-2.0/engine && python3 -m bifrost.seed ~/bifrost-shadow/ledger-rows.json --ledger ~/bifrost-shadow/ledger.db [--apply]
Input: that `list --json` output ({"rows": [...]}) or a plain list of rows ({"row", "stage", "release", ...}). Each row becomes ONE event through Gateway.append (source `oldledger`, role Dum-E,
the stage in the NEW numbering, the release kept in the ticket's state). Dry run by default (--apply writes). Run it again when the old ledger moved on: a row whose stage and release are
already in the shadow ledger adds nothing; a changed row adds one event. Exit: 0 clean, 1 an event was refused, 2 NOT CHECKED (input unreadable or the ledger file could not be opened).
Stage numbers (importer.stage_now, 24-11): old 5 and 6 are one stage: 5 only with a green read on the exact head (`read_green_head` true; `list --json` does not carry it, so 4), old 7 -> 6, old 8 -> 7.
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


def new_stage(row):
    st = row.get("stage")
    if st in (5, 6):
        return 5 if row.get("read_green_head") is True else 4
    return {7: 6, 8: 7}.get(st, st)


def decide(state, env):
    """The gateway's fold, plus the release the event names (the state keeps it; drift reads it)."""
    st = dume.fold(state, env)
    if "release" in env["event"]:
        st["release"] = env["event"]["release"]                 # null too: a row in work that lost its release keeps no old one
    return st


def read_rows(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("rows")
    if not isinstance(data, list):
        raise ValueError('the file holds no list of rows (expected `ledger.py list --json` output with "rows", or a list)')
    return data


def plan(rows, have):
    """-> (to_write [(ticket, stage, release, the row's time or None)], already_there [ticket], skipped [(row, why)]). have: {ticket: (stage, release)} already in the shadow ledger.
    release is None for a row in work whose release is "none"."""
    todo, same, skipped, seen = [], [], [], set()
    for r in rows:
        row = r.get("row") if isinstance(r, dict) else None
        ticket = str(row).strip() if isinstance(row, (int, str)) and not isinstance(row, bool) and str(row).strip().isdigit() else None
        stage = new_stage(r) if ticket else None
        if ticket is None or isinstance(stage, bool) or stage not in dume.STAGES:
            skipped.append((row, "no usable row number or stage"))
        elif ticket in seen:
            skipped.append((ticket, "the row number is in the file a second time: only the first is taken"))
        elif not (isinstance(r.get("release"), str) and (REAL_RELEASE.match(r["release"].strip()) or (r["release"].strip().lower() == "none" and r.get("stage") in IN_WORK))):
            skipped.append((ticket, "release %r is not a real release: the ledger does not track backlog rows (a row in work with release none is taken)" % (r.get("release"),)))
        else:
            seen.add(ticket)
            release = r["release"].strip() if REAL_RELEASE.match(r["release"].strip()) else None
            if have.get(ticket) == (stage, release):
                same.append(ticket)
            else:
                todo.append((ticket, stage, release, r["ts"] if type(r.get("ts")) is int and r["ts"] > 0 else None))
    return todo, same, skipped


def held(path):
    """{ticket: (stage, release)} of a shadow ledger that exists, read only; {} when there is no file."""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    except sqlite3.Error:
        return {}
    try:
        return {t: (s, (json.loads(st) or {}).get("release")) for t, s, st in con.execute("SELECT ticket, stage, state FROM ticket_state")}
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
    todo, same, skipped = plan(rows, held(ledger))
    refused = []
    undated = [t for t, _, _, at in todo if at is None or at > int(now())]
    if apply and todo:
        try:
            gw = dume.Gateway(ledger, now=lambda: int(now()), decide=decide)
        except (sqlite3.Error, OSError) as e:
            out("NOT CHECKED: the ledger file could not be opened (%s): nothing written" % str(e)[:140])
            return 2
        try:
            for ticket, stage, release, at in todo:
                seq = gw.last_seq(ticket) + 1
                body = json.dumps([ticket, stage, release, seq])          # the seq too: a row that goes back to a stage it had is a new event, not the old one again
                env = {"ticket": ticket, "seq": seq, "source": SOURCE, "source_id": "%s-%s" % (ticket, hashlib.sha1(body.encode()).hexdigest()[:12]),
                       "event": {"kind": "SEEDED_FROM_OLD_LEDGER", "release": release}, "stage": stage, "actor": ACTOR, "role": "Dum-E", "ts": int(now()) if ticket in undated else at}
                res = gw.append(env)
                if res["status"] != "accepted":
                    refused.append((ticket, res.get("reason") or res["status"]))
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
