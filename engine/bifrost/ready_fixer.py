"""Row 1884, piece b: the deterministic fixer for ready_fix.fix_ticket (the injected `fixer(ticket, body, reasons) -> new body`).
Pure: no file, no network, no clock, no model. Same body, same result; fixer(fixer(b)) == fixer(b); it never raises.

It repairs FORMAT only, and only where the information is already in the body:
  heading        a variant of the Five items heading (other level, bold, colon, plain line) becomes `## Five items`
  Size/Split/Risk  `Size : m`, `size - M`, `Risk - None`, a bullet or bold marker become `Size: M`, `Split: ...`, `Risk: none`
  Test cases     a bullet or variant header becomes `Test cases:`; a missing header line is added before the first case; list markers become `1.`
  `| test:`      a case line that has no `| test:` tail but names ONE test token (path.py::Class::test_x or test_x) gets ` | test: <that token>` appended, only when the line ENDS with one plain reference (path.py::[Class::]test_x or test_x; no backticks, quotes, URL or other path in the line);
                 trailing punctuation or quotes on an existing tail name are trimmed
It NEVER invents a Size, Split, Risk, case text or test name, never deletes or reorders a line, never touches a line outside the five-item section
(except one blank line before the heading, and the heading itself). Missing information (no size, fewer than 5 cases, no test name, two
different test names in one line, two Size lines) leaves that part as it is: the lint still fails, fix_ticket retries and escalates.
Lint codes it can repair when the information is present but misformatted: NO_SECTION (variant heading only), SIZE, SPLIT_L (Split line misformatted),
CASES_COUNT (header or list markers), CASE_TEST (a plain test reference at the end of the line), RISK. It cannot repair PART_SECTION or HOLD_TEXT (they need
content edits) nor any code whose fact is absent: those always escalate.
A body it does not understand (not a str, over MAX_CHARS or MAX_LINES, no or several Five items headings, a code fence in the section) is returned unchanged."""
import re

from . import ready
from .linear_re import Numbered
from .safe_line import Capped

MAX_CHARS = 1_000_000
MAX_LINES = 20_000
HEADING = "## Five items"
HEAD_LIKE = re.compile(r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*|__)?\s*five[\s_-]*items?\s*:?\s*(?:\*\*|__)?\s*:?\s*$", re.I)
FENCE = re.compile(r"^\s{0,3}(?:```|~~~)")
_FIELD = r"^\s*(?:[-*+•]\s+)?(?:\*\*|__|[*_])?\s*(size|split|risk)\s*(?:\*\*|__|[*_])?\s*(?:(\s*[:=\-–—]+\s*)|\s+)(?:\*\*|__|[*_])?\s*(.*?)\s*$"
FIELD_LOOSE = Capped(_FIELD, re.I)
_FIELD_PLAIN = re.compile(_FIELD, re.I)
TEST_HEAD_LOOSE = Capped(r"^\s*(?:[-*+•]\s+)?(?:#{1,6}\s*)?(?:\*\*|__)?\s*test[\s_-]*cases?\s*(?:\*\*|__)?\s*:?\s*(?:\*\*|__)?\s*$", re.I)
TEST_HEAD_LINT = re.compile(r"^[#*_\s]*test cases", re.I)
BULLET = re.compile(r"^\s*(?:[-*+•]|\(\d+\)|case\s*\d+\s*[:.)-]|\d+\s*[:–-])\s+(.*\S)\s*$", re.I)
NUMBERED = Numbered(r"^\s*(\d+[.)])\s+(.*\S)\s*$", True, True, True)
PIPE_TEST = re.compile(r"\|\s*test\s*:", re.I)
TAIL_NAME = re.compile(r"^(.*?\|\s*test\s*:\s*)[`'\"(]*([\w./:#\[\]-]+?)[`'\".,;)\s]*$", re.I)
PATH_TOKEN = Capped(r"[\w./-]+\.py::(?:\w+::)*test_\w+")
FUNC_TOKEN = re.compile(r"test_\w+")
MAX_LINE = 2000


def field_collapsed(line):
    """FIELD_LOOSE.match of the line with its white space runs collapsed to one space (so the plain pattern is linear, and a line over the cap is read as before the cap)."""
    return _FIELD_PLAIN.match(" ".join(line.split()))


def _test_ref(text):
    """The ONE clear test reference at the end of a case text, or None. Clear = the last word is a path.py::[Class::]test_x token, or a bare test_x,
    written plain (no backticks, quotes, URL or other path-like word in the line). Prose that merely mentions a name is left alone."""
    if "`" in text or "'" in text or '"' in text:
        return None
    words = text.split()
    if not words:
        return None
    core = words[-1].strip("()[].,;")
    if not (PATH_TOKEN.fullmatch(core) or FUNC_TOKEN.fullmatch(core)):
        return None
    if any(("/" in w or "::" in w or ".py" in w or "://" in w) for w in words[:-1]):
        return None
    for w in words[:-1]:                           # another, different test name earlier in the line: which one is meant is a guess
        for t in PATH_TOKEN.findall(w) + FUNC_TOKEN.findall(w):
            if t != core:
                return None
    return core


def _is_head(ln):
    return bool(ready.HEAD.match(ln)) and not ready.PART.match(ln)


class _Doc:
    def __init__(self, body):
        self.lines = body.split("\n")
        self.cr = "\r\n" in body

    def raw(self, i):
        return self.lines[i].rstrip("\r")

    def sq(self, i):
        """The line with whitespace runs collapsed (so no regex backtracks over spaces), or "" when it is still over MAX_LINE: such a line is never read."""
        out = " ".join(self.raw(i).split())
        return out if len(out) <= MAX_LINE else ""

    def indent(self, i):
        r = self.raw(i)
        return len(r) - len(r.lstrip(" "))

    def put(self, i, text):
        if self.raw(i) != text and self.sq(i) != " ".join(text.split()):
            self.lines[i] = text + ("\r" if self.lines[i].endswith("\r") else "")
            return True
        return False

    def out(self):
        return "\n".join(self.lines)


def _find_heading(doc):
    """Index of the one Five items heading candidate, or None (none, several, or inside a code fence)."""
    cands, fenced, in_fence = [], False, False
    for i in range(len(doc.lines)):
        ln = doc.sq(i)
        if doc.indent(i) <= 3 and FENCE.match(ln):
            in_fence = not in_fence
            continue
        if doc.indent(i) <= 3 and HEAD_LIKE.match(ln):
            cands.append(i)
            fenced = fenced or in_fence
    return cands[0] if len(cands) == 1 and not fenced else None


def _section_end(doc, start):
    for j in range(start + 1, len(doc.lines)):
        if _is_head(doc.raw(j)):
            return j
    return len(doc.lines)


def _fix_fields(doc, lo, hi):
    found = {"size": [], "split": [], "risk": []}
    for i in range(lo, hi):
        ln = doc.sq(i)
        if NUMBERED.match(ln):
            continue
        m = FIELD_LOOSE.match(ln)
        if m:
            found[m.group(1).lower()].append((i, m))
    for key, items in found.items():
        if len(items) != 1:
            continue                              # absent or doubled: a fact the body lacks or contradicts, left alone
        i, m = items[0]
        delim, val = m.group(2), m.group(3).strip()
        if key == "split":
            if delim is None or not val:
                continue
            doc.put(i, "Split: " + val)
            continue
        val = val.strip(" *_`").rstrip(".,;").strip()
        if key == "size":
            v = val.upper()
            if v in ready.SIZES:
                doc.put(i, "Size: " + v)
        else:
            hit = next((r for r in ready.RISKS if r.lower() == val.lower()), None)
            if hit:
                doc.put(i, "Risk: " + hit)


def _case_form(text):
    """-> the case text with a lint-clean `| test:` tail, or None when it cannot be made without guessing."""
    if ready.NAMED.search(text):
        return text
    if PIPE_TEST.search(text):
        m = TAIL_NAME.match(text)
        return (m.group(1) + m.group(2)) if m and ready.NAMED.search(m.group(1) + m.group(2)) else None
    ref = _test_ref(text)
    return text + " | test: " + ref if ref else None


def _bullet_field(ln):
    b = BULLET.match(ln)
    f = FIELD_LOOSE.match(b.group(1)) if b else None
    return bool(f and f.group(2))                  # a bulleted Size/Split/Risk line, not a case


def _fix_cases(doc, lo, hi):
    """lo..hi is the section body. Edits doc in place. Only the list block directly under the Test cases header (or, with no header, the first
    list block when EVERY line of it carries its own `| test:`) is touched; a block ends at a blank line or a non-list line."""
    head = next((i for i in range(lo, hi) if TEST_HEAD_LINT.match(doc.sq(i)) or TEST_HEAD_LOOSE.match(doc.sq(i))), None)
    if head is not None:
        if not TEST_HEAD_LINT.match(doc.sq(head)):
            doc.put(head, "Test cases:")
        start = head + 1
    else:
        start = next((i for i in range(lo, hi) if (NUMBERED.match(doc.sq(i)) or BULLET.match(doc.sq(i))) and not _bullet_field(doc.sq(i))), None)
        if start is None:
            return
    block = []                                     # (index, marker or None, text)
    for i in range(start, hi):
        ln = doc.sq(i)
        n = NUMBERED.match(ln)
        b = None if n else BULLET.match(ln)
        if not (n or b) or _bullet_field(ln):
            break
        block.append((i, n.group(1) if n else None, n.group(2) if n else b.group(1)))
    if head is None and not (block and all(PIPE_TEST.search(t) and _case_form(t) is not None for _, _, t in block)):
        return
    cand = []
    for i, marker, text in block:
        if marker is None and not PIPE_TEST.search(text):
            continue                               # a bullet with no `| test:` of its own is not a case
        new = _case_form(text)
        if new is None:
            if marker is None:
                continue
            new = text                             # numbered already, no name to give: stays as it is
        cand.append((i, marker, new))
    if not cand:
        return
    if head is None:
        doc.lines.insert(cand[0][0], "Test cases:" + ("\r" if doc.cr else ""))
        cand = [(i + 1, m, t) for i, m, t in cand]
    renumber = any(m is None for _, m, _ in cand)
    for k, (i, marker, new) in enumerate(cand, 1):
        doc.put(i, ("%d. " % k if renumber else (marker + " ")) + new)


def _fix_heading_and_section(doc):
    h = _find_heading(doc)
    if h is None:
        return
    if doc.sq(h) != HEADING:
        doc.put(h, HEADING)
    if h > 0 and doc.raw(h - 1).strip():
        doc.lines.insert(h, "\r" if doc.cr else "")
        h += 1
    end = _section_end(doc, h)
    if end < len(doc.lines) and TEST_HEAD_LOOSE.match(doc.sq(end)) and ready.HEAD.match(doc.raw(end)):
        doc.put(end, "Test cases:")             # a heading that cut the section short: the cases below belong to it
        end = _section_end(doc, end)
    if any(FENCE.match(doc.sq(i)) for i in range(h + 1, end)):
        return
    _fix_fields(doc, h + 1, end)
    _fix_cases(doc, h + 1, end)


def deterministic_fixer(ticket, body, reasons=None):
    """-> the body with its format repaired, or the body itself (the same object) when nothing can be repaired. Never raises."""
    if not isinstance(body, str) or len(body) > MAX_CHARS or body.count("\n") >= MAX_LINES:
        return body
    try:
        doc = _Doc(body)
        _fix_heading_and_section(doc)
        new = doc.out()
        return new if isinstance(new, str) else body
    except Exception:
        return body
