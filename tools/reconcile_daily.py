#!/usr/bin/env python3
"""reconcile_daily (row 2047): the daily 05:00 (Dubai) ledger-vs-GitHub reconcile. READ ONLY.

    python3 tools/reconcile_daily.py --kv [--day YYYY-MM-DD] [--board-json FILE] [--github-json FILE] [--write --report FILE]
    python3 tools/reconcile_daily.py --print-cron --state-dir DIR --repo-dir DIR [--python PATH] [--logs-dir DIR]

One run: (1) every row of the KV (kv_ledger rows(), the one read; a key that failed is a NOT CHECKED line); (2) the board Status and Release compare is drift_daily.kv_drift (the same code, not a copy; its diffs are listed as board_status, board_release, board_only);
(3) GitHub facts per ticket, {"issue": "open"|"closed", "pr": number|None, "pr_state": "open"|"merged"|"closed"|None, "owner": text|None}, from --github-json FILE (made by the caller from Dum-E READ ops; this tool starts no process and calls no network).
A mismatch is (row, field, ledger value, GitHub value): `stage` (a row at Merged or Released whose issue is open, a row below Merged whose PR is merged or whose issue is closed), `pr` (the row's pr is not the linked PR), `owner` (both sides name an owner and they differ).
Dry (default): prints, writes nothing. --write needs --report FILE and writes exactly that one report file (a temp file in the same folder, then os.replace). Nothing else is written: no KV, no board, no GitHub, no NATS.
Printed: `MISMATCH row <t> <field>: ledger <x> github <y>`, `NOT CHECKED: ...` lines, then `reconcile-daily <date time Dubai> mode=<dry|write> rows=<n> mismatches=<n> not_checked=<n>`, then, when the exit is not 0, ONE JSON alert line {job, exit, mismatches, not_checked, report}.
Exit 0 = no mismatch and nothing not checked; 1 = mismatches; 2 = something NOT CHECKED (a failed or missing read is never counted as no mismatch) or bad arguments.
--print-cron only prints a comment line and one crontab line at `0 1 * * *` (01:00 UTC = 05:00 Dubai); it installs and writes nothing.
LIMIT: the live KV, board and GitHub reads are NOT CHECKED against the tower (tests use fixtures); which ledger field is the GitHub assignee is NOT CHECKED (owner is compared only when both sides have one); the sender of the alert line is a separate step."""
import argparse
import datetime
import json
import os
import shlex
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import drift_daily  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
JOB = "reconcile_daily"
FIELD_ORDER = ("stage", "pr", "owner", "board_status", "board_release", "board_only")


def tkey(t):
    return (len(str(t)), str(t))


def cron_lines(a):
    state = a.state_dir
    logs = a.logs_dir or os.path.join(state, "logs")
    tool = os.path.join(a.repo_dir, "tools", "reconcile_daily.py")
    cmd = "%s %s --kv --write --report %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(os.path.join(state, "reconcile-daily.json")))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "0 1 * * * flock -n %s %s >> %s 2>&1" % (shlex.quote(os.path.join(state, "reconcile-daily.cron.lock")), cmd, shlex.quote(os.path.join(logs, "reconcile-daily.out")))]


def text(v):
    return "none" if v is None else str(v)


def github_mismatches(rows, facts, not_checked):
    """PURE. [{row, field, ledger, github}] for the rows GitHub facts exist for; a row with no facts is a NOT CHECKED line, never a pass."""
    out = []
    for t in sorted(rows, key=tkey):
        r = rows[t]
        f = facts.get(t)
        if not isinstance(f, dict):
            not_checked.append("NOT CHECKED: ticket %s: GitHub facts not read" % t)
            continue
        try:
            status, stage = drift_daily.kv_row_status(r, t)
        except kv_ledger.NotChecked:
            continue      # kv_drift names it
        if stage in (5, 6) and f.get("issue") == "open":
            out.append({"row": t, "field": "stage", "ledger": status, "github": "issue open"})
        elif stage < 5 and f.get("pr_state") == "merged":
            out.append({"row": t, "field": "stage", "ledger": status, "github": "pr merged"})
        elif stage < 5 and f.get("issue") == "closed":
            out.append({"row": t, "field": "stage", "ledger": status, "github": "issue closed"})
        lp, gp = r.get("pr"), f.get("pr")
        if (lp is not None or gp is not None) and text(lp) != text(gp):
            out.append({"row": t, "field": "pr", "ledger": text(lp), "github": text(gp)})
        lo, go = r.get("owner"), f.get("owner")
        if lo is not None and go is not None and lo != go:
            out.append({"row": t, "field": "owner", "ledger": text(lo), "github": text(go)})
    return out


def board_mismatches(rows, board, day, not_checked):
    """The board compare is drift_daily.kv_drift on the same input (closed = [] and old_merged = [] so it adds no 'not given' line)."""
    res = drift_daily.kv_drift(rows, board, day, [], [])
    not_checked.extend(res["not_checked"])
    kinds = {"fix": "board_status", "release_fix": "board_release", "board_only": "board_only"}
    return [{"row": str(d["ticket"]), "field": kinds[d["kind"]], "ledger": text(d["ledger"]), "github": text(d["board"])} for d in res["diffs"] if d["kind"] in kinds]


def write_report(path, doc):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".reconcile-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None, kv_open=None, read_board=None, read_github=None, clock=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--day")
    ap.add_argument("--board-json")
    ap.add_argument("--github-json")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--state-dir")
    ap.add_argument("--repo-dir", default=os.path.dirname(HERE))
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.print_cron:
        if not a.state_dir:
            print("REFUSED: --print-cron needs --state-dir")
            return 2
        for ln in cron_lines(a):
            print(ln)
        return 0
    if not a.kv:
        print("REFUSED: --kv is required (the live KV is the only source)")
        return 2
    if a.write and not a.report:
        print("REFUSED: --write needs --report FILE; nothing written")
        return 2
    now = clock() if clock else datetime.datetime.now(DUBAI)
    day = a.day or now.strftime("%Y-%m-%d")
    not_checked = []
    kvl = (kv_open or kv_ledger.cli_open)("reconcile-daily")
    if kvl is None:
        print("NOT CHECKED: the KV could not be opened")
        return 2
    try:
        rows = kvl.rows()
        not_checked += list(kvl.failed_lines())
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    board = None
    try:
        board = (read_board(now) if read_board else shadow_daily.board_from_items(load_json(a.board_json)) if a.board_json else shadow_daily.read_board_live(now))
    except Exception as e:      # noqa: BLE001
        print("NOT CHECKED: the board read failed: %s" % (str(e)[:120] or type(e).__name__))
    facts = None
    try:
        facts = read_github(sorted(rows, key=tkey)) if read_github else load_json(a.github_json) if a.github_json else None
    except Exception as e:      # noqa: BLE001
        print("NOT CHECKED: the GitHub read failed: %s" % (str(e)[:120] or type(e).__name__))
    mism = []
    if board is None:
        not_checked.append("NOT CHECKED: the board could not be read")
    if facts is None or not isinstance(facts, dict):
        not_checked.append("NOT CHECKED: the GitHub facts could not be read (--github-json FILE; the live read is not built here)")
    else:
        mism += github_mismatches(rows, facts, not_checked)
    if board is not None:
        mism += board_mismatches(rows, board, day, not_checked)
    mism.sort(key=lambda m: (tkey(m["row"]), FIELD_ORDER.index(m["field"])))
    rc = 2 if not_checked else 1 if mism else 0
    for m in mism:
        print("MISMATCH row %s %s: ledger %s github %s" % (m["row"], m["field"], m["ledger"], m["github"]))
    for ln in not_checked:
        print(ln)
    report = None
    if a.write:
        try:
            write_report(a.report, {"job": JOB, "day": day, "rows": len(rows), "mismatches": mism, "not_checked": not_checked})
            report = a.report
        except OSError as e:
            not_checked.append("NOT CHECKED: the report file could not be written: %s" % type(e).__name__)
            print(not_checked[-1])
            rc = 2
    print("reconcile-daily %s mode=%s rows=%d mismatches=%d not_checked=%d" % (now.strftime("%Y-%m-%d %H:%M"), "write" if a.write else "dry", len(rows), len(mism), len(not_checked)))
    if rc:
        print(json.dumps({"job": JOB, "exit": rc, "mismatches": len(mism), "not_checked": len(not_checked), "report": report}, sort_keys=True))
    return rc


if __name__ == "__main__":
    sys.exit(main())
