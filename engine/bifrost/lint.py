"""Item 2.1 LINT: the hash of the approved ticket body, the REVIEW APPROVE stamp, and what voids it.
Pure functions, standard library only, no I/O. The hashing and section code is copied from the stage-0 lint (gates/ticket_lint.py in the
old system) so both give the same `v<8 hex>`; tests/test_lint_2_1.py compares them on live ledger bodies.
What is HASHED: the numbered points, the words, the Definition of Done. Everything else (the header line, scope, source of truth,
guarded, open questions, review, ready, ask) is NOT hashed: editing it is HEADER_EDITED and never voids.
What voids, who signs and the blocked_by text come from rulesets/LINT.json through bifrost.rulesets, not from this file."""
import hashlib
import re

from . import rulesets
from .roles import check_signer

# section keys and the words that identify their heading (same list as the old lint)
SECTION_KEYS = [
    ("five", ("five items", "five-item")),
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
HASHED_SECTIONS = ("points", "words", "dod")
STAMP_RE = re.compile(r"REVIEW APPROVE\s+\S+\s+v([0-9a-fA-F]{6,40})")


def heading_key(line):
    """Return section key if the line is a heading of a known section, else None."""
    s = line.strip()
    m = re.match(r"^(#{1,6}\s*|\*\*|__)?\s*(\d+[.)]\s*)?\**_*([A-Za-z][A-Za-z /-]{1,40}?)\**_*\s*[:?]?\**\s*(?:[:(].*)?$", s)
    if not m:
        return None
    if not (m.group(1) or m.group(2)):
        # a bare line only counts if it is upper-case (e.g. "WORDS") or numbered
        if not re.match(r"^[A-Z /-]{3,40}[:?]?$", s):
            return None
    title = m.group(3).strip().lower()
    for key, names in SECTION_KEYS:
        for n in names:
            if title.startswith(n):
                return key
    return None


def _split_sections(body):
    """Return (dict key->text incl. heading, ordered list of (key, text))."""
    lines = body.replace("\r\n", "\n").split("\n")
    order, cur, buf = [], None, []
    for ln in lines:
        # inline form: "**Source of truth:** text"
        k = heading_key(ln)
        if k is None:
            m = re.match(r"^\s*\**\s*(source of truth|guarded[^:]*|scope in|scope out)\s*\**\s*:\s*\**\s*(.*)$", ln, re.I)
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
    return secs, order


# ---- AP rows: the old line format and the table format (22-11) ----
# line:   AP1 | what | value | widths | themes | source            or   AP1: free text
# table:  | AP1 | what | value | widths | themes | source | test |   (header "| # | What must be true | Exact value | ... |")
# A '|' inside a cell is written \| . Both forms give the same (n, cells, raw, header) so L1..L11 treat them alike.
AP_ROW = re.compile(r"^\|?\s*[*`_]*AP\s*(\d+)[*`_]*\s*[|:]")
UNESC_SPLIT = re.compile(r"(?<!\\)\|")
SEP_ROW = re.compile(r"^\|?[\s:|-]+\|?$")


def split_cells(s):
    """Split one AP row on unescaped '|', unescape '\\|', strip, drop trailing empty cells (a table row padded with empty columns equals the short line)."""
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


def parse_points(text):
    """Return list of (n, cells, raw line, header cells or None). cells[0] is the AP id cell (line form) or 'APn' (table form)."""
    pts, header = [], None
    for ln in text.split("\n"):
        s = ln.strip()
        if is_table_header(s):
            if not SEP_ROW.match(s):
                header = [c.strip().lower() for c in split_cells(s)]
            continue
        m = AP_ROW.match(s)
        if m:
            pts.append((int(m.group(1)), split_cells(s), s, header))
    return pts


def is_table_row(raw):
    return raw.strip().startswith("|")


def norm(text):
    return "\n".join(l.rstrip() for l in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip("\n")


def collapse(t):
    return re.sub(r"\s+", " ", t).strip()


def norm_points(text):
    """Normalised points: one line per AP ('AP<n> | cell | cell', whitespace collapsed, trailing empty cells dropped, line or table form alike),
    other prose lines of the section collapsed; heading, blank lines, table header and separator rows skipped."""
    out = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and heading_key(lines[0]) == "points":
        lines = lines[1:]
    for ln in lines:
        s = ln.strip()
        if not s or is_table_header(s):
            continue
        m = AP_ROW.match(s)
        if m:
            cells = split_cells(s)
            first = cells[0]
            rest = cells[1:]
            if first.upper().lstrip("*`_ ").startswith("AP") and not re.fullmatch(r"[*`_]*AP\s*\d+[*`_]*", first):
                # colon form: 'AP1: text' is one cell, the text after the colon is the first real cell
                rest = [re.sub(r"^[*`_]*AP\s*\d+[*`_]*\s*:\s*", "", first)] + rest
            out.append("AP%d | %s" % (int(m.group(1)), " | ".join(collapse(c).replace("|", "\\|") for c in rest)))
        else:
            out.append(collapse(s))
    return "\n".join(out)


def _tail(secs):
    t = "\n" + norm(secs.get("words", ""))
    if secs.get("dod") is not None:
        t += "\n" + norm(secs["dod"])
    return t


def _hash_secs(secs):
    """sha1 of the NORMALISED points (AP id + each cell, whitespace collapsed; line form and table form hash alike) + words + DoD.
    Re-formatting lines to a table, or whitespace edits, do not change it; any change of a cell, a point or the words does."""
    txt = "NORMALISED-POINTS-v1\n" + norm_points(secs.get("points", "")) + _tail(secs)
    return hashlib.sha1(txt.encode("utf-8")).hexdigest()


# ---- the public functions ----

def sections(body):
    """body text -> {section key: text incl. its heading}. Text before the first heading is in no section (the header)."""
    return _split_sections(body)[0]


def five_items_text(body):
    """The five-item section as lines: heading dropped, each line's whitespace collapsed, blank lines dropped. '' when there is none."""
    t = sections(body).get("five")
    if t is None:
        return ""
    lines = t.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(c for c in (collapse(l) for l in lines[1:]) if c)


def ready_hash(body):
    """`v<8 hex>` over ONLY the five-item section (P4). Text outside it (header, scope, source, review, stamps) never counts; whitespace does not."""
    return "v" + hashlib.sha1(("FIVE-ITEMS-v1\n" + five_items_text(body)).encode("utf-8")).hexdigest()[:8]


def _full_hash(body):
    return _hash_secs(sections(body))


def points_hash(body):
    """`v<8 hex>`: sha1 of the normalised points + words + DoD. Line form and table form hash alike; whitespace does not count."""
    return "v" + _full_hash(body)[:8]


def _matches(stamp, secs, migrations=()):
    """stamp (hex prefix) matches the current hash or a recorded migration (old8, new_hash) pair."""
    stamp = stamp.lower()
    n = _hash_secs(secs)
    if n.startswith(stamp):
        return True
    for old, new in migrations:
        if (old.startswith(stamp) or stamp.startswith(old)) and (n.startswith(new) or new.startswith(n[:len(new)])):
            return True
    return False


def parse_stamps(body, comments=()):
    """Every stamp hex in order: the body first, then the comments in the order given (as the old lint reads them)."""
    found = []
    for t in [body] + list(comments):
        found += [h.lower() for h in STAMP_RE.findall(t)]
    return found


def stamp_status(body, comments=(), migrations=()):
    """-> {'status': 'NONE'|'CURRENT'|'STALE', 'current_hash': 'v<8>', 'approval_hash': 'v<hex as stamped>' or '', 'order_problem': bool}
    The LAST stamp counts. order_problem is True when the last stamp is stale but an earlier one is current (the old lint's CURRENT-BUT-L8-ORDER);
    the status stays STALE then. migrations: optional (old8, new_hash) pairs, passed in by the caller (this module reads no file)."""
    secs = sections(body)
    cur = "v" + _hash_secs(secs)[:8]
    found = parse_stamps(body, comments)
    if not found:
        return {"status": "NONE", "current_hash": cur, "approval_hash": "", "order_problem": False}
    last = found[-1]
    if _matches(last, secs, migrations):
        return {"status": "CURRENT", "current_hash": cur, "approval_hash": "v" + last, "order_problem": False}
    earlier = any(_matches(f, secs, migrations) for f in found)
    return {"status": "STALE", "current_hash": cur, "approval_hash": "v" + last, "order_problem": earlier}


def _ruleset():
    return rulesets.load_all()["LINT"]


def _fill(text, old, new):
    # the ruleset text already writes the v: "v<old>"
    return text.replace("<old>", old.lstrip("v")).replace("<new>", new.lstrip("v"))


def _event(rs, kind, old="", new=""):
    v = rulesets.void_for(rs, kind)
    return {"event": kind, "voids": True, "to_stage": v["to_stage"], "notify": list(v["notify"]),
            "blocked_by": _fill(v["blocked_by"], old, new)}


def classify_edit(old_body, new_body, ruleset=None):
    """The event an edit is, by the ruleset: None (no change at all), HEADER_EDITED (only unhashed text changed: voids nothing),
    or BODY_EDITED (the hash changed: to_stage 0, notify, blocked_by 'body changed after stamp v<old> (now v<new>)')."""
    rs = ruleset or _ruleset()
    if old_body == new_body:
        return {"event": None, "voids": False}
    old, new = points_hash(old_body), points_hash(new_body)
    if old == new:
        names = {n["event"] for n in rs["not_voided_by"]}
        assert "HEADER_EDITED" in names, "LINT ruleset no longer lists HEADER_EDITED"
        return {"event": "HEADER_EDITED", "voids": False}
    return _event(rs, "BODY_EDITED", old, new)


def evaluate_gate(body, comments=(), signers=(), author=None, events=(), migrations=(), ruleset=None):
    """The LINT gate (stage 0 to 1). signers: list of {'role': ..., 'name': ...} who recorded their part: the role FDE for the REVIEW APPROVE,
    the role Product Manager for the Ready check. author: who wrote the body (the FDE signer must be someone else).
    events: other changes seen since the stamp, by ruleset name (SCOPE_CHANGE, POINT_MARKED_PROPOSAL, ...), each voids as the ruleset says.
    -> {'ok': bool, 'blocked_by': str ('' when ok), 'voided': [event dicts], 'problems': [str], 'status': stamp_status dict}"""
    rs = ruleset or _ruleset()
    st = stamp_status(body, comments, migrations)
    problems, voided = [], []
    for e in events:
        if rulesets.void_for(rs, e) is None:
            continue                                        # not on the voided_by list: never moves the ticket
        voided.append(_event(rs, e))
    if st["status"] == "NONE":
        problems.append("no REVIEW APPROVE stamp (hash now %s)" % st["current_hash"])
    elif st["status"] == "STALE":
        v = _event(rs, "BODY_EDITED", st["approval_hash"], st["current_hash"])
        voided.append(v)
        problems.append(v["blocked_by"])
    allowed = rs["signed_by_roles"]
    roles_seen = set()
    for s in signers:
        why = check_signer(allowed, s.get("role"))
        if why:
            problems.append(why)
        else:
            roles_seen.add(s["role"])
    for role in allowed:
        if role not in roles_seen:
            problems.append("missing %s: %s" % (role, "the Ready check is not recorded" if role == "Product Manager" else "no approval signed"))
    if "FDE" in roles_seen:
        names = [s.get("name") for s in signers if s.get("role") == "FDE"]
        if not author:
            problems.append("body author not given: cannot show the FDE signer is someone else")
        elif all(n == author for n in names):
            problems.append("the FDE signer is the body author")
    for v in voided:
        if v["blocked_by"] not in problems:
            problems.append(v["blocked_by"])
    ok = not problems and not voided
    return {"ok": ok, "blocked_by": "" if ok else "; ".join(problems), "voided": voided, "problems": problems, "status": st}
