#!/usr/bin/env python3
"""row_state_stores (row 1930, V7): READ-ONLY lister of the stores of row state outside the KV. No write, no network, no KV.

    python3 tools/row_state_stores.py [--root DIR] [--doc FILE] [EXTRA_FILE ...]

Walks the repo (engine/bifrost, engine/tower, engine/live_kv, tools; tests excluded) and each EXTRA_FILE given by path, and prints one COMPLETE LINE per store:
    store | kind | state held | writer | verdict | reason | file:line
the inventory lines from docs/row-state-stores.md, then a line per file that opens sqlite or writes a json state file (verdict NOT CHECKED: contents not read).
A file that is not a regular file (FIFO, folder, symlink), is over MAX_INPUT bytes, is not UTF-8 or the doc that cannot be parsed = a NOT CHECKED line, never a traceback or a hang.
Exit 0 clean, 1 REFUSED (an inventory line breaks the rule: a cell empty, keep on a primary store, derived or keep with no rebuild source, a retire line with no owner or trigger), 2 anything NOT CHECKED."""
import argparse
import ast
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exit_tick import open_regular, safe_line  # noqa: E402

MAX_INPUT = 2 * 1024 * 1024
SCAN_DIRS = ("engine/bifrost", "engine/tower", "engine/live_kv", "tools")
SQLITE = re.compile(r"import sqlite3|from sqlite3|\bdb\.(?:connect|migrate)\(")
WRITER_TEXT = re.compile(r"open\([^)\n]*,\s*[\"'](?:w|a|x)b?[\"']|os\.fdopen\(|\.write_text\(")
WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"}


def _names(node):
    """-> the attribute and plain names inside an expression"""
    return {n.attr if isinstance(n, ast.Attribute) else n.id for n in ast.walk(node) if isinstance(n, (ast.Attribute, ast.Name))}


def os_writes(text):
    """True when the python text calls os.replace or os.rename, or os.open with a write flag (a flag given as a name is followed to its assignments;
    a flag expression that cannot be followed counts as a write, fail closed). Comments and strings are not code. SyntaxError/ValueError when the text does not parse (NOT CHECKED)."""
    tree = ast.parse(text)
    assigned = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.value is not None:
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(t, ast.Name):
                    assigned.setdefault(t.id, []).append(n.value)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "os"):
            continue
        if n.func.attr in ("replace", "rename"):
            return True
        if n.func.attr == "open":
            flags = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "flags"), None)
            if flags is None:
                continue
            seen, todo, names = set(), [flags], set()
            while todo:
                names |= _names(todo.pop())
                for nm in list(names - seen):
                    seen.add(nm)
                    todo += assigned.get(nm, [])
            if names & WRITE_FLAGS:
                return True
            if not any(x.startswith("O_") for x in names):
                return True
    return False


class WriterPattern:
    """the writer scan: the old text forms (open w/a/x, os.fdopen, write_text) or an os.open write / os.replace / os.rename in the code (row 2239)"""

    @staticmethod
    def search(text):
        if WRITER_TEXT.search(text):
            return True
        if "os." not in text:
            return False
        return os_writes(text)


WRITER = WriterPattern()
TEXT = (".py", ".md", ".json", ".jsonl", ".txt", ".sh", ".yml", ".yaml", ".sql", ".js", ".mjs")
KINDS = {"primary", "derived", "dead copy", "process state, keyed by ticket", "read-only copy of GitHub", "not row state", "NOT CHECKED"}
VERDICTS = {"keep read-only", "retire", "convert", "not row state", "NOT CHECKED"}
NC = "NOT CHECKED"


def read_text(path):
    """the text of a regular file of at most MAX_INPUT bytes; OSError or ValueError otherwise (never blocks, never follows a symlink)"""
    fd = open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= MAX_INPUT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return data.decode("utf-8")
            data += chunk
        raise ValueError("over %d bytes" % MAX_INPUT)
    finally:
        os.close(fd)


def files(root, extra=()):
    """-> [(relative name, path)]: the .py files of SCAN_DIRS (no tests folder, no symlink; not this file, which holds the patterns) and the extra paths"""
    out = []
    for d in SCAN_DIRS:
        for r, ds, fs in os.walk(os.path.join(root, d)):
            ds[:] = sorted(x for x in ds if x != "tests" and not os.path.islink(os.path.join(r, x)))
            out += [(os.path.relpath(os.path.join(r, f), root), os.path.join(r, f)) for f in sorted(fs) if f.endswith(".py")]
    return [o for o in out if o[0] != "tools/row_state_stores.py"] + [(x, x) for x in extra]


def scan(root, extra=(), pattern=SQLITE, need_json=False):
    """-> (sorted relative names whose text matches pattern, [NOT CHECKED line] for a file that could not be read)"""
    found, nc = [], []
    for name, path in files(root, extra):
        try:
            t = read_text(path)
        except (OSError, ValueError, RecursionError, SyntaxError, MemoryError) as e:
            nc.append("NOT CHECKED: %s: %s" % (safe_line(name), safe_line(type(e).__name__)))
            continue
        try:
            hit = pattern.search(t)
        except (ValueError, RecursionError, SyntaxError, MemoryError) as e:
            nc.append("NOT CHECKED: %s: %s" % (safe_line(name), safe_line(type(e).__name__)))
            continue
        if hit and (not need_json or "json" in t):
            found.append(name)
    return sorted(found), nc


def name_mentions(root, name):
    """files of the repo (not tests, not tower-patch, not .git) whose text names `name` -> (sorted names, [NOT CHECKED line])"""
    found, nc = [], []
    for r, ds, fs in os.walk(root):
        ds[:] = sorted(x for x in ds if x not in ("tests", "tower-patch", ".git", "__pycache__", "node_modules") and not os.path.islink(os.path.join(r, x)))
        for f in (x for x in fs if x.endswith(TEXT)):
            p = os.path.join(r, f)
            try:
                if name in read_text(p):
                    found.append(os.path.relpath(p, root))
            except (OSError, ValueError, RecursionError):
                nc.append("NOT CHECKED: %s" % safe_line(os.path.relpath(p, root)))
    return sorted(found), nc


def parse_tables(text):
    """-> {first header cell: [{header: cell}]} for every markdown table of the text"""
    out, head = {}, None
    for ln in text.splitlines():
        if not ln.startswith("|"):
            head = None
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        if head is None:
            head = cells
            out[cells[0]] = []
        elif not set(ln) <= set("|- "):
            out[head[0]].append(dict(zip(head, cells + [""] * (len(head) - len(cells)))))
    return out


def problems(tables):
    """-> list of rule breaks of the inventory (an empty list = clean)"""
    p = []
    for r in tables.get("store", []):
        n = r["store"][:40]
        if any(not v for v in r.values()):
            p.append("%s: an empty cell" % n)
        if r["kind"] not in KINDS or r["verdict"] not in VERDICTS:
            p.append("%s: kind or verdict is not one of the known words" % n)
        if r["kind"] in ("derived", "read-only copy of GitHub") and r["rebuild source"] in (NC, "none"):
            p.append("%s: derived with no rebuild source" % n)
        if r["verdict"] == "keep read-only" and (r["kind"] in ("primary", "dead copy") or r["rebuild source"] in (NC, "none")):
            p.append("%s: keep needs a derived read-only view with a rebuild source" % n)
        if r["kind"] == "primary" and r["verdict"] not in ("retire", "convert"):
            p.append("%s: a primary store is retire or convert" % n)
        if r["verdict"] == "retire" and NC in (r["owner"], r["trigger"]):
            p.append("%s: a retire line needs an owner and a trigger" % n)
    return p


def line(name, kind, holds, writer, verdict, reason, where):
    return " | ".join(safe_line(x) for x in (name, kind, holds, writer, verdict, reason, where))


def main(argv=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--doc", default=None)
    ap.add_argument("extra", nargs="*")
    a = ap.parse_args(argv)
    doc = a.doc or os.path.join(a.root, "docs", "row-state-stores.md")
    bad, rc = [], 0
    try:
        tables = parse_tables(read_text(doc))
        for r in tables.get("store", []):
            out(line(r["store"], r["kind"], r["state held"], r["writer"], r["verdict"], r["reason"], r["file:line"]))
        bad = problems(tables) if tables.get("store") else ["no inventory table"]
    except (OSError, ValueError, RecursionError, KeyError) as e:
        out("NOT CHECKED: the inventory %s: %s" % (safe_line(os.path.basename(doc)), safe_line(type(e).__name__)))
        rc = 2
    for what, kind, pat, nj in (("opens sqlite", NC, SQLITE, False), ("writes a json state file", "process state, keyed by ticket", WRITER, True)):
        found, nc = scan(a.root, a.extra, pat, nj)
        for n in found:
            out(line(n, kind, NC + ": contents not read", n, NC, "scanner: this file %s" % what, n))
        for n in nc:
            out(n)
        rc = 2 if nc else rc
    for b in bad:
        out("REFUSED: " + safe_line(b))
    return 1 if bad else rc


if __name__ == "__main__":
    sys.exit(main())
