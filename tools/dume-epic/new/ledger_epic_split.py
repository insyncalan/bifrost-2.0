#!/usr/bin/env python3
"""ledger_epic_split.py: the ledger op `ledger.epic_split` (clark-plan row 1726).
Whenever a ticket is split (also Stage 0 batches), Dum-E records ONE EPIC_SPLIT event on the epic's ledger row:
  epic  = the row number (the request target)
  title = 'Epic - N Features <original description>'   (N = how many sub-tickets; the op checks the form)
  parts = the sub-ticket numbers (list of at least 2 positive whole numbers, no duplicates, the epic itself is not one of them)
Stored in the row as d['epic_split'] = {event, epic, title, parts, by, ts} plus the usual fix_log entry (cmd epic_split).
Same envelope and refusal style as release/own/correct: pure plan, compare-and-set by ledger_cmds.run, dry run unless --apply.
A second identical call is refused with 'already' (the consumer records that as noop). A different split on a row that has one is refused, never overwritten.
The same check() is used by the queue validator and by the plan, so both refuse the same things. No GitHub call."""
import re
EVENT = "EPIC_SPLIT"
FIELDS = ("title", "parts")   # the only payload fields the op takes
TITLE_RE = re.compile(r"Epic - ([1-9][0-9]*) Features (\S(?:.*\S)?)")
class Bad(ValueError): pass
def _num(x): return isinstance(x, int) and not isinstance(x, bool) and x > 0
def check(epic, title, parts):
    """raises Bad (message = the refusal text); returns (epic int, title, parts list)."""
    if not (_num(epic) or (isinstance(epic, str) and epic.isdigit() and int(epic) > 0)): raise Bad("epic number must be a positive whole number")
    epic = int(epic)
    if not isinstance(title, str) or not title.strip(): raise Bad("title is required: 'Epic - N Features <original description>'")
    if len(title) > 256 or re.search(r"[\x00-\x1f]", title): raise Bad("title must be one line, max 256 characters")
    m = TITLE_RE.fullmatch(title)
    if not m: raise Bad("title must have the form 'Epic - N Features <original description>' (N a whole number from 2, one space between the words, a description after Features)")
    if not isinstance(parts, list) or not parts: raise Bad("parts must be a non-empty list of sub-ticket numbers")
    if not all(_num(x) for x in parts): raise Bad("parts must be positive whole numbers")
    if len(set(parts)) != len(parts): raise Bad("parts must not contain a number twice")
    if epic in parts: raise Bad("the epic number %d must not be one of its parts" % epic)
    if len(parts) < 2: raise Bad("an epic needs at least 2 sub-tickets, parts has %d" % len(parts))
    if int(m.group(1)) != len(parts): raise Bad("title says %s Features but parts has %d numbers" % (m.group(1), len(parts)))
    return epic, title, list(parts)
def check_payload(epic, p):
    """queue validation: payload must be exactly {title, parts}; unknown fields refused."""
    bad = sorted(k for k in p if k not in FIELDS)
    if bad: raise Bad("unknown payload fields %s (allowed: %s)" % (bad, ", ".join(FIELDS)))
    return check(epic, p.get("title"), p.get("parts"))
def parse_args(a):
    """ledger_cmds-style argv (after the command): ROW --by NAME --title T --parts 3,4,5 [--apply]. -> (by, title, parts) ; raises Bad."""
    o, i = {}, 0
    while i < len(a):
        if a[i] in ("--by", "--title", "--parts"):
            if i + 1 >= len(a): raise Bad("%s needs a value" % a[i])
            o[a[i][2:]] = a[i + 1]; i += 2
        else: i += 1
    for k in ("by", "title", "parts"):
        if not (o.get(k) or "").strip(): raise Bad("--%s is required" % k)
    toks = o["parts"].split(",")
    if not all(t.isdigit() for t in toks): raise Bad("--parts must be sub-ticket numbers separated by commas")
    return o["by"], o["title"], [int(t) for t in toks]
def plan(a, d, now, finish):
    """pure, like ledger_cmds.plan: -> (new row, old, new, reason, by). d = the row as read now; never mutated. Raises ledger_cmds.Refused via the caller's wrapper."""
    import json
    d = json.loads(json.dumps(d))
    try:
        by, title, parts = parse_args(a); epic, title, parts = check(d["row"], title, parts)
    except Bad as e: raise ValueError(str(e))
    have = d.get("epic_split")
    if have:
        if have.get("title") == title and have.get("parts") == parts: raise ValueError("row %d already has this epic split (%s)" % (epic, title))
        raise ValueError("row %d has an epic split recorded (%s): a different one is not written over it" % (epic, have.get("title")))
    ev = dict(event=EVENT, epic=epic, title=title, parts=parts, by=by, ts=now)
    d["epic_split"] = ev
    return finish("epic_split", d, dict(epic_split=None), dict(epic_split=ev), dict(by=by, reason="split into %d parts" % len(parts)), now)
