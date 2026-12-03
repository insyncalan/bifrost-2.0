r"""W10-2, the builder-goal check: lists every goal line of docs/builder-goals.md and fails a row whose goal cannot be checked.

    python3 tools/check_goal_lines.py [FILE]        FILE defaults to docs/builder-goals.md next to this tools folder

Columns are found by header name (any order, extra columns allowed; a header may carry more after the name): "Seat", "Claude Code", "Goal line", "Done when" and "Turn cap".
A row FAILS when: the seat appears twice (case ignored); a cell is empty or a placeholder; the version is not like 2.1.325 (or "any"); the goal line, with its backticks removed, does not start with "/goal ",
is not one line of at most 300 characters, or does not say "stop after N turns" with N the same whole number as the Turn cap cell (1 to 200); the Done-when cell holds no command in backticks and no
word "exits 0", "MERGED", "merged" or "passes" to name the end. A path in a backticked Done-when command like tools/x.py must exist when its first folder is one of this repository's folders (paths into other repositories, such as dev/..., are NOT checked here). The file must also say that the goal is TYPED in the session and that a relayed message does not set it.
Output: one "goal <seat> (<version>): <goal line>" line per good row, then "FAIL <seat>: <what is wrong>" lines.
Exit 0: all rows good. Exit 1: at least one FAIL. Exit 2: the file cannot be read or holds no goals table (not checked is never a pass).
LIMIT: it checks the written lines only. That /goal exists on a given Claude Code version, and that a line was typed into the session, are NOT checked."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exit_tick  # noqa: E402

COLUMNS = (("seat", "Seat"), ("claude code", "Claude Code"), ("goal line", "Goal line"), ("done when", "Done when"), ("turn cap", "Turn cap"))
PLACEHOLDER = re.compile(r"(-+|none|n/a|na|tbd|\?+|todo)\Z", re.I)
VERSION = re.compile(r"([0-9]+\.[0-9]+\.[0-9]+|any)\Z")
STOP = re.compile(r"stop after ([0-9]+) turns?\b", re.I)
END = re.compile(r"exits? 0|\bmerged\b|\bpasses\b", re.I)
DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "builder-goals.md")
MAX_LINE = 300
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL_PATH = re.compile(r"(?<![\w/.~-])((?:[\w.-]+/)+[\w.-]+\.(?:py|mjs|sh))\b")


def cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
        s = s[:-1] if s.endswith("|") else s
    return [c.strip() for c in s.split("|")]


def column_of(header):
    found = {}
    for i, h in enumerate(header):
        h = h.lower().strip()
        for key, _ in COLUMNS:
            if key not in found and re.match(re.escape(key) + r"\b", h):
                found[key] = i
    return found


def missing_paths(done, root=ROOT):
    """tool paths in the backticked commands of a Done-when cell whose first folder is in this repository but whose file is not"""
    out = []
    for cmd in re.findall(r"`([^`]*)`", done):
        for path in TOOL_PATH.findall(cmd):
            if os.path.isdir(os.path.join(root, path.split("/")[0])) and not os.path.isfile(os.path.join(root, path)):
                out.append(path)
    return out


def check(text):
    """-> (goals, failures): goals = [(seat, version, goal line)] of the good rows; failures = ["<seat>: <what is wrong>", ...]. No goals table: both empty and rows 0 is the caller's not-checked."""
    goals, bad, seen, header, rows = [], [], set(), None, 0
    for line in text.splitlines():
        if "|" not in line:
            header = None
            continue
        c = cells(line)
        if header is None:
            col = column_of(c)
            if "seat" in col and len(col) >= 2:
                header = (len(c), col)
                bad += ["table: no %s column in the header" % label for key, label in COLUMNS if key not in col]
            continue
        if re.fullmatch(r"[-:\s|]+", line.strip()):
            continue
        n, col = header
        rows += 1
        seat = c[col["seat"]] if col["seat"] < len(c) else ""
        name = seat.strip("` ") or "(row %d)" % rows
        if seat.lower() in seen:
            bad.append("%s: duplicate row" % name)
            continue
        seen.add(seat.lower())
        if len(c) != n:
            bad.append("%s: %d cells, the header has %d" % (name, len(c), n))
            continue
        miss = [label.lower() for key, label in COLUMNS[1:] if key in col and (not c[col[key]] or PLACEHOLDER.match(c[col[key]]))]
        if miss:
            bad.append("%s: missing %s" % (name, ", ".join(miss)))
            continue
        errs = []
        ver, goal = c[col["claude code"]] if "claude code" in col else "", c[col["goal line"]].replace("`", "").strip() if "goal line" in col else ""
        if "claude code" in col and not VERSION.match(ver):
            errs.append("the Claude Code version %r is not like 2.1.325" % ver)
        if "goal line" in col:
            if not goal.startswith("/goal "):
                errs.append("the goal line does not start with '/goal '")
            if len(goal) > MAX_LINE:
                errs.append("the goal line is %d characters, the limit is %d" % (len(goal), MAX_LINE))
            m = STOP.search(goal)
            cap = c[col["turn cap"]] if "turn cap" in col else ""
            if not m:
                errs.append("the goal line has no 'stop after N turns'")
            elif not (cap.isascii() and cap.isdigit() and 1 <= int(cap) <= 200 and int(cap) == int(m.group(1))):
                errs.append("the Turn cap %r is not the goal line's %s turns (a whole number from 1 to 200)" % (cap, m.group(1)))
        if "done when" in col:
            done = c[col["done when"]]
            if "`" not in done or not END.search(done):
                errs.append("the Done-when cell names no command in backticks and no end (exits 0, merged, passes)")
        if "done when" in col:
            errs += ["the Done-when command path %s does not exist" % p for p in missing_paths(c[col["done when"]])]
        if errs:
            bad += ["%s: %s" % (name, e) for e in errs]
        else:
            goals.append((name, ver, goal))
    if rows and not re.search(r"typed", text, re.I) or rows and not re.search(r"relayed", text, re.I):
        bad.append("file: it must say that the goal is TYPED in the session and that a relayed message does not set it")
    return goals, bad, rows


def main(argv=None, stdout=sys.stdout, stderr=sys.stderr):
    path = argv if argv is not None else sys.argv[1:]
    path = path[0] if path else DEFAULT
    try:
        with open(exit_tick.open_regular(path, os.O_RDONLY), encoding="utf-8") as fh:      # a FIFO or a symlink is refused before it can block
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        stderr.write("not checked: %s could not be read (%s)\n" % (path, type(e).__name__))
        return 2
    goals, bad, rows = check(text)
    if not rows:
        stderr.write("not checked: %s holds no goals table\n" % path)
        return 2
    for seat, ver, goal in goals:
        stdout.write("goal %s (%s): %s\n" % (seat, ver, goal))
    for b in bad:
        stdout.write("FAIL %s\n" % b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
