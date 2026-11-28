"""Deterministic fixture events (no clock, no network, fictional tickets): the same seed always gives the same stream."""
import random

ROLES = ("FDE", "Product Manager", "Head", "Human", "CI")
FIELDS = ("title", "owner_role", "points_version", "ticket_hash", "pr", "head", "blocked_by", "part_x", "part_y")
FLAGS = ("stuck", "pinned", "paused", "gh_sync_error", "partial")


def make_events(seed=1, tickets=20, per_ticket=130):
    """-> a list of dicts: ticket, event, signed_by, order_ref, ts, from_state, to_state. About tickets * per_ticket events."""
    rnd = random.Random(seed)
    out, ts = [], 1_700_000_000
    for n in range(tickets):
        t = f"T{1000 + n}"
        state = "S0"
        out.append(dict(ticket=t, event={"kind": "CREATED", "set": {"title": f"Fictional ticket {n}"}}, signed_by="Head", order_ref=f"ORD-{n}-0", ts=ts, from_state=None, to_state="S0"))
        ts += 1
        for i in range(1, per_ticket):
            ts += rnd.randint(1, 600)
            roll = rnd.random()
            if roll < 0.18:                                  # a move: forward most of the time, a void back to S0 now and then
                nxt = "S0" if rnd.random() < 0.12 else f"S{min(7, int(state[1]) + 1)}"
                ev = {"kind": "MOVE"}
                out.append(dict(ticket=t, event=ev, signed_by=rnd.choice(ROLES), order_ref=f"ORD-{n}-{i}", ts=ts, from_state=state, to_state=nxt))
                state = nxt
            elif roll < 0.60:
                f = rnd.choice(FIELDS)
                out.append(dict(ticket=t, event={"kind": "SET", "set": {f: rnd.choice([None, rnd.randint(0, 9999), f"v{rnd.randint(0, 99)}", True])}}, signed_by=rnd.choice(ROLES), order_ref=f"ORD-{n}-{i}", ts=ts, from_state=None, to_state=None))
            else:
                out.append(dict(ticket=t, event={"kind": "FLAG", "flag": {rnd.choice(FLAGS): rnd.choice([True, False])}}, signed_by=rnd.choice(ROLES), order_ref=f"ORD-{n}-{i}", ts=ts, from_state=None, to_state=None))
    rnd.shuffle(out) if False else None                      # kept in ticket order on purpose: interleave by ts below
    out.sort(key=lambda e: e["ts"])                          # a real log interleaves tickets; the per-ticket order is unchanged (ts only grows within a ticket)
    return out
