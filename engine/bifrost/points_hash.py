"""Row 1884: the board review stamp hash, ported PURE from the tower board lint (~/wo/gates/ticket_lint.py as of 28-11, with the 23-11 rule that a bare numbered line is not a heading: SECTION_KEYS 29, heading_key 81, split_sections 102, AP_ROW 132, split_cells 137, is_table_header 150, norm 175, collapse 179, norm_points 183, _tail 208, points_hash 223; the cites move when that file changes).
points_hash(body) = sha1 of "NORMALISED-POINTS-v1\\n" + the normalised numbered points + "\\n" + the words section + (when a DoD section exists) "\\n" + the DoD section: the value a `REVIEW APPROVE <name> v<hex>` line carries (a prefix of it, 6-40 hex).
Serves row 1884 (clark-plan #1884) AP5 (restamp only after a clean re-lint, on the new body) and DoD-5: the hash a stamp carries is this one.
Not the ready_hash of the KV row (ready.five_items_hash, sha256 of the five-item section). The legacy raw-text hash and hash-migrations.tsv of the tower are NOT ported. tests pin this against the tower function and literal vectors; any change of the tower file must be copied here."""
import hashlib
import re

from .safe_line import Capped, prep, squeeze

SECTION_KEYS = [
    ("points", ("numbered points", "acceptance points")),
    ("dod", ("definition of done",)),
    ("words", ("words",)),
    ("scope", ("scope",)),
    ("source", ("source of truth",)),
    ("guarded", ("guarded",)),
    ("questions", ("open questions",)),
    ("review", ("review",)),
    ("ready", ("ready",)),
    ("ask", ("ask",)),
]
SOURCE_LINE = Capped(r"^\s*\**\s*(source of truth|guarded[^:]*|scope in|scope out)\s*\**\s*:\s*\**\s*(.*)$", re.I)
AP_ROW = re.compile(r"^\|?\s*[*`_]*AP\s*(\d+)[*`_]*\s*[|:]")
UNESC_SPLIT = re.compile(r"(?<!\\)\|")
SEP_ROW = re.compile(r"^\|?[\s:|-]+\|?$")


HEADING = re.compile(r"^(#{1,6}\s*|\*\*|__)?\s*(\d+[.)]\s*)?\**_*([A-Za-z][A-Za-z /-]{1,40}?)\**_*\s*[:?]?\**\s*(?:[:(].*)?$")


def heading_key(line):
    s = prep(line.strip())            # whitespace runs of 9+ become one space; over 2,000 characters after that: not a heading
    if s is None:
        return None
    m = HEADING.match(s)
    if not m:
        return None
    if m.group(2) and not m.group(1):
        return None      # a bare numbered line ("2. Words") is a list item, never a heading (tower fix 23-11)
    if not (m.group(1) or m.group(2)):
        if not re.match(r"^[A-Z /-]{3,40}[:?]?$", s):
            return None
    title = m.group(3).strip().lower()
    for key, names in SECTION_KEYS:
        for n in names:
            if title.startswith(n):
                return key
    return None


def split_sections(body):
    lines = body.replace("\r\n", "\n").split("\n")
    order, cur, buf = [], None, []
    for ln in lines:
        k = heading_key(ln)
        if k is None:
            m = SOURCE_LINE.match(prep(ln) or "")
            if m:
                name = m.group(1).lower()
                k = "source" if name.startswith("source") else "guarded" if name.startswith("guarded") else "scope"
        if k is not None:
            if cur is not None:
                order.append((cur, "\n".join(buf)))
            cur, buf = k, [ln]
        else:
            buf.append(ln)
    if cur is not None:
        order.append((cur, "\n".join(buf)))
    secs = {}
    for k, t in order:
        secs[k] = secs.get(k, "") + ("\n" if k in secs else "") + t
    return secs


def split_cells(s):
    s = s.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells = [c.replace("\\|", "|").strip() for c in UNESC_SPLIT.split(s)]
    while len(cells) > 1 and not cells[-1]:
        cells.pop()
    return cells


def is_table_header(s):
    return s.startswith("|") and not AP_ROW.match(s) and (
        SEP_ROW.match(s) is not None or re.search(r"(?i)\bAP\b|what must be true|exact value", s) is not None
        or re.match(r"^\|\s*#\s*\|", s) is not None)


def norm(text):
    return "\n".join(l.rstrip() for l in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip("\n")


def collapse(t):
    return re.sub(r"\s+", " ", t).strip()


def norm_points(text):
    out = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and heading_key(lines[0]) == "points":
        lines = lines[1:]
    for ln in lines:
        s = squeeze(ln.strip())          # the output collapses every whitespace run anyway: a long run costs the regexes below nothing
        if not s or is_table_header(s):
            continue
        m = AP_ROW.match(s)
        if m:
            cells = split_cells(s)
            first = cells[0]
            rest = cells[1:]
            if first.upper().lstrip("*`_ ").startswith("AP") and not re.fullmatch(r"[*`_]*AP\s*\d+[*`_]*", first):
                rest = [re.sub(r"^[*`_]*AP\s*\d+[*`_]*\s*:\s*", "", first)] + rest
            out.append("AP%d | %s" % (int(m.group(1)), " | ".join(collapse(c).replace("|", "\\|") for c in rest)))
        else:
            out.append(collapse(s))
    return "\n".join(out)


def points_hash(body):
    """40 hex: the tower points_hash of the body text."""
    secs = split_sections(body)
    t = "\n" + norm(secs.get("words", ""))
    if secs.get("dod") is not None:
        t += "\n" + norm(secs["dod"])
    return hashlib.sha1(("NORMALISED-POINTS-v1\n" + norm_points(secs.get("points", "")) + t).encode("utf-8")).hexdigest()
