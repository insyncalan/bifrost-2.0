"""Item 1.6: every event arrives in an envelope. A bad one is refused AND written to `rejected` (never silent).
Required: ticket, event (a dict with a `kind`), signed_by (a role), order_ref (the order that caused it), ts (whole seconds > 0).
The writer supplies ts: the database and this module never read a clock."""
import json
import re

from . import db
from .roles import is_role


STATES = tuple(f"S{n}" for n in range(7))
MAX_INT, MAX_DEPTH = 2 ** 53 - 1, 100      # whole numbers both languages keep exactly; nesting the store's JSON check can read


def digits(text):
    """The whole number that plain digits 0 to 9 name, or None: "²" is a digit to str.isdigit and an error to int, "1_0" is a number to int alone, thousands of digits are an error to int."""
    n = int(text) if re.fullmatch(r"[0-9]{1,16}", text) else MAX_INT + 1
    return n if n <= MAX_INT else None


def too_much(x):
    """-> why `x` holds a number or a nesting that cannot be kept, or None (no recursion: the input may be thousands deep)."""
    todo = [(x, 0)]
    while todo:
        v, d = todo.pop()
        if d > MAX_DEPTH:
            return f"nested more than {MAX_DEPTH} deep"
        if isinstance(v, int) and abs(v) > MAX_INT:
            return f"a number above {MAX_INT}"
        if isinstance(v, dict):
            if not all(isinstance(k, str) for k in v):
                return "a name that is not text"
            todo.extend((y, d + 1) for y in v.values())
        elif isinstance(v, (list, tuple)):
            todo.extend((y, d + 1) for y in v)
    return None


def unstorable(x):
    """-> why `x` cannot be written as the JSON text the log keeps (a lone surrogate, NaN, a set, an object, a ring, too big, too deep), or None."""
    if too_much(x):
        return too_much(x)
    try:
        json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {str(e)[:120]}"
    return None


def _plain(text):
    return text.encode("utf-8", "backslashreplace").decode("utf-8") if text is not None else None


def problems(env):
    """-> list of readable problems (empty = the envelope is complete)."""
    out = []
    if not isinstance(env, dict):
        return ["the envelope is not an object"]
    t = env.get("ticket")
    if not isinstance(t, str) or not t.strip():
        out.append("ticket is missing")
    elif unstorable(t):
        out.append(f"ticket cannot be stored ({unstorable(t)})")
    elif "\x00" in t:
        out.append("ticket cannot be stored (a NUL character)")      # (SQLite's own text ends there; break note 25-11 22:34 item 2, words approved)
    ev = env.get("event")
    if not isinstance(ev, dict) or not isinstance(ev.get("kind"), str) or not ev.get("kind", "").strip():
        out.append("event must be an object with a kind")
    elif unstorable(ev):
        out.append(f"event cannot be stored ({unstorable(ev)})")
    if "signed_by" not in env or env.get("signed_by") in (None, ""):
        out.append("signed_by is missing")
    elif not is_role(env["signed_by"]):
        out.append(f"signed_by {env['signed_by']!r} is not a role")
    o = env.get("order_ref")
    if not isinstance(o, str) or not o.strip():
        out.append("order_ref is missing (no order, no write)")
    elif unstorable(o):
        out.append(f"order_ref cannot be stored ({unstorable(o)})")
    elif "\x00" in o:
        out.append("order_ref cannot be stored (a NUL character)")      # (SQLite's own text ends there)
    ts = env.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
        out.append("ts is missing or not whole seconds above 0")
    elif ts > MAX_INT:
        out.append("ts is too big")
    return out


def _reject(con, env, why, now):
    try:
        if too_much(env) and (not isinstance(env, dict) or len(env) > 5 or problems(env)):      # an event as deep as the door takes is one deeper inside its envelope: it is kept whole (Alan 25-11 10:28)
            raise ValueError(too_much(env))
        payload = json.dumps(env, default=str, sort_keys=True, allow_nan=False)
    except Exception as x:
        env2 = {k: env[k] for k in ("ticket", "event", "signed_by", "order_ref", "ts") if k in env} if isinstance(env, dict) and len(env) > 5 else None      # something beside the envelope cannot be kept: the envelope is
        if env2 and not problems(env2):
            return _reject(con, env2, why, now)
        try:
            payload = json.dumps({"unserialisable": repr(env)[:20000]})
        except Exception:  # repr itself may be too deep
            payload = json.dumps({"unserialisable": str(x)[:200]})
    t = env.get("ticket") if isinstance(env, dict) and isinstance(env.get("ticket"), str) else None
    s = env.get("signed_by") if isinstance(env, dict) and isinstance(env.get("signed_by"), str) else None
    ts = env.get("ts") if isinstance(env, dict) and isinstance(env.get("ts"), int) and not isinstance(env.get("ts"), bool) and 0 < env.get("ts") <= MAX_INT else now
    cur = con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?,?,?,?,?)", (ts, _plain(t), _plain(s), _plain("; ".join(why)), payload))
    return cur.lastrowid


def submit(con, env, now=1):
    """-> ('accepted', seq) or ('rejected', rejected_id). `now` is only the time stamped on a rejection that has no usable ts."""
    why = problems(env)
    if not why:
        why = [f"{f} {env[f]!r} is not a state S0 to S6" for f in ("from_state", "to_state") if env.get(f) is not None and env[f] not in STATES]
    if why:
        return "rejected", _reject(con, env, why, now)
    seq = db.append_event(con, env["ticket"], env["event"], env["signed_by"], env["order_ref"], env["ts"],
                          from_state=env.get("from_state"), to_state=env.get("to_state"), rulesets=env.get("rulesets"))
    return "accepted", seq
