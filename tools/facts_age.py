"""facts_age (defect 2235): THE age rule of the per-PR gh facts files, in one place, shared by tools/gh_facts_collect.py (the writer), tools/read_tick.py and tools/byeye_tick.py (the readers).
Pure: no file, no network, no write. A facts file is {ticket: facts}; the facts' read_at is the text the collector wrote (YYYY-MM-DDTHH:MM:SSZ, UTC)."""
import datetime
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exit_tick  # noqa: E402

FACTS_MAX_AGE_HOURS = 1      # the collector runs every 10 minutes and the readers hourly, so a file over 1 hour old means the producer missed several runs: such a file is NOT CHECKED, never read as current, never deleted
READ_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"      # exactly what the collector writes


def printable(x, cap=120):
    """a value for a line of text: control characters escaped, at most cap characters"""
    s = exit_tick.safe_line(x)
    return s if len(s) <= cap else s[:cap] + "..."


def _has_form(at):
    try:
        return isinstance(at, str) and len(at) <= 40 and bool(datetime.datetime.strptime(at, READ_AT_FORMAT))
    except ValueError:
        return False


def age_hours(read_at, now=None):
    """-> hours between read_at and now (epoch seconds, default the clock), or None when read_at is missing, not text, not of that form or in the future."""
    if not _has_form(read_at):
        return None
    t = datetime.datetime.strptime(read_at, READ_AT_FORMAT).replace(tzinfo=datetime.timezone.utc).timestamp()
    age = (time.time() if now is None else now) - t
    return None if age < 0 else age / 3600


def facts_age_why(d, now=None, max_hours=None):
    """-> None when every ticket entry of the parsed facts file d ({ticket: facts}) has a read_at of at most max_hours (default FACTS_MAX_AGE_HOURS) ago, else the reason text (the caller adds NOT CHECKED and the file name) naming the age."""
    limit = FACTS_MAX_AGE_HOURS if max_hours is None else max_hours
    if not isinstance(d, dict) or not d:
        return "not a {ticket: facts} object"
    for f in d.values():
        at = f.get("read_at") if isinstance(f, dict) else None
        h = age_hours(at, now)
        if h is None:
            return "no readable read_at (%s), its age is unknown" % ("missing" if not isinstance(f, dict) or "read_at" not in f else "in the future" if _has_form(at) else "not a time of the form YYYY-MM-DDTHH:MM:SSZ")
        if h > limit:
            return "%.1f hours old (read_at %s), more than %s hour(s)" % (h, printable(at), limit)
    return None
