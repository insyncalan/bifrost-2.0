"""The Ready lint (Stage 0 Backlog -> 1 Ready for Build): pure, no I/O, no model. Same body, same result.
The five items live in one section headed `## Five items`: Size S|M|L; Split (an L needs a note, no "part" sections);
Test cases 5 to 10, each `<statement> | test: <name>`; Risk from RISKS. Only that section is hashed, so the caller can lock it.
Failing items go to a ticket comment, never into the body."""
import hashlib
import re
import unicodedata

from .linear_re import Numbered

SIZES = ("S", "M", "L")
RISKS = ("visible UI", "data", "security", "none")
MIN_CASES, MAX_CASES = 5, 10
NO_SPLIT = ("", "n/a", "na", "none", "-", "one piece")
HEAD = re.compile(r"^#{1,6}\s")
FIELD = re.compile(r"^\s*(?:[-*]\s*)?[*_]*(size|split|risk)[*_]*\s*:\s*[*_]*\s*(.*?)\s*$", re.I)
PART = re.compile(r"^\s*(?:#{1,6}\s*|\*\*\s*)part\b", re.I)
CASE = Numbered(r"^\s*\d+[.)]\s+(.*\S)\s*$", True, True)
HOLD_TEXT = "HOLD_TEXT"
FILES_UNREADABLE, DEPENDS_UNREADABLE = "FILES_UNREADABLE", "DEPENDS_UNREADABLE"      # row 2370: the pickup readers refuse the body, so it is not ready
FILES_FIX = "write the Files line as paths only"
DEPENDS_FIX = "start the dependency line with the words and the number"
HOLD_WORDS = re.compile(r"\b(?:on\s+hold|hold\s+until|blocked\s+until|no\s+build)\b", re.I)
NAMED = re.compile(r"\|\s*test\s*:\s*[\w./:#\[\]-]+\s*$", re.I)


_INVISIBLE = dict.fromkeys(map(ord, "\u200b\ufeff"))      # row 2182: removed before the section is read
_BREAKS = {0x2028: "\n", 0x85: "\n"}      # row 2182: read as newlines


def normalise(body):
    """Row 2182: U+200B and U+FEFF removed first, then NFC, U+2028 and U+0085 read as newlines. The same text in any Unicode form gives the same result."""
    return unicodedata.normalize("NFC", body.translate({**_INVISIBLE, **_BREAKS}))


def section_lines(body):
    """The lines of the five-item section (heading dropped, whitespace collapsed, blanks dropped), or None when there is none."""
    out, on = [], False
    for ln in normalise(body).replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s+five items\s*$", ln, re.I):
            on = True
        elif on and HEAD.match(ln) and not PART.match(ln):
            break
        elif on and ln.strip():
            out.append(" ".join(ln.split()))
    return out if on else None


def hash_or_reason(body):
    """Row 2182: (hash, None), or (None, reason). Reasons: "NOT CHECKED: the body is not text" (None, bytes, any non-str), "NOT CHECKED: the body holds a lone surrogate", "no five items section". Never raises."""
    if not isinstance(body, str):
        return None, "NOT CHECKED: the body is not text (%s)" % type(body).__name__
    try:
        lines = section_lines(body)
        data = None if lines is None else "\n".join(lines).encode()
    except UnicodeEncodeError:
        return None, "NOT CHECKED: the body holds a lone surrogate"
    if data is None:
        return None, "no five items section"
    return hashlib.sha256(data).hexdigest(), None


def five_items_hash(body):
    """sha256 of the five-item section only (None without one): text outside it never counts, whitespace does not. Taken after normalise (row 2182). A body that is not text or holds a lone surrogate gives None (the reason: hash_or_reason), never a traceback."""
    return hash_or_reason(body)[0]


def ready_passed_event(body, **more):
    """The READY_CHECK_PASSED event of a body that passed the Ready check: it records the five-item hash (design l.42), the same body_hash key TICKET_CREATED and BODY_CHANGED carry."""
    return {"type": "READY_CHECK_PASSED", "body_hash": five_items_hash(body), **more}


def entry_reads(body):
    """Row 2370. [(code, text)] for each of the two pickup readers (entry_facts.files_status, depends_status) that refuses the body: FILES_UNREADABLE, DEPENDS_UNREADABLE. The text is the reader's own words and the one fix.
    Nothing is loosened: the readers stay fail-closed (a path hidden in prose would hide a file clash); the body is what gets fixed, before it reaches stage 1. Imported here, not at the top: entry_facts imports this module."""
    from . import entry_facts as ef
    out = []
    for code, (_found, why), fix in ((FILES_UNREADABLE, ef.files_status(body), FILES_FIX), (DEPENDS_UNREADABLE, ef.depends_status(body), DEPENDS_FIX)):
        if why:
            out.append((code, "%s; fix: %s" % (why.replace(ef.NC, "", 1), fix)))
    return out


def ready_lint(body):
    """-> (ok, case_count, failing_codes): NO_SECTION, SIZE, PART_SECTION, SPLIT_L, CASES_COUNT, CASE_TEST, RISK, HOLD_TEXT (hold words in the five items: on hold, hold until, blocked until, no build),
    FILES_UNREADABLE and DEPENDS_UNREADABLE (row 2370: a Files or Depends on line the pickup readers refuse; entry_reads gives the text and the fix)."""
    lines = section_lines(body)
    if lines is None:
        return False, 0, ["NO_SECTION"]
    f = {"size": [], "split": [], "risk": []}
    for ln in lines:
        m = FIELD.match(ln)
        if m:
            f[m.group(1).lower()].append(m.group(2).strip(" *_"))
    codes = []
    size = f["size"][0] if len(f["size"]) == 1 else None
    if size not in SIZES:
        codes.append("SIZE")
    if any(PART.match(ln) for ln in lines):
        codes.append("PART_SECTION")
    if size == "L" and (len(f["split"]) != 1 or f["split"][0].lower() in NO_SPLIT):
        codes.append("SPLIT_L")
    start = next((i for i, ln in enumerate(lines) if re.match(r"^[#*_\s]*test cases", ln, re.I)), len(lines))
    cases = [m.group(1) for m in map(CASE.match, lines[start:]) if m]
    if not MIN_CASES <= len(cases) <= MAX_CASES:
        codes.append("CASES_COUNT")
    if not all(NAMED.search(c) for c in cases):
        codes.append("CASE_TEST")
    if len(f["risk"]) != 1 or f["risk"][0].lower() not in [r.lower() for r in RISKS]:
        codes.append("RISK")
    if any(HOLD_WORDS.search(ln) for ln in lines):
        codes.append(HOLD_TEXT)
    codes.extend(c for c, _t in entry_reads(body))
    return not codes, len(cases), codes
