"""Row 2091 (ReDoS, part A1b): hand-written LINEAR-TIME equivalents of the numbered-line, test-tail, heading and source-line regexes of the ready tools.
Each gives the SAME result as the original regex (the one before the line cap of row 2070 A1) for a line of ANY length (proved by a differential in tests/test_g11_redos_a1b.py);
the regex was quadratic or cubic on a long run of white space, a plain re was never wrong. A text with a newline falls back to the original regex (no caller has one: bodies are split at newlines).
\\s is str.isspace, \\d is str.isdecimal (the same sets as the re module for str)."""
import re

_TAIL_AFTER = re.compile(r"\s*test\s*:", re.I)
_KEYWORD = re.compile(r"(source of truth|guarded|scope in|scope out)", re.I)


class _M:
    """The little part of a match object the callers use: group(n), groups()."""

    def __init__(self, whole, *groups):
        self._w, self._g = whole, groups

    def group(self, n=0):
        return self._g[n - 1] if n else self._w

    def groups(self):
        return self._g


def _skip(s, i, pred=str.isspace):
    n = len(s)
    while i < n and pred(s[i]):
        i += 1
    return i


class Numbered:
    """^[\\s*]\\d+[.)]\\s+(.*\\S)[\\s*][$]: lead = a leading \\s* is allowed; tail = a trailing \\s* is allowed (else the text must end with a non-space);
    group_marker: group 1 is the number with its marker (else the digits only) and the text is the last group."""

    def __init__(self, pattern, lead, tail, group_marker=None):
        self.re, self.lead, self.tail, self.marker = re.compile(pattern), lead, tail, group_marker

    def match(self, s):
        if "\n" in s:
            return self.re.match(s)
        i = _skip(s, 0) if self.lead else 0
        j = _skip(s, i, str.isdecimal)
        if j == i or j >= len(s) or s[j] not in ".)" or j + 1 >= len(s) or not s[j + 1].isspace():
            return None
        m = _skip(s, j + 1)
        end = len(s.rstrip()) if self.tail else len(s)
        if end <= m or (not self.tail and s[-1].isspace()):
            return None
        text = s[m:end]
        if self.marker is None:
            return _M(s, text)
        return _M(s, s[i:j + 1] if self.marker else s[i:j], text)


class TestTail:
    """\\s*\\|\\s*test\\s*:.*$ with re.I, used as .sub("", text): the text up to the white space before the first `|` that is followed by test and a colon."""

    def __init__(self, pattern, flags):
        self.re = re.compile(pattern, flags)

    def sub(self, repl, text):
        if repl != "" or "\n" in text:
            return self.re.sub(repl, text)
        q = text.find("|")
        while q != -1:
            if _TAIL_AFTER.match(text, q + 1):
                p = q
                while p > 0 and text[p - 1].isspace():
                    p -= 1
                return text[:p]
            q = text.find("|", q + 1)
        return text


def _rest_ok(s, p):
    """\\**_*\\s*[:?]?\\**\\s*(?:[:(].*)?$ at position p."""
    p = _skip(s, p, "*".__eq__)
    p = _skip(s, p, "_".__eq__)
    p = _skip(s, p)
    if p < len(s) and s[p] in ":(":
        return True                              # a ':' may be the optional [:?] or the tail: both succeed; '(' starts the tail
    if p < len(s) and s[p] == "?":
        p += 1
    p = _skip(s, p, "*".__eq__)
    p = _skip(s, p)
    return p >= len(s) or s[p] in ":("


def heading_parse(s):
    """The groups (group 1 present, group 2 present, title) of the heading regex
    ^(#{1,6}\\s*|\\*\\*|__)?\\s*(\\d+[.)]\\s*)?\\**_*([A-Za-z][A-Za-z /-]{1,40}?)\\**_*\\s*[:?]?\\**\\s*(?:[:(].*)?$ on s, or None."""
    if "\n" in s:
        m = _HEADING.match(s)
        return (bool(m.group(1)), bool(m.group(2)), m.group(3)) if m else None
    n, i, g1 = len(s), 0, False
    if s.startswith("#"):
        j = _skip(s, 0, "#".__eq__)
        if j > 6:
            return None
        i, g1 = j, True
    elif s.startswith("**") or s.startswith("__"):
        i, g1 = 2, True
    i = _skip(s, i)
    j = _skip(s, i, str.isdecimal)
    g2 = j > i
    if g2:
        if j >= n or s[j] not in ".)":
            return None
        i = _skip(s, j + 1)
    i = _skip(s, i, "*".__eq__)
    i = _skip(s, i, "_".__eq__)
    if i >= n or not ("A" <= s[i] <= "Z" or "a" <= s[i] <= "z"):
        return None
    k = i + 1                                      # the title: the letter, then 1 to 40 of [A-Za-z /-], the shortest that lets the rest match
    limit = min(n, i + 41)
    while k < limit and (s[k] in " /-" or "A" <= s[k] <= "Z" or "a" <= s[k] <= "z"):
        k += 1
    for e in range(i + 2, k + 1):
        if _rest_ok(s, e):
            return g1, g2, s[i:e]
    return None


_HEADING = re.compile(r"^(#{1,6}\s*|\*\*|__)?\s*(\d+[.)]\s*)?\**_*([A-Za-z][A-Za-z /-]{1,40}?)\**_*\s*[:?]?\**\s*(?:[:(].*)?$")


def source_name(ln):
    """The lowercase group 1 of ^\\s*\\**\\s*(source of truth|guarded[^:]*|scope in|scope out)\\s*\\**\\s*:\\s*\\**\\s*(.*)$ (re.I) on ln, or None."""
    if "\n" in ln:
        m = _SOURCE.match(ln)
        return m.group(1).lower() if m else None
    i = _skip(ln, _skip(ln, _skip(ln, 0), "*".__eq__))
    m = _KEYWORD.match(ln, i)
    if not m:
        return None
    if m.group(1).lower() == "guarded":
        c = ln.find(":", m.end())
        return ln[i:c].lower() if c != -1 else None
    p = _skip(ln, _skip(ln, _skip(ln, m.end()), "*".__eq__))
    return m.group(1).lower() if p < len(ln) and ln[p] == ":" else None


_SOURCE = re.compile(r"^\s*\**\s*(source of truth|guarded[^:]*|scope in|scope out)\s*\**\s*:\s*\**\s*(.*)$", re.I)
