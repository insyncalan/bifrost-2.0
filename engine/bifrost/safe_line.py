"""Row 2070 (ReDoS) part A1: a line cap before the ready/fix/points regexes. Text that reaches these regexes comes from a PR body any author controls;
a 100 KB single line made some of them run for minutes (quadratic). Rule: a text longer than LINE_MAX (2,000) characters is NO MATCH (a search or match gives None, a sub leaves the text as it is, a findall gives []); up to LINE_MAX the result is the plain re result."""
import re

LINE_MAX = 2000
_RUN = re.compile(r"\s{9,}")


def squeeze(line):
    """The line with every whitespace run of 9 or more characters replaced by ONE space (a run of 8 or fewer is untouched, so a normal line is unchanged);
    linear. Used where a regex has two adjacent whitespace parts: a long run is then one space, so the regex never sees it."""
    return _RUN.sub(" ", line)


def prep(line):
    """squeeze(line), or None (= no match) when that is still longer than LINE_MAX. A long-run line gives the result the plain regex gives on the squeezed line."""
    return capped(squeeze(line)) if isinstance(line, str) else None


def capped(line):
    """The line itself, or None (= no match, not a field) when it is longer than LINE_MAX."""
    return line if isinstance(line, str) and len(line) <= LINE_MAX else None


class Capped:
    """A compiled pattern whose methods treat a text over LINE_MAX as no match: match/fullmatch/search give None, findall gives [], finditer gives an empty iterator,
    sub gives the text unchanged, subn gives (text, 0), split gives [text] (not split)."""

    def __init__(self, pattern, flags=0):
        self._re = re.compile(pattern, flags)
        self.raw = self._re                          # the plain compiled pattern: only for a text the caller has already collapsed
        self.pattern, self.flags = self._re.pattern, self._re.flags

    def match(self, s):
        return self._re.match(s) if capped(s) is not None else None

    def fullmatch(self, s):
        return self._re.fullmatch(s) if capped(s) is not None else None

    def search(self, s):
        return self._re.search(s) if capped(s) is not None else None

    def findall(self, s):
        return self._re.findall(s) if capped(s) is not None else []

    def sub(self, repl, s, count=0):
        return self._re.sub(repl, s, count) if capped(s) is not None else s

    def finditer(self, s):
        return self._re.finditer(s) if capped(s) is not None else iter(())

    def subn(self, repl, s, count=0):
        return self._re.subn(repl, s, count) if capped(s) is not None else (s, 0)

    def split(self, s, maxsplit=0):
        return self._re.split(s, maxsplit) if capped(s) is not None else [s]
