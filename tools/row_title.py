"""row_title (row 2247): the ONE reader of the Row N of a PR TITLE, shared by tools/pr_link_merged.py (the linker, row 2196) and tools/merged_to_5.py (the mover, row 2198).

    title_row(title) -> (N as str, None) | (None, why)

The rule is the strict one the mover had (merged_to_5.py of row 2198): the title STARTS with `Row N` (capital R, ONE ASCII space, N a whole number: 0 or no leading zero), then the end, an ASCII space, a tab or a colon.
A second row in the title (`Row 5 and 6`, `Row 5, 6`, a second `Row M`) is two rows. Not text, over MAX_TITLE characters, or a control character (a newline included) anywhere = NOT CHECKED. Never a branch name.
`why` is NO_START when the title does not start with Row N at all (a caller may then try its own other source); TWO_ROWS... (the numbers named) for two rows; every other `why` (a bad form, a leading zero, not text, too long, a control character) is a title this parser refuses outright.
Pure: no I/O. LIMIT: only the title; the row-from-body rule of the linker is not here."""
import re

MAX_TITLE = 300
NO_START = "the title does not start with Row N (N a whole number, no leading zero)"
TWO_ROWS = "the title names two rows"
# the kinds of read(): OK, NO_START (no Row N at the start at all), TWO (two rows), ZERO (Row 05), FORM (starts like Row N but not in the strict form), BAD (not text, too long, a control character)
OK, NO_START_KIND, TWO, ZERO, FORM, BAD = "ok", "no_start", "two", "zero", "form", "bad"
_ROW_LEAD = re.compile(r"\ARow ((?:0|[1-9][0-9]*))(?=[ \t:]|\Z)")
_SECOND = re.compile(r"\A\s*(?:[-\u2013\u2014,/&+]|and\b|or\b|row\b)\s*(?:row\s*)?#?[0-9]", re.I)
_MORE = re.compile(r"\s*(?:[-\u2013\u2014./,&+]\s*#?[0-9]|(?:and|or)\s+#?[0-9])", re.I | re.A)
_ROW_ANY = re.compile(r"(?<![A-Za-z0-9])Row\s+[0-9]+", re.I)
_LOOSE = re.compile(r"\s*row\s+([0-9]+)", re.I | re.A)
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _two(title, lead):
    nums = sorted({lead} | {o.split()[-1] for o in _ROW_ANY.findall(title)}, key=lambda x: (len(x), x))
    return "%s (%s)" % (TWO_ROWS, ", ".join("row " + n[:40] for n in nums) if len(nums) > 1 else title[:40])


def read(title):
    """-> (N | None, kind, why): the detail the linker needs (it names the rows of a two-row title, tells a leading zero from a missing Row N)."""
    if not isinstance(title, str):
        return None, BAD, "the title is not text"
    if len(title) > MAX_TITLE:
        return None, BAD, "the title is over %d characters" % MAX_TITLE
    if _CTRL.search(title):
        return None, BAD, "the title holds a control character"
    m = _ROW_LEAD.match(title)
    if not m:
        lo = _LOOSE.match(title)
        if not lo:
            return None, NO_START_KIND, NO_START
        if _MORE.match(title[lo.end():]):
            return None, TWO, _two(title, lo.group(1))      # 'Row 5-6', 'Row 5.5', 'Row 5/6': a second number after the first
        if len(lo.group(1)) > 1 and lo.group(1).startswith("0"):
            return None, ZERO, "the row number has a leading zero"
        return None, FORM, NO_START
    if _SECOND.match(title[m.end():]):
        return None, TWO, _two(title, m.group(1))
    for o in _ROW_ANY.findall(title):
        if o.split()[-1] != m.group(1):
            return None, TWO, _two(title, m.group(1))
    return m.group(1), OK, ""


def title_row(title):
    """-> (N as str, None) | (None, why). The words of the mover's row 2198 reader (its tests pin them): every title that is not a strict Row N is NO_START, except two rows seen after a strict lead."""
    n, kind, why = read(title)
    if n is not None:
        return n, None
    if kind == TWO and _ROW_LEAD.match(title):
        return None, TWO_ROWS
    if kind == BAD:
        return None, why
    return None, NO_START
