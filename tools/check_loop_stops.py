"""W10-1, the loop-stop-conditions check: every recurring job named in the rules file states an iteration cap, a budget cap and a circuit breaker.

    python3 tools/check_loop_stops.py [FILE]        FILE defaults to docs/loop-stop-conditions.md next to this tools folder

It reads the jobs table of the rules file: one job per line, cells separated by "|" in this order: job, iteration cap, budget cap, circuit breaker, stop signal,
state place (a header line starting "Job" and a "---" line are skipped; leading and trailing "|" are allowed). The jobs the rule names are the five recurring ones:
Build check, Team nudge, QA watch, Half-hour report, Retro. A job FAILS when one of its three cells is empty or only a placeholder ("-", "none", "n/a", "tbd", "?"),
and a named job with no line in the table FAILS as missing. Names are matched without case.
Exit 0: every named job has all three. Exit 1: at least one fails, a "FAIL <job>: <what is missing>" line for each, printed last. Exit 2: the file cannot be read or holds
no jobs table at all (not checked is never a pass).
The budget cap is a RECORDED field only: this script checks that it is written down, nothing here stops or alerts a job on it (the budget cap rule, DEV-RULES-13 R7, is
parked: not binding, not enforced or reported until it is lifted; whether it has been lifted: NOT CHECKED). The values are proposals: this script does not judge them.
LIMIT: it checks the rules file only. That a cron prompt references the file, that a stop signal names a real file or row, and the stop signal and state place cells are NOT
checked (a stop signal or state place left empty passes here)."""
import os
import re
import sys

JOBS = ("Build check", "Team nudge", "QA watch", "Half-hour report", "Retro")
FIELDS = (("iteration cap", 1), ("budget cap", 2), ("circuit breaker", 3))
PLACEHOLDER = re.compile(r"(-+|none|n/a|na|tbd|\?+|todo)\Z", re.I)
DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "loop-stop-conditions.md")


def table(text):
    """-> {lower-case job name: [cells]} for every line with at least 4 cells; header and separator lines are skipped."""
    jobs = {}
    for line in text.splitlines():
        if line.count("|") < 3:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells[0] or re.fullmatch(r"[-:\s]+", cells[0]) or cells[0].lower() == "job":
            continue
        jobs.setdefault(cells[0].lower(), cells)
    return jobs


def check(text):
    """-> (failures, found): failures = ["<job>: <what is missing>", ...] in the order of JOBS; found = how many table lines were read."""
    jobs = table(text)
    out = []
    for name in JOBS:
        cells = jobs.get(name.lower())
        if cells is None:
            out.append(f"{name}: missing, no line for this job in the table")
            continue
        miss = [f for f, i in FIELDS if i >= len(cells) or not cells[i] or PLACEHOLDER.match(cells[i])]
        if miss:
            out.append(f"{name}: missing " + ", ".join(miss))
    return out, len(jobs)


def main(argv=None, stdout=sys.stdout, stderr=sys.stderr):
    path = (argv if argv is not None else sys.argv[1:])
    path = path[0] if path else DEFAULT
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        stderr.write(f"not checked: {path} could not be read ({type(e).__name__})\n")
        return 2
    failures, found = check(text)
    if not found:
        stderr.write(f"not checked: {path} holds no jobs table\n")
        return 2
    if not failures:
        stdout.write(f"ok: {len(JOBS)} jobs, each with an iteration cap, a budget cap and a circuit breaker\n")
        return 0
    for f in failures:
        stdout.write(f"FAIL {f}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
