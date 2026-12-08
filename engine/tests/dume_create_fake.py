"""Row 2261 test helper: a fake Dum-E consumer for the op ledger.create. Intake no longer writes a row in its own process; it sends ledger.create. In the older intake tests the fake `send` is wrapped here so the op reaches the same recording guard (guard.write, mode create) that the real consumer uses, and every other op goes to the test's own send unchanged."""
import time

def wrap(send, kvl):
    """-> a send that answers ledger.create by a guard.write(mode="create") on kvl (done when written, noop when the key is there, error otherwise) and passes every other op to `send`."""
    def f(op, *a, **k):
        if op != "ledger.create":
            return send(op, *a, **k)
        args = dict(zip(("repo", "target", "payload", "requester", "key", "reason"), a))
        args.update(k)
        t = str(args["target"])
        p = args["payload"]
        ts = p["ts"] if type(p.get("ts")) is int else int(time.time())      # the event time travels in the payload (R4: the old ts value assert stays exact)
        row = {"row": int(t), "stage": 0, "stage_numbering": 2, "title": p["title"], "release": "", "owner": "", "pr": None, "hold": "", "src": p["src"], "by": p["by"], "ts": ts, "entered": ts}
        try:
            kvl._run(kvl.guard.write(kvl.b, t, row, by=p["by"], cmd=p["by"], mode="create", reason=args.get("reason", ""), log_path=kvl.log_path))
            return {"status": "done"}
        except Exception:      # noqa: BLE001
            return {"status": "noop"} if kvl.get(t) is not None else {"status": "error"}
    return f

def direct_create(kvl):
    """-> a `create` for kv_intake.apply_creates that writes the PLANNED row through kvl.guard.write(mode="create"), as the Dum-E consumer does (older direct apply_creates tests keep their row asserts)."""
    def create(t, row, reason):
        try:
            return "created", kvl._run(kvl.guard.write(kvl.b, str(t), row, by=row["by"], cmd=row["by"], mode="create", reason=reason, log_path=kvl.log_path))
        except Exception:      # noqa: BLE001
            return ("exists", None) if kvl.get(t) is not None else ("not_checked", "create refused")
    return create

def label_config(dirname, labels=("Bifrost 2.0",)):
    """-> the path of an --entry-config file that names the entry labels (row 2261: the old tests gated on one label; now that gate is a config value)."""
    import json, os
    p = os.path.join(dirname, "entry-labels.json")
    with open(p, "w") as f:
        json.dump({"min_number": 1, "labels": list(labels)}, f)
    return p
