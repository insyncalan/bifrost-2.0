"""Row 2064 part A (goal G11): the live gate of the release cut. The cut goes live (the file cut.apply) only when the 3 newest dry-run records, of 3 different slots, are all clean.
Pure: it reads the record files of one folder and nothing else (no clock, no network, no write).

is_clean(code, state, alert, texts) -> True only for exit 0, state cut or skip, alert "no" and no NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY text.
count_clean(folder, now) -> 0..3: the clean records counted from the newest (file names are slots, newest last in sort order); the count stops at the first record that is not clean. `now` is epoch seconds given by the caller (no clock is read here).
slot_time(slot) -> epoch seconds of a slot name YYYY-MM-DD-HH read in the slot zone (Dubai, as slot_of of tools/cut_run.py builds it), or None when it does not parse.
A record counts as not clean when it is a symlink or not a regular file, is over 64 KB, is not a JSON object, has clean other than true, exit other than the int 0 (not false, not 0.0), a slot already counted, a file name other than <slot>.json, a folder that is a symlink, a time in the future (after now) or older than MAX_AGE (72 h) before now, or a slot name that does not parse."""
import datetime
import json
import os
import re

NEED = 3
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


def count_clean(folder, now):
    try:
        if os.path.islink(folder):
            return 0
        names = sorted((n for n in os.listdir(folder) if n.endswith(".json")), reverse=True)
    except OSError:
        return 0
    seen = []
    for n in names[:NEED]:
        r = _read(os.path.join(folder, n))
        slot = r.get("slot") if r else None
        if r is None or r.get("clean") is not True or type(r.get("exit")) is not int or r["exit"] != 0 or not isinstance(slot, str) or not slot or n != slot + ".json" or slot in seen or not fresh(slot_time(slot), now):
            break
        seen.append(slot)
    return len(seen)
