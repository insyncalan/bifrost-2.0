"""byeye_run (row 2010, N7c): the by-eye runner seam, PURE except the injected readers (numstat, load, merge_base). No clock, no network, no ledger, no write, no model call, no GitHub call.

orders(rows, facts, gh_dir, numstat, load, merge_base) -> (orders, not_checked, notes)
  One order per ticket at engine stage 3 whose qa_feed.need_of says by_eye true AND whose PR facts of the row's head give no by-eye ok through byeye.oks_of. A ticket that needs no by-eye, or already has an ok on this head, has no order;
  a ticket whose need, facts file, PR author or row owner cannot be read has none either and gets a "NOT CHECKED: ticket <t>: ..." line. notes = the REFUSED/skipped notes of byeye.oks_of (a comment that must not count), reported only.
  An order is {ticket, pr, head, head8, widths: [1400, 900], not_readers: [the PR author, the row owner], line_form}.
take(order, answer, now) -> {"kind": "line" | "refused" | "no_ok" | "not_checked", "line": text or None, "msg": text}
  answer = {reader, ok, note} from the injected runner. ok must be exactly True and reader a text; the line `BYEYE <pr> <head8> OK (<reader>, widths 1400 900)` is built and sent through byeye.oks_of as a synthetic comment
  (the same rules as a posted comment: never the author, the owner, a relay/bot login, a look-alike, a word for nobody, a name not login-shaped or in two scripts). ok false is "no_ok" (no line, the note is reported).
LIMIT: a reader's word is a claim, never a pass: that a fresh reader looked at widths 1400 and 900 is the reader's word (byeye.py), not checked here; only the name is checked."""
from . import byeye, kv_ledger, qa_feed

WIDTHS = [1400, 900]
LINE = "BYEYE %s %s OK (%s, widths 1400 900)"
NC = "NOT CHECKED: ticket %s: "
MAX_READER = 200
MAX_NOTE = 300


def _text(x, n):
    return str(x)[:n]


def orders(rows, facts, gh_dir, numstat, load, merge_base):
    out, nc, notes = [], [], []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        try:
            stage = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", "", 1))
            continue
        if stage != 3:
            continue
        f = facts.get(t) if isinstance(facts, dict) else None
        if not isinstance(f, dict):
            nc.append((NC % t) + "no facts for the ticket")
            continue
        try:
            need, head = qa_feed.need_of(t, r, f, numstat, merge_base)
            if not need["by_eye"]:
                continue
            inner = qa_feed.inner_of(t, r, head, gh_dir, load)
        except qa_feed.Cannot as e:
            nc.append((NC % t) + str(e))
            continue
        owner, author, pr = r.get("owner"), inner.get("pr_author"), inner.get("pr")
        if not isinstance(owner, str) or not owner.strip():
            nc.append((NC % t) + "the row has no owner: the reader cannot be compared with it")
            continue
        if not isinstance(author, str) or not author.strip() or author == "not checked":
            nc.append((NC % t) + "the PR author is not readable: the reader cannot be compared with it")
            continue
        if isinstance(pr, bool) or not isinstance(pr, int):
            nc.append((NC % t) + "the facts have no PR number")
            continue
        oks, ns = byeye.oks_of(t, inner, owner=owner)
        bad = [n for n in ns if "NOT CHECKED" in n]
        if bad:
            nc += [(NC % t) + n.split("NOT CHECKED: ", 1)[1] for n in bad]
            continue
        notes += ns
        if oks:
            continue
        out.append({"ticket": t, "pr": pr, "head": head, "head8": head[:8], "widths": list(WIDTHS), "not_readers": [author, owner], "line_form": LINE % (pr, head[:8], "<Name>")})
    return out, nc, notes


def take(order, answer, now):
    def res(kind, msg, line=None):
        return {"kind": kind, "line": line, "msg": msg}

    if not isinstance(answer, dict):
        return res("not_checked", "the answer is not an object")
    ok, reader = answer.get("ok"), answer.get("reader")
    if ok is False:
        return res("no_ok", "no by-eye ok: %s" % _text(answer.get("note", ""), MAX_NOTE))
    if ok is not True:
        return res("not_checked", "the answer's ok is neither true nor false")
    if not isinstance(reader, str) or not reader.strip():
        return res("not_checked", "the answer has no reader name")
    if len(reader) > MAX_READER:
        return res("not_checked", "the reader name is over %d characters" % MAX_READER)
    line = LINE % (order["pr"], order["head8"], reader)
    author, owner = order["not_readers"]
    fake = {"ticket": order["ticket"], "pr": order["pr"], "head8": order["head8"], "pr_author": author, "byeyes": [{"id": 1, "body": line, "created_at": now}], "not_checked": []}
    oks, ns = byeye.oks_of(order["ticket"], fake, owner=owner)
    if len(oks) == 1:
        p = byeye.parse_byeye_line(LINE % (order["pr"], order["head8"], oks[0]["reader"]))
        if p is not None and p["pr"] == str(order["pr"]) and p["sha8"] == order["head8"] and p["by"] == oks[0]["reader"]:
            return res("line", "ok", LINE % (order["pr"], order["head8"], oks[0]["reader"]))
    why = "; ".join(n.split("REFUSED: ", 1)[1] if "REFUSED: " in n else n for n in ns) or "the name is not a readable BYEYE line"
    return res("refused", _text(why, MAX_NOTE))
