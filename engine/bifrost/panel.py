"""W8-1: the ticket panel is the event list of the ticket: one row per ledger event, in ledger order: event, head, result, time (Dubai).
The old sections are not rebuilt (design, Logging). Reads the ledger table event_log only; writes nothing."""
import datetime
import json
import sqlite3
import urllib.parse
from pathlib import Path

from . import db, heartbeat

NC = "not checked"


def build_events(rows):
    """[{event, head, result, time}] for rows in ledger order, or "no events". A row that is not a record, or has no event name, shows event and result "not checked"; this never raises."""
    out = []
    for r in rows:
        try:
            kind = r["kind"]
            if not isinstance(kind, str) or not kind:
                raise ValueError
            res = r["result"]
            if res is None:
                body = json.loads(r["body"]) if isinstance(r["body"], str) else r["body"]
                res = body.get("result") if isinstance(body, dict) else None
            out.append(dict(event=kind, head=r["head"], result=res or None, time=r["time_dubai"]))
        except (TypeError, KeyError, ValueError, IndexError):
            out.append(dict(event=NC, head=None, result=NC, time=None))
    return out or "no events"


SQL = "SELECT kind, body, head, result, time_dubai FROM event_log WHERE ticket = ? ORDER BY seq"


def ticket_panel(source, ticket):
    """The events of one ticket from the ledger (event_log), in the ticket's sequence order. `source` is a connection (read as is) or a database path (opened read-only: a missing,
    unreadable or non-database path creates nothing and gives one "not checked" row)."""
    if isinstance(source, sqlite3.Connection):
        source.row_factory = sqlite3.Row
        return build_events(source.execute(SQL, (str(ticket),)).fetchall())
    uri = "file:" + urllib.parse.quote(str(Path(source).absolute()), safe="/") + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True)
        try:
            con.row_factory = sqlite3.Row
            return build_events(con.execute(SQL, (str(ticket),)).fetchall())
        finally:
            con.close()
    except sqlite3.Error:
        return build_events([None])


DUBAI = datetime.timedelta(hours=4)      # Asia/Dubai has no daylight saving: UTC+4 all year


def dubai_hhmm(box_hhmm):
    """A UTC box time "HH:MM" as Dubai time "HH:MM" (03:57 -> 07:57); anything else is "not checked"."""
    try:
        h, m = box_hhmm.split(":")
        t = datetime.datetime(2000, 1, 1, int(h), int(m)) + DUBAI
        return t.strftime("%H:%M")
    except (AttributeError, ValueError):
        return NC


def pipeline_rows(path, jobs=None):
    """P0 (AP5, AP6): one row per job of the table, in table order: {job, last_ran (Dubai "YYYY-MM-DD HH:MM"), last_result, scheduled_dubai}. A job with no heartbeat shows "not checked" for last ran and last result;
    scheduled_dubai is the Dubai time of a UTC job's daily box time, "not checked" when the table has none. Reads the heartbeat file only."""
    jobs = heartbeat.JOBS if jobs is None else jobs
    beats = heartbeat.last(path)
    rows = []
    for job, cfg in jobs.items():
        b = beats.get(job)
        ran = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=b["ts"]) + DUBAI).strftime("%Y-%m-%d %H:%M") if b else NC
        at = cfg.get("at") if isinstance(cfg, dict) and cfg.get("tz") == "UTC" else None
        rows.append(dict(job=job, last_ran=ran, last_result=b["result"] if b else NC, scheduled_dubai=dubai_hhmm(at) if at else NC))
    return rows

RED_CHIP = "Red"      # the word is decided (Parker, ticket 1796)


def chips(source):
    """{ticket: RED_CHIP} for every red ticket of the ledger (read only). `source` is a connection."""
    from . import red_marker
    return {t: RED_CHIP for t in red_marker.red_tickets(source)}


def chip(source, ticket):
    """The Pipeline chip of one ticket: RED_CHIP when it is red, else None."""
    return chips(source).get(str(ticket))


def pickup_digest(got):
    """P1 (C4, AP3): one digest line per lead that stays below 10 in Build, from pickup.plan(): "<lead>: <n> below 10 in Build, nothing enterable". The wording is NEEDS JARVIS."""
    out = []
    for lead, n in sorted(got.get("shortfall", {}).items()):
        out.append("%s: not checked (Build count not read)" % lead if n == NC else "%s: %d below 10 in Build, nothing enterable" % (lead, n))
    return out
