r"""W10-1, the loop-stop-conditions check: every recurring job in the rules file states all five things: iteration cap, budget cap, circuit breaker, stop signal, state place.

    python3 tools/check_loop_stops.py [FILE]        FILE defaults to docs/loop-stop-conditions.md next to this tools folder

It reads the jobs table of the rules file. Columns are found by their HEADER names (any order, extra columns allowed): "Job", "Iteration cap", "Budget cap", "Circuit breaker",
"Stop signal" and "State" (for example "State lives in"); a header may carry more after the name, for example "Budget cap (recorded only)". EVERY data row under that header is checked (leading and trailing "|" allowed, a "---" line skipped, backticks
kept as written; an escaped "\|" inside a cell is NOT understood: it splits the cell, so the row has one cell too many and FAILS on the cell count). A row FAILS when one of its five cells is empty or only a placeholder ("-", "none", "n/a", "tbd", "?", "todo"), when its cell count differs from the header's, or when its
job name appears twice (case ignored). A header that lacks one of the six columns FAILS as a table. The five jobs the rule names (Build check, Team nudge, QA watch, Half-hour report, Retro)
are only a MUST-EXIST list: one with no row FAILS as missing; any other job in the table is checked like them.
Exit 0: all rows complete. Exit 1: at least one FAIL, a "FAIL <job>: <what is wrong>" line for each, printed last. Exit 2: the file cannot be read or holds no jobs table (not checked is never a pass).
The budget cap is a RECORDED field only: this script checks it is written down, nothing here stops or alerts a job on it (the budget cap rule, DEV-RULES-13 R7, is parked: not binding,
never enforced or reported). The values are proposals: this script does not judge them.
LIMIT: it checks the rules file only. That a cron prompt references the file, and that a stop signal or state place names a real row or file, are NOT checked (only that the cell is filled)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exit_tick  # noqa: E402

MUST_EXIST = ("Build check", "Team nudge", "QA watch", "Half-hour report", "Retro")
COLUMNS = (("job", "Job"), ("iteration cap", "Iteration cap"), ("budget cap", "Budget cap"), ("circuit breaker", "Circuit breaker"), ("stop signal", "Stop signal"), ("state", "State place"))
PLACEHOLDER = re.compile(r"(-+|none|n/a|na|tbd|\?+|todo)\Z", re.I)
DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "loop-stop-conditions.md")


def cells(line):
    """The cells of a table line. Edge pipes are removed only when the line starts with "|" (then one leading and one trailing); without them a trailing "|" means an empty last cell."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
        s = s[:-1] if s.endswith("|") else s
    return [c.strip() for c in s.split("|")]


def column_of(header):
    """-> {key: index} for the six columns found in HEADER (a list of cell texts); a header matches when it STARTS with the column name as a whole word ("Budget capital" is not "Budget cap")."""
    found = {}
    for i, h in enumerate(header):
        h = h.lower().strip()
        for key, _ in COLUMNS:
            if key not in found and re.match(re.escape(key) + r"\b", h):
                found[key] = i
    return found


def check(text):
    """-> (failures, rows): failures = ["<job>: <what is wrong>", ...]; rows = how many data rows were read (0: no jobs table)."""
    out, seen, rows, header = [], {}, 0, None
    for line in text.splitlines():
        if "|" not in line:
            header = None                                   # a line without "|" ends the table
            continue
        c = cells(line)
        if header is None:
            col = column_of(c)
            if "job" in col and len(col) >= 2:               # a header line: the job column and at least one more
                header = (len(c), col)
                for key, label in COLUMNS:
                    if key not in col:
                        out.append(f"table: no {label} column in the header")
            continue
        if re.fullmatch(r"[-:\s|]+", line.strip()):
            continue
        n, col = header
        rows += 1
        job = c[col["job"]] if col["job"] < len(c) else ""
        name = job.strip("` ") or f"(row {rows})"
        if job.lower() in seen:
            out.append(f"{name}: duplicate row")
            continue
        seen[job.lower()] = True
        if len(c) != n:
            out.append(f"{name}: {len(c)} cells, the header has {n}")
            continue
        miss = [label for key, label in COLUMNS[1:] if key in col and (not c[col[key]] or PLACEHOLDER.match(c[col[key]]))]
        if miss:
            out.append(f"{name}: missing " + ", ".join(m.lower() for m in miss))
    for must in MUST_EXIST:
        if rows and must.lower() not in {j.strip("` ") for j in seen}:
            out.append(f"{must}: missing, no row for this job in the table")
    return out, rows


def main(argv=None, stdout=sys.stdout, stderr=sys.stderr):
    path = argv if argv is not None else sys.argv[1:]
    path = path[0] if path else DEFAULT
    try:
        with open(exit_tick.open_regular(path, os.O_RDONLY), encoding="utf-8") as fh:      # a FIFO or a symlink is refused before it can block
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        stderr.write(f"not checked: {path} could not be read ({type(e).__name__})\n")
        return 2
    failures, rows = check(text)
    if not rows:
        stderr.write(f"not checked: {path} holds no jobs table\n")
        return 2
    if not failures:
        stdout.write(f"ok: {rows} jobs, each with an iteration cap, a budget cap, a circuit breaker, a stop signal and a state place\n")
        return 0
    for f in failures:
        stdout.write(f"FAIL {f}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
