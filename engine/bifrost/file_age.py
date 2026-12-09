"""PURE (row 2208). The age marker of a state file that its writer keeps on a failed run, and the one check every reader of such a file makes.
The writer puts an integer `written` (epoch seconds, the clock of ts) at the top level of the file. A reader calls stale_line(name, obj, now, limit): None when the file may be read, else ONE
`NOT CHECKED: ...` line naming the file and why, and the reader treats the file as not read. The age comes from the marker only, never from the file's mtime.
Not readable: no marker, a marker that is not an int (a bool, a float, text, None, a list), zero or negative, in the future (after `now`), or older than `limit` seconds (age == limit is still read)."""

KEY = "written"


def stale_line(name, obj, now, limit):
    """-> None when the file `obj` (the parsed json) is fresh at `now`, else the NOT CHECKED line"""
    if not isinstance(obj, dict) or KEY not in obj:
        return "NOT CHECKED: %s: no written-at marker, not read until the writer's next run" % name
    w = obj[KEY]
    if isinstance(w, bool) or not isinstance(w, int) or w <= 0:
        return "NOT CHECKED: %s: the written-at marker is not a positive whole number of seconds, not read until the writer's next run" % name
    if isinstance(now, bool) or not isinstance(now, int):
        return "NOT CHECKED: %s: the clock is not readable, not read" % name
    if w > now:
        return "NOT CHECKED: %s: the written-at marker is in the future, not read until the writer's next run" % name
    age = now - w
    if age > limit:
        return "NOT CHECKED: %s: %d minutes old, over the limit %d minutes, not read until the writer's next run" % (name, age // 60, limit // 60)
    return None
