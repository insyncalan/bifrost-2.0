"""P3 (row 1817, plan C7e): the read and by-eye result lines of a QA run, made from the reader's record on the exact head. Pure, shadow first (plan O8): nothing is written unless live is exactly True.

  read_line(ticket, head, reads, author)    -> {"line": a check line or None, "listed": [records left out and why]}
  by_eye_line(ticket, head, oks, author)    -> the same for the by-eye check
  drive_reads(tickets, facts_of, live=False, write=None) -> {"shadow", "items", "writes", "not_checked"}

A READ record is {sha8, verdict (APPROVE|CHANGES), reader, id, ts} (the data queue_label.should_label takes); a by-eye record is {sha8, reader, id, ts}. The line is
{check, ticket, head, result, run_id, finished_at} as ledger.py's QA_CHECK_RESULT takes it: run_id is the id of the record that decided, finished_at its time in whole seconds.
The reader's rule is should_label's: an APPROVE on the exact head (sha8 of head) by a reader other than the author, with no later CHANGES on that head, is a pass. A CHANGES after the
last such APPROVE (or with none) is a fail. Only the author's own APPROVE is "not checked", never a pass. No record on the head: no line. Records of another head are ignored; a record on
the head with no id, no time in whole seconds above 0, no reader or an unknown verdict is listed and not counted. Records are ordered by ts (a tie keeps the order given).
A head that is no full sha, an author that is missing, empty or not text, or records that are not a list (None) raise ValueError "not checked": never a pass, never "no line" (drive_reads lists it as not checked). [] is a read with no record: no line.
drive_reads: facts_of(ticket) -> {"head", "need", "reads", "oks", "author"} or None (not read: "not checked", no line). A line is made only for a check the ticket needs (need["read"] / need["by_eye"] is True).
A line is written (write(ticket, lines)) only live; live with no writer is refused (DriverError); a write that raises is listed in not_checked and the other tickets are still written.
LIMIT: qa_results.take_in stays closed to read and by_eye lines (Romanoff 30-11): the lines reach the ledger as Dum-E, from this module's caller. How the READ comments reach the engine as records
is the caller's. Whether a guarded path needs a second reader is the caller's gate, not this module's."""
import re

NC = "not checked"
_SHA = re.compile(r"[0-9a-f]{40}\Z")


class DriverError(RuntimeError):
    pass


def same_name(reader, owner):
    """True when the owner's name is a whole word of the reader's name, case-insensitive ("parker" is "Parker", "Parkerson" is not)."""
    return isinstance(reader, str) and isinstance(owner, str) and bool(owner.strip()) and re.search(r"(?<!\w)" + re.escape(owner.strip()) + r"(?!\w)", reader, re.I) is not None


def _whole(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _good(r, verdicts):
    """-> None when the record can be counted, else why not."""
    if not (isinstance(r.get("id"), str) and r["id"].strip() or _whole(r.get("id"))):
        return "no id"
    if not _whole(r.get("ts")) or r["ts"] <= 0:
        return "no time in whole seconds above 0"
    if (not isinstance(r.get("reader"), str) or not r["reader"].strip()) and r.get("verdict") != "CHANGES":      # a nameless CHANGES still fails (the safe side)
        return "no name in the READ line: not checked, never a pass"
    if verdicts and r.get("verdict") not in verdicts:
        return "verdict is not APPROVE or CHANGES"
    return None


def _split(head, records, verdicts, author):
    if not isinstance(head, str) or not _SHA.match(head):
        raise ValueError("not checked: head is not a full sha")
    if not isinstance(author, str) or not author.strip():
        raise ValueError("not checked: the author is missing, so no reader can be told from the author")      # never every reader "other"
    if not isinstance(records, list):
        raise ValueError("not checked: the records were not read (None is not an empty list)")
    good, listed = [], []
    for r in records:
        if not isinstance(r, dict) or r.get("sha8") != head[:8] or ("head" in r and r["head"] != head):
            continue                                                  # another head (row 2049: a record that names a full head counts only on it), or not a record: ignored
        why = _good(r, verdicts)
        if why:
            listed.append({"id": r.get("id"), "reader": r.get("reader"), "why": why})
        else:
            good.append(r)
    good.sort(key=lambda r: r["ts"])                                  # stable: a tie keeps the order given
    return good, listed


def _line(check, ticket, head, result, rec):
    return {"check": check, "ticket": str(ticket), "head": head, "result": result, "run_id": rec["id"], "finished_at": rec["ts"]}


def read_line(ticket, head, reads, author):
    good, listed = _split(head, reads, ("APPROVE", "CHANGES"), author)
    approve = [i for i, r in enumerate(good) if r["verdict"] == "APPROVE" and not same_name(r["reader"], author)]
    changes = [i for i, r in enumerate(good) if r["verdict"] == "CHANGES"]
    if approve and (not changes or changes[-1] < approve[-1]):
        line = _line("read", ticket, head, "pass", good[approve[-1]])
    elif changes:
        line = _line("read", ticket, head, "fail", good[changes[-1]])
    elif good:
        line = _line("read", ticket, head, NC, good[-1])              # only the owner's own APPROVE
    else:
        line = None
    why = ""
    if line and line["result"] == NC:
        why = "only the owner's own APPROVE (the reader's name equals the owner): not a non-author read"
    elif line is None and any(x["why"].startswith("no name") for x in listed):
        why = "no name in the READ line: not checked"
    return {"line": line, "listed": listed, "reason": why}


def by_eye_line(ticket, head, oks, author):
    good, listed = _split(head, oks, None, author)
    other = [r for r in good if not same_name(r["reader"], author)]
    if other:
        line = _line("by_eye", ticket, head, "pass", other[-1])
    elif good:
        line = _line("by_eye", ticket, head, NC, good[-1])            # only the author's own OK
    else:
        line = None
    return {"line": line, "listed": listed}


def drive_reads(tickets, facts_of, live=False, write=None):
    live = live is True
    if live and not callable(write):
        raise DriverError("live needs a writer: write(ticket, lines)")
    rep = {"shadow": not live, "items": [], "writes": [], "not_checked": []}

    def nc(t, why):
        rep["items"].append({"ticket": t, "result": NC, "lines": [], "listed": [], "why": why})
        rep["not_checked"].append({"ticket": t, "why": why})
    for t in tickets:
        try:
            f = facts_of(t)
        except Exception as e:
            nc(t, "facts not read: %s" % str(e)[:80])
            continue
        if not isinstance(f, dict) or not isinstance(f.get("head"), str) or not isinstance(f.get("need"), dict):
            nc(t, "no head or no need was read")
            continue
        lines, listed = [], []
        try:
            if f["need"].get("read") is True:
                r = read_line(t, f["head"], f.get("reads"), f.get("author"))
                lines += [r["line"]] if r["line"] else []
                listed += r["listed"]
            if f["need"].get("by_eye") is True:
                r = by_eye_line(t, f["head"], f.get("oks"), f.get("author"))
                lines += [r["line"]] if r["line"] else []
                listed += r["listed"]
        except ValueError as e:
            nc(t, str(e)[:120])
            continue
        rep["items"].append({"ticket": t, "result": "lines" if lines else "none", "lines": lines, "listed": listed, "why": ""})
        if live and lines:
            try:
                write(t, lines)
                rep["writes"].append(t)
            except Exception as e:
                rep["not_checked"].append({"ticket": t, "why": "write failed: %s" % str(e)[:80]})
    return rep
