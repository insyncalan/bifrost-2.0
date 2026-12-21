"""stage_queue (row 2276): the request a tick sends to the Dum-E queue instead of writing a stage in its own process. PURE: no queue, no guard, no network here.

The sender is injected (KVLedger(stage_sender=...)) and called ONCE per stage change as stage_sender(op, row, payload, key, by, reason); it raises kv_ledger.QueueUnreachable when the queue cannot be reached. The real sender is tower wiring (not in this repo); a test passes a fake.
The key is the idempotence id of the queue: "tick-" + cmd_clean + "-" + row + "-" + the int revision the move READ (never an if_rev argument, never None). The same row at the same revision by the same command twice = the same key (a replay); another revision = another key.
"""
import re

OP = "ledger.correct"
KEY_OK = re.compile(r"[A-Za-z0-9_.:-]{1,120}\Z")
KEY_SHAPE = re.compile(r"tick-[A-Za-z0-9_.:-]{1,60}-[0-9]+-[0-9]+\Z")
PAYLOAD_KEYS = ("stage", "sub_state", "fields", "if_rev")


def clean_cmd(cmd):
    """Every character outside [A-Za-z0-9_.:-] becomes _, cut to 60 chars. A cmd that is not non-blank text is a ValueError."""
    if not isinstance(cmd, str) or not cmd.strip():
        raise ValueError("cmd must be non-blank text")
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", cmd)[:60]


def make_key(cmd, row, rev):
    """-> the idempotence key. ValueError for a row that is not digits, or a rev that is not a positive-or-zero int (bool, None, float, text)."""
    row = str(row)
    if not row.strip():
        raise ValueError("row must be non-blank text")
    row = re.sub(r"[^A-Za-z0-9_.:-]", "_", row)[:40]      # an item key is digits; only the live check's throwaway key (_test/step1) has other characters, cleaned like cmd
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
        raise ValueError("the revision read must be an int, got %r" % (rev,))
    key = "tick-%s-%s-%d" % (clean_cmd(cmd), row, rev)
    if not KEY_OK.match(key) or len(key) > 120:
        raise ValueError("key %r has no valid shape" % key[:60])
    return key


def build(row, stage, sub_state, fields, if_rev, cmd, rev, by, reason):
    """-> {"op", "row", "payload": {stage, sub_state, fields, if_rev}, "key", "by", "reason"}. fields: dict or None. if_rev: the revision the write must still find (an int)."""
    if isinstance(stage, bool) or not isinstance(stage, int):
        raise ValueError("stage must be an int, got %r" % (stage,))
    if fields is not None and not isinstance(fields, dict):
        raise ValueError("fields must be a dict or None")
    if not isinstance(by, str):
        raise ValueError("by must be text")      # a blank name is the guard's to refuse (check_moves live check), not decided here
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must be non-blank text")
    return {"op": OP, "row": str(row), "payload": {"stage": stage, "sub_state": sub_state, "fields": dict(fields) if fields else None, "if_rev": if_rev},
            "key": make_key(cmd, row, rev), "by": by, "reason": reason}


def send(sender, req):
    """Call the injected sender ONCE with the request. A missing sender is the caller's NotChecked, not handled here."""
    return sender(req["op"], req["row"], req["payload"], req["key"], req["by"], req["reason"])


def diff_fields(old, new, skip=("stage", "sub_state")):
    """PURE. {key: new value} for every top-level key whose value differs between two row dicts (a key gone from `new` = None), without the keys in skip."""
    out = {}
    for k in set(old) | set(new):
        if k in skip:
            continue
        if old.get(k, _MISSING) != new.get(k, _MISSING):
            out[k] = new.get(k)
    return out


def with_sub_state_clear(old, new, fields):
    """PURE. Row 2411: `fields` (or None) plus the explicit clear {"sub_state": None} when the stored row `old` has a sub_state and the planned row `new` has none AND the new stage is 5 or 6 (the tower patch takes the clear at those stages only; a move to 0, 1 or 2 is sent as before). The live consumer reads only the stage and payload.fields, never the top-level sub_state, so a sub_state that the plan dropped stays on the row unless the clear travels as a field. Returns a dict, or None when empty."""
    f = dict(fields or {})
    if isinstance(old, dict) and "sub_state" in old and isinstance(new, dict) and "sub_state" not in new and new.get("stage") in (5, 6) and not isinstance(new.get("stage"), bool):
        f["sub_state"] = None
    return f or None


_MISSING = object()
