"""check_reads: READ-ONLY checks of the tools' --kv paths against the LIVE KV (bucket ITEMS). NOT a test file (no test_* name, no unittest registration).
Run on the tower with the tower python:  ~/wo/venv/bin/python engine/live_kv/check_reads.py
run(kvl) -> [(name, ok, detail)]; ok is True / False, or None = NOT CHECKED. The KVLedger used by every run_kv sits over ReadOnlyBucket: any write raises AssertionError('write attempted: <name>').
Written without NATS access: this path has not been run by its author."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import audit_ready, intake_check, kv_ledger  # noqa: E402

NC = "NOT CHECKED: live KV not reachable"
HEAD = "a" * 40


class ReadOnlyBucket:
    """Wraps the live bucket: get/keys/history are forwarded, every write method raises AssertionError('write attempted: <name>') and is counted in .attempts. Other writers (the running ledger) change rows during a run, so 'nothing written' is checked here, not by comparing rows."""
    WRITES = ("put", "update", "create", "delete", "purge")

    def __init__(self, bucket):
        self._b = bucket
        self.attempts = []

    def __getattr__(self, name):
        if name in self.WRITES:
            def refuse(*a, **k):
                self.attempts.append(name)
                raise AssertionError("write attempted: %s" % name)
            return refuse
        if name in ("get", "keys", "history"):
            return getattr(self._b, name)
        raise AttributeError(name)


def _readonly_kvl(kvl):
    """A KVLedger over the read-only proxy (same guard, by, loop); -> (kvl2, proxy)."""
    proxy = ReadOnlyBucket(kvl.b)
    return kv_ledger.KVLedger(proxy, kvl.guard, by=kvl.by, loop=kvl.loop), proxy


def run(kvl):
    if kvl is None:
        return [("live KV", None, NC)]
    out = []

    def add(name, ok, detail=""):
        out.append((name, ok, detail))
    try:
        rows = kvl.rows()
    except Exception as e:
        return [("read rows", None, "%s: %s" % (NC, type(e).__name__))]
    if not rows:
        return [("read rows", None, "NOT CHECKED: the bucket gave no item rows")]
    add("read rows", True, "%d item rows" % len(rows))
    kvl, proxy = _readonly_kvl(kvl)   # every run_kv below runs over the read-only proxy
    # 1 the tools' run_kv over the real rows, end to end
    try:
        flags, nc, stages = intake_check.run_kv(kvl)
        want, outside = {}, []
        for t, r in rows.items():
            try:
                v = kv_ledger.engine_view(r)
            except kv_ledger.NotChecked as e:      # an old-numbered row (row 1878 step 6b): out of the comparison, said below
                outside.append("NOT CHECKED: ticket %s: %s" % (t, e))
                continue
            if v[0] is not None:
                want[t] = v
        if outside:
            add("rows outside the stage numbering (left out of the comparison)", None, "; ".join(outside)[:300])
        add("intake_check.run_kv: stage by name of every row", stages == want, "%d staged, %d not checked lines" % (len(stages), len(nc)))
        add("intake_check.run_kv: never a pass (event bodies are not in the KV)", intake_check.kv_clean(flags, nc) in (False, None), "")
    except Exception as e:
        add("intake_check.run_kv", False, "%s: %s" % (type(e).__name__, str(e)[:120]))
    try:
        lines, n, rc = audit_ready.run_kv(kvl)
        add("audit_ready.run_kv: one NOT CHECKED line per row, exit 2", (n, rc) == (len(rows), 2) and len(lines) == n + 1, "%d lines, exit %s" % (len(lines), rc))
    except Exception as e:
        add("audit_ready.run_kv", False, "%s: %s" % (type(e).__name__, str(e)[:120]))
    try:
        import pickup_path
        res = pickup_path.run_kv(kvl, sorted(rows, key=int), HEAD, "check_reads", {}, apply=False)
        add("pickup_path.run_kv dry: one result row per ticket, nothing applied", len(res["rows"]) == len(rows) and res["applied"] is False and not any("moved" in r for r in res["rows"]), "exit %s" % pickup_path.kv_exit(res))
    except Exception as e:
        add("pickup_path.run_kv dry", False, "%s: %s" % (type(e).__name__, str(e)[:120]))
    try:
        import qa_submit
        from bifrost import rederive
        ts = sorted(rows, key=int)[:2]
        a, b = qa_submit.run_kv(kvl, ts, apply=True), rederive.run_kv(kvl, ts, apply=True)
        add("qa_submit / rederive run_kv with apply: exit 2 and one line per ticket", a[0] == b[0] == 2 and len(a[1]) == len(b[1]) == len(ts), "")
    except Exception as e:
        add("qa_submit / rederive run_kv", False, "%s: %s" % (type(e).__name__, str(e)[:120]))
    # 2 the tools never wrote: no write method of the proxy was called (a write would also have raised)
    add("no write attempted by any run (read-only bucket guard)", not proxy.attempts, "no write attempted" if not proxy.attempts else "write attempted: %s" % ", ".join(proxy.attempts))
    return out


def main():
    try:
        kvl = kv_ledger.open_live(by="check-reads")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        res = run(kvl)
    finally:
        kvl.close()
    for name, ok, detail in res:
        print("%s  %s  %s" % ({True: "ok", False: "FAIL", None: "NOT CHECKED"}[ok], name, detail))
    return 1 if any(ok is False for _n, ok, _d in res) else (2 if any(ok is None for _n, ok, _d in res) else 0)


if __name__ == "__main__":
    sys.exit(main())
