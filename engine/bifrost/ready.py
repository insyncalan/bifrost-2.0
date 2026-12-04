"""The Ready lint (Stage 0 Backlog -> 1 Ready for Build): pure, no I/O, no model. Same body, same result.
The five items live in one section headed `## Five items`: Size S|M|L; Split (an L needs a note, no "part" sections);
Test cases 5 to 10, each `<statement> | test: <name>`; Risk from RISKS. Only that section is hashed, so the caller can lock it.
Failing items go to a ticket comment, never into the body."""
import hashlib
import re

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
HOLD_WORDS = re.compile(r"\b(?:on\s+hold|hold\s+until|blocked\s+until|no\s+build)\b", re.I)
NAMED = re.compile(r"\|\s*test\s*:\s*[\w./:#\[\]-]+\s*$", re.I)


def section_lines(body):
    """The lines of the five-item section (heading dropped, whitespace collapsed, blanks dropped), or None when there is none."""
    out, on = [], False
    for ln in body.replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s+five items\s*$", ln, re.I):
            on = True
        elif on and HEAD.match(ln) and not PART.match(ln):
            break
        elif on and ln.strip():
            out.append(" ".join(ln.split()))
    return out if on else None


def five_items_hash(body):
    """sha256 of the five-item section only (None without one): text outside it never counts, whitespace does not."""
    lines = section_lines(body)
    return None if lines is None else hashlib.sha256("\n".join(lines).encode()).hexdigest()


def ready_passed_event(body, **more):
    """The READY_CHECK_PASSED event of a body that passed the Ready check: it records the five-item hash (design l.42), the same body_hash key TICKET_CREATED and BODY_CHANGED carry."""
    return {"type": "READY_CHECK_PASSED", "body_hash": five_items_hash(body), **more}


def ready_lint(body):
    """-> (ok, case_count, failing_codes): NO_SECTION, SIZE, PART_SECTION, SPLIT_L, CASES_COUNT, CASE_TEST, RISK, HOLD_TEXT (hold words in the five items: on hold, hold until, blocked until, no build)."""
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
    return not codes, len(cases), codes
