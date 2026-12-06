#!/usr/bin/env python3
"""reconcile_daily (row 2047): the daily 05:00 (Dubai) ledger-vs-GitHub reconcile. READ ONLY.

    python3 tools/reconcile_daily.py --kv [--day YYYY-MM-DD] [--board-json FILE] [--github-json FILE] [--write --report FILE]
    python3 tools/reconcile_daily.py --print-cron --state-dir DIR --repo-dir DIR [--python PATH] [--logs-dir DIR]

One run: (1) every row of the KV (kv_ledger rows(), the one read; a key that failed is a NOT CHECKED line); (2) the board Status and Release compare is drift_daily.kv_drift (the same code, not a copy; its diffs are listed as board_status, board_release, board_only);
(3) GitHub facts per ticket, {"issue": "open"|"closed", "pr": number|None, "pr_state": "open"|"merged"|"closed"|None, "owner": text|None}, from --github-json FILE (made by the caller from Dum-E READ ops). A missing or invalid issue, pr, pr_state or owner type (or NaN) is a NOT CHECKED line for that row. The board read is live (shadow_daily.read_board_live) unless --board-json FILE or a caller gives it. --day is ASCII YYYY-MM-DD. Printed values are escaped and capped, so a value never forges a line. A facts or board file must be a regular file (a FIFO or a directory is NOT CHECKED, never opened).
A mismatch is (row, field, ledger value, GitHub value): `stage` (a row at Merged or Released whose issue is open, a row below Merged whose PR is merged or whose issue is closed), `pr` (the row's pr is not the linked PR), `owner` (both sides name an owner, '' counts as none, and they differ).
Dry (default): prints, writes nothing. --write needs --report FILE and writes exactly that one report file (a temp file in the same folder, then os.replace). Nothing else is written: no KV, no board, no GitHub, no NATS.
Printed: `MISMATCH row <t> <field>: ledger <x> github <y>`, `NOT CHECKED: ...` lines, then `reconcile-daily <date time Dubai> mode=<dry|write> rows=<n> mismatches=<n> not_checked=<n>`, then, when the exit is not 0, ONE JSON alert line {job, exit, mismatches, not_checked, report}.
Exit 0 = no mismatch and nothing not checked; 1 = mismatches; 2 = something NOT CHECKED (a failed or missing read is never counted as no mismatch) or bad arguments.
--print-cron only prints a comment line and one crontab line at `0 1 * * *` (01:00 UTC = 05:00 Dubai); it installs and writes nothing.
LIMIT: the live KV, board and GitHub reads are NOT CHECKED against the tower (tests use fixtures); which ledger field is the GitHub assignee is NOT CHECKED (owner is compared only when both sides have one); the sender of the alert line is a separate step."""
import argparse
import datetime
import json
import os
import re
import shlex
import stat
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


MAXLEN = 60
LINELEN = 300
DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISSUES = ("open", "closed")
PR_STATES = ("open", "merged", "closed")


def text(v, cap=MAXLEN):
    """Printable, one line, capped: control characters and non-ASCII are escaped, so a value never forges an output line."""
    s = "none" if v is None else str(v)
    s = s.encode("ascii", "backslashreplace").decode("ascii")
    s = "".join(c if " " <= c < "\x7f" else "\\x%02x" % ord(c) for c in s)
    return s if len(s) <= cap else s[:cap] + "...(%d chars)" % len(s)


def fact_problem(f):
    """None when the GitHub facts of one ticket are well formed, else why not (a bad fact is NOT CHECKED, never a pass)."""
    if f.get("issue") not in ISSUES:
        return "issue is missing or not open|closed"
    pr = f.get("pr")
    if pr is not None and (not isinstance(pr, int) or isinstance(pr, bool) or not 0 < pr < 10 ** 9):
        return "pr is not a number or null"
    if f.get("pr_state") not in (None,) + PR_STATES:
        return "pr_state is not open|merged|closed|null"
    if f.get("owner") is not None and not isinstance(f.get("owner"), str):
        return "owner is not text or null"
    return None


def github_mismatches(rows, facts, not_checked):
    """PURE. [{row, field, ledger, github}] for the rows GitHub facts exist for; a row with no facts is a NOT CHECKED line, never a pass."""
    out = []
    for t in sorted(rows, key=tkey):
        r = rows[t]
        f = facts.get(t)
        if not isinstance(f, dict):
            not_checked.append("NOT CHECKED: ticket %s: GitHub facts not read" % text(t))
            continue
        why = fact_problem(f)
        if why:
            not_checked.append("NOT CHECKED: ticket %s: GitHub facts invalid: %s" % (text(t), why))
            continue
        try:
            status, stage = drift_daily.kv_row_status(r, t)
        except kv_ledger.NotChecked:
            continue      # kv_drift names it
        if stage in (5, 6) and f.get("issue") == "open":
            out.append({"row": t, "field": "stage", "ledger": text(status), "github": "issue open"})
        elif stage < 5 and f.get("pr_state") == "merged":
            out.append({"row": t, "field": "stage", "ledger": text(status), "github": "pr merged"})
        elif stage < 5 and f.get("issue") == "closed":
            out.append({"row": t, "field": "stage", "ledger": text(status), "github": "issue closed"})
        lp, gp = r.get("pr"), f.get("pr")
        if (lp is not None or gp is not None) and text(lp) != text(gp):
            out.append({"row": t, "field": "pr", "ledger": text(lp), "github": text(gp)})
        lo, go = r.get("owner"), f.get("owner")
        if lo not in (None, "") and go not in (None, "") and lo != go:      # '' = no owner (clark-plan #2115: new intake rows carry owner ''), as in kv_pickup_plan and sweep_flags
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


def _no_constant(name):
    raise ValueError("%s is not valid JSON" % name)


def load_json(path):
    """A regular file only (a FIFO would block for ever); NaN and Infinity are refused."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise ValueError("not a regular file")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh, parse_constant=_no_constant)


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
    try:
        if not DAY_RE.fullmatch(day):
            raise ValueError(day)
        datetime.date(int(day[:4]), int(day[5:7]), int(day[8:]))
    except ValueError:
        print("REFUSED: --day must be ASCII YYYY-MM-DD")
        return 2
    not_checked = []
    kvl = (kv_open or kv_ledger.cli_open)("reconcile-daily")
    if kvl is None:
        print("NOT CHECKED: the KV could not be opened")
        return 2
    try:
        rows = kvl.rows()
        if not isinstance(rows, dict):
            raise ValueError("the KV rows are not a table")
        not_checked += [str(x) for x in kvl.failed_lines()]
    except kv_ledger.NotChecked as e:
        print(text(e, LINELEN))
        return 2
    except Exception as e:      # noqa: BLE001
        print("NOT CHECKED: the KV read failed: %s" % (text(e, 120) if str(e) else type(e).__name__))
        return 2
    finally:
        try:
            kvl.close()
        except Exception:      # noqa: BLE001
            pass
    board = None
    try:
        board = (read_board(now) if read_board else shadow_daily.board_from_items(load_json(a.board_json)) if a.board_json else shadow_daily.read_board_live(now))
    except Exception as e:      # noqa: BLE001
        print("NOT CHECKED: the board read failed: %s" % (text(e, 120) if str(e) else type(e).__name__))
    facts = None
    try:
        facts = read_github(sorted(rows, key=tkey)) if read_github else load_json(a.github_json) if a.github_json else None
    except Exception as e:      # noqa: BLE001
        print("NOT CHECKED: the GitHub read failed: %s" % (text(e, 120) if str(e) else type(e).__name__))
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
        print("MISMATCH row %s %s: ledger %s github %s" % (text(m["row"]), m["field"], m["ledger"], m["github"]))
    not_checked = [text(ln, LINELEN) for ln in not_checked]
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
