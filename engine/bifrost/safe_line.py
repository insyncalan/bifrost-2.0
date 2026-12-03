"""Row A (ReDoS) part A1: a line cap before the ready/fix/points regexes. Text that reaches these regexes comes from a PR body any author controls;
a 100 KB single line made some of them run for minutes (quadratic). Rule: a text longer than LINE_MAX (2,000) characters is NO MATCH (a search or match gives None, a sub leaves the text as it is, a findall gives []); up to LINE_MAX the result is the plain re result."""
import re

LINE_MAX = 2000


def capped(line):
    """The line itself, or None (= no match, not a field) when it is longer than LINE_MAX."""
    return line if isinstance(line, str) and len(line) <= LINE_MAX else None


class Capped:
    """A compiled pattern whose match/fullmatch/search/sub/findall treat a text over LINE_MAX as no match."""

    def __init__(self, pattern, flags=0):
        self._re = re.compile(pattern, flags)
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
