"""Row 1913 (Bifrost G11): the builder assignment driver. Each sweep, a picked ticket whose KV row is at engine stage 1 and has no `builder` gets ONE builder from the builder list (the least loaded; ties in list order),
written once into the row field `builder`, then one notifier line to that builder. It starts no build session, moves no stage and never writes the row field `owner`.
Pure decisions, no clock, no KV read, no GitHub: the caller hands in the rows as read, the picked tickets (kv_pickup_plan.plan, `picked`), the builder list and the injected functions. SHADOW first (plan O8):
unless live is exactly True nothing is written and nothing is sent; the report then lists what would be assigned. A row, a builder list or a write that was not read or did not finish is NOT CHECKED, listed, never a pass.

assign(rows, picked, builders, live=False, write=None, notify=None, revs=None, done=()):
  rows {ticket: KV row dict} as read; picked [ticket]; builders [name]; revs {ticket: revision the row was read at}; done: tickets assigned by an earlier run (never assigned again).
  team(item) item {ticket, builder}: optional, called once after each good write (the board Team order, row 1959); a failure is NOT CHECKED.
  write(item) item {ticket, builder, rev}: the one guarded row write (called only when live is True). notify(item) item {ticket, builder, text}: the notifier line, called only after a good write.
  -> {"shadow", "writes", "assigned": [{ticket, builder}], "unchanged": [{ticket, builder?}], "skipped": [{ticket, why}], "not_checked": [{ticket, why}]}
Load (Q3): the rows at engine stages 1 to 4 whose `builder` is that name; the run's own assignments count; no cap."""
from . import kv_ledger

NC = "NOT CHECKED: "
LIMIT_INT = 10 ** 15


class DriverError(RuntimeError):
    pass


def line(ticket, builder):
    return "ticket %s assigned to builder %s: the row builder is set, no session was started" % (ticket, builder)


NAME_MAX = 32
_NAME_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


def name_ok(b):
    """Row 2194: a builder name is one short plain token (ASCII letters, digits . _ -; first character a letter or digit; at most NAME_MAX). It is written into a KV row and a board order, so a newline, a quote, ESC, a slash or a space never gets in."""
    return isinstance(b, str) and 0 < len(b) <= NAME_MAX and b[0].isalnum() and all(c in _NAME_OK for c in b)


def _names_checked(builders):
    """-> (names, why_not): the valid names (case-insensitive dedup, first spelling kept) and one text per entry that was dropped. Never echoes a raw value."""
    out, seen, bad = [], set(), []
    if isinstance(builders, (list, tuple)):
        for b in builders:
            if not isinstance(b, str):
                bad.append("a builder entry of type %s is not a name" % type(b).__name__)
                continue
            t = b.strip()
            if not t:
                continue
            if not name_ok(t):
                bad.append("a builder name is not a plain name (letters, digits . _ -, at most %d)" % NAME_MAX)
            elif t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return out, bad


def _names(builders):
    return _names_checked(builders)[0]


def _ticket(t):
    if isinstance(t, str) and t.strip():
        return t.strip()
    if isinstance(t, int) and not isinstance(t, bool) and 0 <= t < LIMIT_INT:
        return str(t)
    return None


def _set(row):
    """The row's builder when one is set (any non-blank value), else None."""
    v = row.get("builder")
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    return v


def _load(rows, names):
    load = {n: 0 for n in names}
    for r in rows.values():
        if not isinstance(r, dict):
            continue
        b = r.get("builder")
        if not isinstance(b, str) or b.strip() not in load:
            continue
        try:
            s = kv_ledger.row_engine_stage(r)[0]
        except Exception:
            continue
        if isinstance(s, int) and 1 <= s <= 4:
            load[b.strip()] += 1
    return load


def assign(rows, picked, builders, live=False, write=None, notify=None, revs=None, done=(), team=None):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "assigned": [], "unchanged": [], "skipped": [], "not_checked": []}

    def nc(t, why):
        rep["not_checked"].append({"ticket": t, "why": why})
    if not isinstance(picked, (list, tuple)):
        nc("?", NC + "the picked list was not read")
        return rep
    if not isinstance(rows, dict):
        nc("?", NC + "the KV rows were not read")
        return rep
    try:
        seen_done = {str(x) for x in done}
    except TypeError:
        seen_done = set()
    names, bad_names = _names_checked(builders)
    load = _load(rows, names)
    revs = revs if isinstance(revs, dict) else {}
    seen = set()
    for raw in picked:
        t = _ticket(raw)
        if t is None:
            nc("?", NC + "a picked entry of type %s is not a ticket id" % type(raw).__name__)
            continue
        if t in seen:
            continue
        seen.add(t)
        row = rows.get(t)
        if not isinstance(row, dict):
            nc(t, NC + "the KV row was not read")
            continue
        try:
            stage = kv_ledger.row_engine_stage(row, t)[0]
        except Exception as e:
            nc(t, NC + str(e).replace(NC, "")[:200])
            continue
        if stage is None:
            nc(t, NC + "the KV row has no stage")
            continue
        if stage != 1:
            rep["skipped"].append({"ticket": t, "why": "stage %s, not 1" % (stage,)})
            continue
        cur = _set(row)
        if cur is not None:
            if isinstance(cur, str) and cur.strip() in names:
                rep["unchanged"].append({"ticket": t, "builder": cur.strip()})
            else:
                rep["skipped"].append({"ticket": t, "why": "builder already set: %s" % (cur if isinstance(cur, str) else type(cur).__name__)})
            continue
        if t in seen_done:
            rep["unchanged"].append({"ticket": t})
            continue
        if not names:
            nc(t, NC + "no builder list, nothing is assigned")
            continue
        b = min(names, key=lambda n: load[n])           # min takes the first of equal loads: ties in list order
        item = {"ticket": t, "builder": b}
        if live is True:
            try:
                write({"ticket": t, "builder": b, "rev": revs.get(t)})
            except Exception as e:             # a write that did not finish is not an assignment: the next sweep takes the ticket again
                nc(t, NC + "the builder was not written: %s: %s" % (type(e).__name__, str(e)[:200]))
                continue
            rep["writes"] += 1
        load[b] += 1
        rep["assigned"].append(item)
        if live is True and callable(team):
            try:                                # row 1959: ONE board Team order per good write; a failed order never undoes the write
                team({"ticket": t, "builder": b})
            except Exception as e:
                nc(t, NC + "%s: team order failed: %s: %s" % (t, type(e).__name__, str(e)[:200]))
        if live is True:
            try:
                if not callable(notify):
                    raise DriverError("no notifier wired")
                notify({"ticket": t, "builder": b, "text": line(t, b)})
            except Exception as e:             # a failed line never undoes the write
                nc(t, NC + "%s: notify failed: %s: %s" % (t, type(e).__name__, str(e)[:200]))
    for why in sorted(set(bad_names)):      # row 2194: a dropped entry is listed, never swallowed (after the ticket lines, so a ticket's own reason stays first)
        nc("?", NC + why)
    return rep
