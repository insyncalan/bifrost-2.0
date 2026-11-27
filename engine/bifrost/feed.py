"""P9b A1: the event feed. The shadow ledger was seeded once (bifrost.seed) and then frozen, so every later change in the live (Keeper) ledger counted as drift. Each hour this
turns the Keeper's rows (the `ledger.py list --json` rows: the Keeper exposes rows only, no event log, no sequence number) into the same SEEDED_FROM_OLD_LEDGER event the seed writes,
puts it in the inbox (dume take_in) and replays it (dume replay): the P9a path. seed.plan decides what changed (stage, release, title, owner, hold, pr against the shadow); a row that
matches adds nothing. The event id is the ticket, the content and the ticket's last shadow seq, so a retry or a second hour queues nothing twice and a row that goes back to an earlier value is a new event.
Rules are not bypassed: the stage travels in the event as the seed does, the gateway's own decide takes or refuses it. A refused change is NOT forced and NOT retried (the same id is a duplicate): it is one
drift line a run (kind feed, explained false, ticket, from, to, the reason) and the shadow compare keeps showing the gap. rows None (the Keeper read failed or is stale) is one NOT CHECKED line and no event.
Never writes the Keeper ledger: the rows are read by the caller. FOLLOW (owner ruling 28-11): a ticket the shadow already holds is fed whatever its release or stage, a release none included (seed.plan follow=); the feed skips only rows the shadow never held:
a row with a real release, or in work (old stage 2 to 6) with release none, is taken as for the seed; never-held backlog rows (no real release, not in work), rows with no usable row number or stage and a repeated row number are skipped.
The shadow compare therefore STAYS unclean for the rows the feed skips (never-held backlog rows, Option A #215) and for board-vs-ledger status or release diffs: dry run on a copy of the tower shadow, unexplained 222 -> 150, the 150 are
stage diffs 'shadow None vs keeper 1' (rows the shadow never held); a second run is idempotent with no refusals."""
import hashlib
import json

from . import drift_job, dume, seed

HOUR = drift_job.HOUR


def held(gw):
    """{ticket: (stage, release, title, owner, hold reason, pr)} of the shadow ledger, read only (as seed.held, from an open gateway)."""
    out = {}
    for t, s, st in gw.con.execute("SELECT ticket, stage, state FROM ticket_state"):
        st = json.loads(st) or {}
        out[t] = (s, st.get("release"), (st.get("seed") or {}).get("title", ""), (st.get("seed") or {}).get("owner", ""), (st.get("hold") or {}).get("reason") or "", (st.get("seed") or {}).get("pr"))
    return out


def envelope(ticket, event, stage, last, content, ts):
    """One event for the inbox, no seq (replay numbers it). The id: ticket, content, kind and the shadow's last seq."""
    sid = "%s-%s" % (ticket, hashlib.sha1(json.dumps([content, event["kind"], last]).encode()).hexdigest()[:12])
    env = {"ticket": ticket, "source": seed.SOURCE, "source_id": sid, "event": event, "actor": seed.ACTOR, "role": "Dum-E", "ts": ts}
    if stage is not None:
        env["stage"] = stage
    return env


def _line(key, hour, **kw):
    return dict({"key": key, "hour": hour}, **kw)


def _refusals(gw, targets, hour, notes):
    """The tickets whose shadow stage is not the stage the Keeper's row names after the replay -> (drift lines, [(ticket, from, to, why)])."""
    now, lines, refused = {t: str(s[0]) for t, s in held(gw).items()}, [], []
    for t, (to, ids) in sorted(targets.items()):
        if now.get(t) != str(to):
            frm = now.get(t, "none")
            why = next((notes[i] for i in ids if notes.get(i)), "not taken in")
            refused.append((t, frm, str(to), why))
            lines.append(_line("feed-refused:%s:%s:%s:%s" % (t, frm, to, hour), hour, ticket=t, field="stage", shadow=frm, keeper=str(to), reason="feed refused: the shadow ledger's rules did not take the Keeper's change (%s)" % str(why)[:160],
                               action="feed refused", kind="feed", explained=False))
    return lines, refused


def run(gw, rows, log_path, now):
    """-> {"checked", "queued", "applied", "skipped", "refused": [(ticket, from, to, why)]}. rows: the Keeper's rows, or None when they could not be read."""
    hour = int(now) // HOUR
    if rows is None:
        drift_job._append(log_path, [_line("not-checked:feed:%s" % hour, hour, line="NOT CHECKED: Keeper rows could not be read, no feed this hour")])
        return {"checked": False, "queued": 0, "applied": 0, "skipped": 0, "refused": []}
    have_all = held(gw)                                     # read once a run: neither the shadow stage nor a seq moves until the replay below
    lasts = dict(gw.con.execute("SELECT ticket, MAX(seq) FROM event_log GROUP BY ticket"))
    todo, _, skipped = seed.plan(rows, have_all, follow=have_all)
    queued, applied, targets, holds = 0, 0, {}, []
    for ticket, stage, release, at, title, owner, hold, pr in todo:
        ts = at if at is not None and at <= int(now) else int(now)
        last, have = lasts.get(ticket, 0), have_all.get(ticket)
        content = [stage, release, title, owner, hold, pr]
        env = envelope(ticket, {"kind": "SEEDED_FROM_OLD_LEDGER", "release": release, "title": title, "owner": owner, "pr": pr}, stage, last, content, ts)
        queued += gw.take_in(env) == "queued"
        targets[ticket] = (stage, ["oldledger:" + env["source_id"]])
        holds.append((ticket, hold, (have[4] if have else ""), content, ts))
    applied += gw.replay()["applied"]
    notes = {r[0]: r[1] for r in gw.con.execute("SELECT event_id, note FROM inbox WHERE status != 'done'")}
    lines, refused = _refusals(gw, targets, hour, notes)
    bad = {r[0] for r in refused}
    for ticket, hold, before, content, ts in holds:          # a hold is told only to a ticket whose stage landed
        if ticket in bad or hold == before:
            continue
        ev = {"kind": "HOLD_SET", "actor": seed.ACTOR, "reason": hold} if hold else {"kind": "HOLD_RELEASED", "actor": seed.ACTOR}
        queued += gw.take_in(envelope(ticket, ev, None, gw.last_seq(ticket), content, ts)) == "queued"
    applied += gw.replay()["applied"] if holds else 0
    if lines:
        drift_job._append(log_path, lines)
    return {"checked": True, "queued": queued, "applied": applied, "skipped": len(skipped), "refused": refused}
