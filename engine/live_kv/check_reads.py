"""check_reads: READ-ONLY checks of the tools' --kv paths against the LIVE KV (bucket ITEMS). NOT a test file (no test_* name, no unittest registration).
Run on the tower with the tower python:  ~/wo/venv/bin/python engine/live_kv/check_reads.py
run(kvl) -> [(name, ok, detail)]; ok is True / False, or None = NOT CHECKED. Nothing here writes: only kvl.rows() / kvl.get() are called, apply is never passed.
Written without NATS access: this path has not been run by its author."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import audit_ready, intake_check, kv_ledger  # noqa: E402

NC = "NOT CHECKED: live KV not reachable"
HEAD = "a" * 40


def _snap(kvl):
    """{ticket: (row dict, revision)} by get(), the revision shows a write that left the value as it was."""
    return {t: kvl.get(t) for t in kvl.rows()}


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
    before = _snap(kvl)
    # 1 the tools' run_kv over the real rows, end to end
    try:
        flags, nc, stages = intake_check.run_kv(kvl)
        want = {t: kv_ledger.engine_view(r) for t, r in rows.items() if kv_ledger.engine_view(r)[0] is not None}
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
    # 2 the tools never wrote: every row and every revision as before
    after = _snap(kvl)
    add("rows and revisions byte-identical after the runs (nothing written)", after == before, "%d rows compared" % len(before))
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
