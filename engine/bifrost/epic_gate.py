"""P7-14, the epic gate: a split ticket is an EPIC (title 'Epic - <x Features> <original description>') plus sub-tickets (parts). The epic goes to QA and to merge as ONE transition that carries all parts.
Owner rulings 28-11 00:16:
  - link source = the EPIC_SPLIT events of the ledger (epics_from_ledger below; the same shape as the P8-18 loader of PR 212, engine/release/cut_ready.py).
  - COMPLETE = every part at ledger stage 4 (built, read-approved, ready) or beyond (5 merged, 6 released); none lower. COMPLETE_STAGES = (4, 5, 6).
  - owner ruling 28-11 00:21: a part's OWN moves INTO stage 4 (T13 BUILD_EXIT_CHECKED pass, QA_PASSED T17: 'it is just built and read') are allowed; every step OUT of stage 4 is refused for a part alone (MERGE_QUEUED T19, the queue and merge request; OUT_OF_4_REFUSED) and the epic moves its parts onward as one transition.
  - for the EPIC the commands BUILD_EXIT_CHECKED pass (T13, QA entry) and MERGE_QUEUED are refused unless it is complete (a part has no ledger row, is below stage 4, or there are no parts). Moves that stay at or below stage 4 (QA_PASSED, MERGE_FAILED, REWORK_SUBMITTED, HEAD_CHANGED ...) are never gated.
  - a merge that ALREADY HAPPENED (MERGED, T26/T27) is a FACT: recorded, never refused; epic_violations(db, epics) turns it into 'violation: ...' lines (read by ledger_check.selfcheck, the A4 report).
Input: [{"epic": <row id>, "parts": [{"row": <row id>}, ...]}] (the --epics shape of P8-18). A part's `merged` flag is not read: its stage comes from the ledger.
An epic is a row named as `epic` in that list, or a ticket whose title starts 'Epic' + optional blanks + '-' (any case, fail closed).
The cut refusal is P8-18 (engine/release/cut_snapshot.py)."""
import json
import pathlib
import re
import sqlite3

COMPLETE_STAGES = (4, 5, 6)
OUT_OF_4_REFUSED = ("MERGE_QUEUED",)      # T19, the only command row from stage 4 that goes onward; MERGED (T26/T27) is a fact, never refused
_EPIC_TITLE = re.compile(r"^\s*epic\s*-", re.I)


def _is_qa_entry(kind, body):
    return kind == "BUILD_EXIT_CHECKED" and body.get("result") == "pass"      # T13, stage 2 -> 3: INTO stage 4 for a part


def refusal(ticket, title, kind, body, engine_state, epics, stage_of):
    """-> the refusal sentence, or None. epics: the list above (None/[] = none known)."""
    ticket = str(ticket)
    entries = [e for e in (epics or []) if isinstance(e, dict)]
    for e in entries:
        if any(isinstance(p, dict) and str(p.get("row")) == ticket for p in (e.get("parts") or [])):
            if kind in OUT_OF_4_REFUSED:
                return "sub-ticket of epic %s: the epic goes as a whole" % str(e.get("epic"))[:40]
            return None      # a part's own moves into stage 4 (T13, QA_PASSED) and inside it are allowed (owner 28-11 00:21)
    if not (_is_qa_entry(kind, body) or kind in OUT_OF_4_REFUSED):
        return None
    mine = [e for e in entries if str(e.get("epic")) == ticket]
    if not mine and not (isinstance(title, str) and _EPIC_TITLE.match(title)):
        return None
    parts = [str(p.get("row")) for e in mine for p in (e.get("parts") or []) if isinstance(p, dict)]
    if not parts:
        return "epic has no sub-tickets, not complete"
    missing = [r for r in parts if stage_of(r) is None]
    if missing:
        return "epic not complete: sub-ticket row not in the ledger: %s" % ", ".join(m[:40] for m in missing)
    open_ = [r for r in parts if stage_of(r) not in COMPLETE_STAGES]
    if open_:
        return "epic not complete: open sub-tickets: %s" % ", ".join(o[:40] for o in open_)
    return None


def epics_from_ledger(db, merged_rows=()):
    """[{epic, title, parts: [{row, merged}]}] from the EPIC_SPLIT events of a ledger (the last event of an epic is its whole list of parts). Read only.
    replace by the #212 loader after #212 merges (owner ruling: no second parser): the same input and output as cut_ready.epics_from_ledger."""
    con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT body FROM event_log WHERE kind = ? ORDER BY rowid", ("EPIC_SPLIT",)).fetchall()
    finally:
        con.close()
    last = {}
    for (body,) in rows:
        b = json.loads(body)
        last[str(b.get("epic"))] = b
    merged = {str(r) for r in merged_rows}
    return [{"epic": k, "title": b.get("title"), "parts": [{"row": str(r), "merged": str(r) in merged} for r in (b.get("parts") if isinstance(b.get("parts"), list) else [])]}
            for k, b in last.items()]


def epic_violations(db, epics):
    """db: a ledger path or an open sqlite connection; -> the 'violation: ...' lines (read only). A merge is never refused (a fact); these lines are its flag.
      - a part has a MERGED event and its epic has no MERGED event before it: 'violation: part <row> of epic <id> merged alone'
      - an epic has a MERGED event and a part was below stage 4 (or had no event) just before it: 'violation: epic <id> merged with part <row> below stage 4'
    The stage of a row at a time = the stage of its last event_log row before that time."""
    own = not hasattr(db, "execute")
    con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + "?mode=ro", uri=True) if own else db
    try:
        events = [(r[0], str(r[1]), r[2], r[3]) for r in con.execute("SELECT id, ticket, kind, stage FROM event_log ORDER BY id")]
    finally:
        if own:
            con.close()
    entries = [e for e in (epics or []) if isinstance(e, dict)]
    out = []
    for e in entries:
        eid = str(e.get("epic"))
        parts = [str(p.get("row")) for p in (e.get("parts") or []) if isinstance(p, dict)]
        epic_merged = [i for i, t, k, _ in events if t == eid and k == "MERGED"]
        for p in parts:
            if any(t == p and k == "MERGED" and not any(m < i for m in epic_merged) for i, t, k, _ in events):
                out.append("violation: part %s of epic %s merged alone" % (p[:40], eid[:40]))
        if epic_merged:
            first = epic_merged[0]
            for p in parts:
                before = [s for i, t, _, s in events if t == p and i < first and s is not None]
                if not before or before[-1] not in COMPLETE_STAGES:
                    out.append("violation: epic %s merged with part %s below stage 4" % (eid[:40], p[:40]))
    return out
