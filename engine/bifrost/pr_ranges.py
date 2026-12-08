"""Row 2243: the stored-diff reader. Turns ONE stored Dum-E PR diff doc (ISSUEBODY prdiff.N: body, comments, head_sha, fetched_at, truncated, pr_updated_at) into the changed NEW-side line ranges per file,
so that file_clash (entry_check) can compare ranges of an open PR instead of whole files. Pure: no network, no subprocess, no file, no ledger, no board; it never queues a request.

    parse_prdiff(doc, pr_head) -> {"why": None | str, "ranges": {file: [(a, b), ...]}, "whole": {file: why}}
    with_ranges(entry, read, pr_head) -> (entry, why)    entry = {"pr": n, "files": [...]}; read() returns the stored doc

"why" is a NOT CHECKED reason for the whole PR (no ranges at all; the whole-file compare stays). A file in "whole" could not be read as ranges (binary, a rename, no hunks, a bad hunk header or count): it stays a whole-file entry (fail closed, never a pass)."""
from datetime import datetime

NC = "not checked: "
MAX_BODY = 400000      # the Dum-E max_chars: a longer body is NOT CHECKED, never parsed
MAX_RANGES = 5000      # more ranges than this in one file: that file stays whole
MAX_FILES = 5000
_DIGITS = "0123456789"
_BIN = ("(no patch: binary file or too large for the API)", "GIT binary patch", "Binary files ")


def _num(t):
    return 1 <= len(t) <= 9 and all(c in _DIGITS for c in t)


def _pair(t):
    """'a' or 'a,b' -> (a, b) as ints (b defaults to 1), or None for anything else (sign, huge number, empty, extra part)."""
    p = t.split(",")
    if len(p) > 2 or not all(_num(x) for x in p):
        return None
    return int(p[0]), (int(p[1]) if len(p) == 2 else 1)


def _header(line):
    """'@@ -a,b +c,d @@ ...' -> (a, b, c, d), or None when it does not parse or the numbers are not sane (start 0 with a count)."""
    if not line.startswith("@@ -"):
        return None
    parts = line.split(" ")
    if len(parts) < 4 or parts[0] != "@@" or not parts[1].startswith("-") or not parts[2].startswith("+") or parts[3] != "@@":
        return None
    o, n = _pair(parts[1][1:]), _pair(parts[2][1:])
    if o is None or n is None:
        return None
    if (o[0] == 0 and o[1] > 0) or (n[0] == 0 and n[1] > 0):
        return None
    return o + n


def _hunks(lines, i, end):
    """Read the hunks of one block lines[i:end] -> (ranges, why). A hunk is read by its counts: a cut hunk or a count that disagrees with the lines is `why`."""
    ranges = []
    while i < end:
        h = _header(lines[i])
        if h is None:
            return None, "a hunk header does not parse: %r" % lines[i][:60]
        _oa, ol, na, nl = h
        i += 1
        new = na
        run = None      # (start, end) of the changed run on the new side, or the position of a pure deletion
        while ol > 0 or nl > 0:
            if i >= end:
                return None, "a hunk is cut (counts left over)"
            ln = lines[i]
            c = ln[:1]
            if c == "\\":
                i += 1
                continue
            if c in (" ", ""):
                if ol < 1 or nl < 1:
                    return None, "a hunk has more lines than its counts"
                ol, nl = ol - 1, nl - 1
                run = _flush(ranges, run)
                new += 1
            elif c == "-":
                if ol < 1:
                    return None, "a hunk has more lines than its counts"
                ol -= 1
                run = run or [max(new - 1, 1), max(new, 1), True]      # a deletion sits between new lines new-1 and new
            elif c == "+":
                if nl < 1:
                    return None, "a hunk has more lines than its counts"
                nl -= 1
                run = [new, new, False] if run is None or run[2] else [run[0], new, False]      # an added line replaces a deletion-only mark
                new += 1
            else:
                return None, "a hunk line starts with %r" % c
            i += 1
        _flush(ranges, run)
        while i < end and lines[i][:1] == "\\":
            i += 1
        if len(ranges) > MAX_RANGES:
            return None, "more than %d ranges" % MAX_RANGES
    return ranges, None


def _flush(ranges, run):
    if run:
        ranges.append((run[0], run[1]))
    return None


def parse_prdiff(doc, pr_head):
    """See the module text. Never raises on any input."""
    try:
        return _parse(doc, pr_head)
    except Exception as e:      # fail closed: never a crash, never a pass
        return _no(NC + "the stored diff could not be read (%s)" % type(e).__name__)


def _no(why):
    return {"why": why, "ranges": {}, "whole": {}}


def _when(t):
    """'2026-12-07T10:00:00Z' -> a datetime, or None for anything else (missing, None, not a str, another form)."""
    if not isinstance(t, str):
        return None
    try:
        return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _parse(doc, pr_head):
    if doc is None:
        return _no(NC + "no stored diff for this pull request")
    if not isinstance(doc, dict):
        return _no(NC + "the stored diff is not a record")
    if doc.get("truncated") is not False:
        return _no(NC + ("the stored diff is truncated" if doc.get("truncated") else "the stored diff does not say whether it is truncated"))
    if not (isinstance(pr_head, str) and pr_head):
        return _no(NC + "the head of the pull request was not given, so the stored diff cannot be matched to it")
    hs = doc.get("head_sha")
    if not (isinstance(hs, str) and hs):
        return _no(NC + "the stored diff has no readable head_sha")
    if hs != pr_head:
        return _no(NC + "the stored diff is stale: its head_sha is not the head of the pull request")
    fa, pu = _when(doc.get("fetched_at")), _when(doc.get("pr_updated_at"))
    if fa is None or pu is None:
        return _no(NC + "the times of the stored diff were not read (fetched_at or pr_updated_at is missing or not a time)")
    if fa < pu:
        return _no(NC + "the stored diff is stale (fetched_at before pr_updated_at)")
    body, com = doc.get("body"), doc.get("comments")
    if not isinstance(body, str):
        return _no(NC + "the stored diff has no text body")
    if len(body) > MAX_BODY:
        return _no(NC + "the stored diff is too large to read (over %d characters)" % MAX_BODY)
    if not isinstance(com, list) or len(com) > MAX_FILES or not all(isinstance(c, dict) and isinstance(c.get("filename"), str) and c["filename"] for c in com):
        return _no(NC + "the per-file list of the stored diff is not a list of named files")
    meta = {c["filename"]: c for c in com}
    lines = body.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    lines = [x[:-1] if x.endswith("\r") else x for x in lines]
    starts = [k for k, x in enumerate(lines) if x.startswith("diff --git ")]
    if not starts or starts[0] != 0:
        return _no(NC + "the stored diff has no diff --git line")
    out = {"why": None, "ranges": {}, "whole": {}}
    seen = set()
    for bi, s in enumerate(starts):
        e = starts[bi + 1] if bi + 1 < len(starts) else len(lines)
        name = lines[s][len("diff --git "):].rpartition(" b/")[2]
        blk = lines[s + 1:e]
        ren_to = next((x[len("rename to "):] for x in blk if x.startswith("rename to ")), None)
        ren_from = next((x[len("rename from "):] for x in blk if x.startswith("rename from ")), None)
        name = ren_to or name
        m = meta.get(name)
        if m is None:
            out["whole"][name] = "the file is not in the per-file list"
            continue
        seen.add(name)
        old = m.get("previous_filename") if isinstance(m.get("previous_filename"), str) else ren_from
        if old and old != name:
            out["whole"][old] = "the file was renamed to " + name
        h = next((k for k, x in enumerate(blk) if x.startswith("@@")), None)
        if m.get("has_patch") is False or any(b in x for x in blk[:h if h is not None else len(blk)] for b in _BIN):
            out["whole"][name] = "a binary or too large file has no patch"
        elif h is None:
            out["whole"][name] = "the file has no hunks (a rename or a mode change only)" if (old and old != name) else "the file has no hunks"
        else:
            r, why = _hunks(blk, h, len(blk))
            if why:
                out["whole"][name] = why
            elif not r:
                out["whole"][name] = "the file has no changed lines"
            else:
                out["ranges"][name] = r
    for f in meta:
        if f not in seen and f not in out["whole"]:
            out["whole"][f] = "the file has no diff block"
    return out


def with_ranges(entry, read, pr_head):
    """entry {"pr", "files"}; read() returns the stored doc. -> (new entry, why). On any failure (read raises, None, not a record, a bad doc) the entry comes back EQUAL to the old one with why set: no range invented, nothing written, nothing queued.
    On success the entry is a copy with "ranges" {file: [[a, b], ...]} beside "files" (files stays: the whole-file compare is the fallback for every file not in ranges)."""
    if not isinstance(entry, dict):
        return entry, NC + "the open pull request entry is not a record"
    try:
        doc = read()
    except Exception as e:
        return entry, NC + "the stored diff could not be read (%s)" % type(e).__name__
    got = parse_prdiff(doc, pr_head)
    if got["why"]:
        return entry, got["why"]
    new = dict(entry)
    new["ranges"] = {f: [list(x) for x in r] for f, r in got["ranges"].items()}
    new["whole"] = dict(got["whole"])
    return new, None
