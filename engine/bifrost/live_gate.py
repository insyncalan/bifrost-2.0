"""Row 2064 part A (goal G11): the live gate of the release cut. The cut goes live (the file cut.apply) only when the 3 newest dry-run records, of 3 different slots, are all clean.
Pure: it reads the record files of one folder and nothing else (no clock, no network, no write).

is_clean(code, state, alert, texts) -> True only for exit 0, state cut or skip, alert "no" and no NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY text.
count_clean(folder) -> 0..3: the clean records counted from the newest (file names are slots, newest last in sort order); the count stops at the first record that is not clean.
A record counts as not clean when it is a symlink or not a regular file, is over 64 KB, is not a JSON object, has clean other than true, exit other than 0, or a slot already counted."""
import json
import os

NEED = 3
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
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def count_clean(folder):
    try:
        names = sorted((n for n in os.listdir(folder) if n.endswith(".json")), reverse=True)
    except OSError:
        return 0
    seen = []
    for n in names[:NEED]:
        r = _read(os.path.join(folder, n))
        slot = r.get("slot") if r else None
        if r is None or r.get("clean") is not True or r.get("exit") != 0 or not isinstance(slot, str) or not slot or slot in seen:
            break
        seen.append(slot)
    return len(seen)
