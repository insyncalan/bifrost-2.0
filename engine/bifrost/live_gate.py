"""Row 2064 part A (goal G11): the live gate of the release cut. The cut goes live (the file cut.apply) only when the newest dry-run record is clean and fresh (CUT_NEED = 1; it was the 3 newest of 3 different slots).
Pure: it reads the record files of one folder and nothing else (no clock, no network, no write).

is_clean(code, state, alert, texts) -> True only for exit 0, state cut or skip, alert "no" and no NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY text.
count_clean(folder, now, keyed=True, need=NEED) -> 0..need: the clean records counted from the newest (the cut passes need=CUT_NEED = 1, so only the newest record counts; release_exec keeps 3) (file names are slots, newest last in sort order); the count stops at the first record that is not clean. `now` is epoch seconds given by the caller (no clock is read here).
slot_time(slot) -> epoch seconds of a slot name YYYY-MM-DD-HH read in the slot zone (Dubai, as slot_of of tools/cut_run.py builds it), or None when it does not parse.
A record counts as not clean when it is a symlink or not a regular file, is over 64 KB, is not a JSON object, has clean other than true, exit other than the int 0 (not false, not 0.0), a slot already counted, a file name other than <slot>.json, a folder that is a symlink, a time in the future (after now) or older than MAX_AGE (72 h) before now, or a slot name that does not parse."""
import datetime
import json
import os
import re

NEED = 3                 # release_exec (tools/release_exec.py) and the default of count_clean
CUT_NEED = 1             # the cut gate (tools/cut_run.py): ONE clean dry slot (Alan 05-12 ~11:15, re-confirmed 06-12 11:4x)
MAX_AGE = 72 * 3600      # seconds: 3 cut slots at 2 per day need 1.5 days, 72 h tolerates a missed slot
SLOT_ZONE = datetime.timezone(datetime.timedelta(hours=4))      # the zone of the slot names of tools/cut_run.py (Dubai)
MAX_BYTES = 64 * 1024
BAD = ("NOT CHECKED", "NO GREEN COMMIT", "NOT DONE", "REPORT ONLY")


def is_clean(code, state, alert, texts=()):
    return code == 0 and state in ("cut", "skip") and alert == "no" and not any(w in t for t in texts if isinstance(t, str) for w in BAD)


def _read(path):
    """the record object of one file, or None when it is not a clean read of a small regular JSON object"""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        d = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError, MemoryError):      # ValueError covers bad UTF-8 and bad JSON; a deeply nested file is not clean, never an exception
        return None
    return d if isinstance(d, dict) else None


_SLOT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{2}", re.ASCII)


def slot_time(slot):
    if not isinstance(slot, str) or not _SLOT.fullmatch(slot):
        return None
    try:
        return datetime.datetime(int(slot[:4]), int(slot[5:7]), int(slot[8:10]), int(slot[11:13]), tzinfo=SLOT_ZONE).timestamp()
    except ValueError:
        return None


def fresh(t, now):
    """True when t (epoch seconds) is not after now and not older than MAX_AGE before now"""
    return t is not None and not isinstance(now, bool) and isinstance(now, (int, float)) and 0 <= now - t <= MAX_AGE


def file_time(name, rec):
    """epoch seconds of a record named <digits>.json: only when the file name is exactly '%010d' % when of the integer `when` of the record (a bool is no integer; no leading-zero alias names)"""
    stem = name[:-5]
    when = rec.get("when") if rec else None
    if isinstance(when, bool) or not isinstance(when, int) or when < 0 or stem != "%010d" % when:
        return None
    return when


def count_clean(folder, now, keyed=True, need=NEED):
    """keyed=False (release_exec records, named by time <epoch>.json, no slot): the same rules; the time is the integer in the file name and must equal the integer `when` of the record, else not clean; the file name is the identity"""
    try:
        if os.path.islink(folder):
            return 0
        names = sorted((n for n in os.listdir(folder) if n.endswith(".json")), reverse=True)
    except OSError:
        return 0
    seen = []
    for n in names[:need]:
        r = _read(os.path.join(folder, n))
        if keyed:
            slot = r.get("slot") if r else None
            t = slot_time(slot)
            named = isinstance(slot, str) and n == slot + ".json"
        else:
            slot = n
            t = file_time(n, r)
            named = True
        if r is None or r.get("clean") is not True or type(r.get("exit")) is not int or r["exit"] != 0 or not isinstance(slot, str) or not slot or not named or slot in seen or not fresh(t, now):
            break
        seen.append(slot)
    return len(seen)


def count_clean_files(folder, now):
    return count_clean(folder, now, keyed=False)
