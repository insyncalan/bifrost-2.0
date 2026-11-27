"""P7-14, the epic gate: a split ticket is an EPIC (title 'Epic - <x Features> <original description>') plus sub-tickets. The epic goes to QA and to merge as a WHOLE.
Refused here (P7 = QA-entry and merge; the cut refusal is P8-18, engine/release/cut_snapshot.py, same --epics shape):
  - a SUB-TICKET (a row that is a part of an epic) entering QA or merging: 'sub-ticket of epic <id>: the epic goes as a whole'
  - an EPIC entering QA or merging while a part is not complete, has no ledger row, or there are no parts.
Input (LINK SOURCE OPEN: owner ruling needed): the same shape as `--epics FILE.json` of P8-18: [{"epic": <row id>, "parts": [{"row": <row id>}, ...]}]. A part's `merged` flag is NOT read:
its stage comes from the ledger. An epic is a row named as `epic` in that list, or a ticket whose title starts 'Epic' + optional blanks + '-' (any case: 'epic - x' and 'Epic-x' count, fail closed;
a title that does not say it, and is in no list, is no epic). COMPLETE_STAGES is the open ruling 'what is complete' (default: Merged 5, Released 6).
Moves gated: BUILD_EXIT_CHECKED result pass (T13, QA-entry), MERGE_QUEUED (T19) and MERGED from stage 4 (T26). A hand merge from 1-3 (T27) is a fact, always recorded, never refused."""
import re

COMPLETE_STAGES = (5, 6)
_EPIC_TITLE = re.compile(r"^\s*epic\s*-", re.I)


def _is_gated(kind, body, engine_state):
    return (kind == "BUILD_EXIT_CHECKED" and body.get("result") == "pass") or kind == "MERGE_QUEUED" or (kind == "MERGED" and engine_state in ("4", "4R"))


def refusal(ticket, title, kind, body, engine_state, epics, stage_of):
    """-> the refusal sentence, or None. epics: the list above (None/[] = none known)."""
    if not _is_gated(kind, body, engine_state):
        return None
    ticket = str(ticket)
    entries = [e for e in (epics or []) if isinstance(e, dict)]
    for e in entries:
        if any(isinstance(p, dict) and str(p.get("row")) == ticket for p in (e.get("parts") or [])):
            return "sub-ticket of epic %s: the epic goes as a whole" % str(e.get("epic"))[:40]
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
