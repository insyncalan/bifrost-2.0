#!/usr/bin/env python3
"""gh_facts_collect (row 1881): read open PRs through Dum-E READ ops only and write ONE facts file per ticket and head, <ticket>-<head8>.json, for tools/live_gates_write.py --facts and tools/gh_state_write.py --facts.
    python3 tools/gh_facts_collect.py (--prs N[,N...] | --open) [--out-dir DIR] [--write]
Dry by default: prints the facts, writes nothing. --write writes (temp file in the same folder, then os.replace). Default --out-dir: ~/wo/state/gh-facts (expanded when the tool runs).
A file whose head differs from an existing file of the same ticket with a read_at equal or later is REFUSED (listed, nothing written); an existing file that cannot be read is refused too.
A read that is queued, failed, rate limited or raises is that fact NOT CHECKED (the key says "not checked"); the ticket is still written. A PR whose own read failed has no head and is listed, not written.
Reads only: dume pr get, dume commit checks, dume comments list, dume pr list. Never a dume write op, no ledger, nothing outside --out-dir.
Exit 0 = ok, 1 = something refused or not written, 2 = could not run (bad arguments, the open list not read, the folder not usable)."""
import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gh_facts  # noqa: E402

DEFAULT_DIR = "~/wo/state/gh-facts"
READ_OPS = ("pr get", "commit checks", "comments list", "pr list")


class DumeClient:
    """The real client: shells the dume read commands. Every method returns the dume result object, or {"status": "queued"|"failed"} when no final JSON came back; it may raise."""

    def __init__(self, run=subprocess.run, timeout=120):
        self.run, self.timeout = run, timeout

    def _call(self, args):
        assert " ".join(args[:2]) in READ_OPS, "not a read op"
        r = self.run(["dume"] + args + ["--json"], capture_output=True, text=True, timeout=self.timeout)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            return {"status": "queued" if r.returncode == 3 else "failed"}
        return out if isinstance(out, dict) else {"status": "failed"}

    def pr(self, n):
        return self._call(["pr", "get", str(n), "--repo", "code"])

    def checks(self, sha):
        return self._call(["commit", "checks", sha])

    def comments(self, n):
        return self._call(["comments", "list", str(n), "--repo", "code"])

    def open_prs(self):
        return self._call(["pr", "list", "--state", "open", "--repo", "code"])


def _numbers(res):
    d = gh_facts.detail_of(res)
    items = d.get("prs") if isinstance(d, dict) and isinstance(d.get("prs"), list) else d if isinstance(d, list) else None
    if items is None:
        raise ValueError("the open PR list was not read")
    return [x["number"] for x in items if isinstance(x, dict) and isinstance(x.get("number"), int) and not isinstance(x["number"], bool)]


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:   # an errored read is NOT CHECKED, never a pass
        return {"status": "failed", "detail": str(type(e).__name__)}


def collect_one(client, n, read_at):
    """-> (facts or None, why when None). The PR read decides the head; checks need the head."""
    pr = _safe(client.pr, n)
    head = gh_facts.detail_of(pr)
    sha = head.get("head", {}).get("sha") if isinstance(head, dict) and isinstance(head.get("head"), dict) else None
    chk = _safe(client.checks, sha) if isinstance(sha, str) and len(sha) == 40 else None
    f = gh_facts.facts_of(pr, chk, _safe(client.comments, n), read_at)
    if f is None:
        return None, "PR %s: NOT CHECKED: the PR was not read (no head sha)" % n
    if f["ticket"] == gh_facts.NC:
        return None, "PR %s: NOT CHECKED: no 'Row N' in the PR title, the ticket is not known" % n
    return f, None


def _read_at_of(path):
    try:
        v = json.load(open(path)).get("read_at")
    except (OSError, ValueError, AttributeError):
        return None
    return gh_facts._epoch(v)


def stale_why(out_dir, f):
    """-> why text when an existing file of the same ticket records ANOTHER head with a read_at equal or later (or cannot be read), else None."""
    mine = gh_facts._epoch(f["read_at"])
    for p in sorted(Path(out_dir).glob("%s-*.json" % f["ticket"])) if Path(out_dir).is_dir() else []:
        if p.name == "%s-%s.json" % (f["ticket"], f["head8"]):
            continue
        theirs = _read_at_of(p)
        if theirs is None or mine is None or theirs >= mine:
            return "REFUSED: %s: %s records another head with read_at %s (not older than this read): newer head never overwritten" % (f["ticket"], p.name, "not readable" if theirs is None else f["read_at"] if theirs == mine else "later")
    return None


def write_atomic(path, text, replace=os.replace):
    """Temp file in the same folder, then replace. A failure removes the temp file and leaves any existing file as it was."""
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None, client=None, now=None, out=print, replace=os.replace):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs")
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--out-dir")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if bool(a.prs) == bool(a.open):
        print("usage: give --prs N[,N...] or --open", file=sys.stderr)
        return 2
    client = client or DumeClient()
    read_at = (now or (lambda: datetime.datetime.now(datetime.timezone.utc)))().strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        nums = [int(x) for x in a.prs.split(",")] if a.prs else _numbers(_safe(client.open_prs))
    except ValueError as e:
        print("NOT CHECKED: %s" % e, file=sys.stderr)
        return 2
    out_dir = os.path.expanduser(a.out_dir or DEFAULT_DIR)
    if a.write:
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as e:
            print("NOT CHECKED: out dir: %s" % e, file=sys.stderr)
            return 2
    rc = 0
    for n in nums:
        f, why = collect_one(client, n, read_at)
        if f is None:
            out(why)
            rc = 1
            continue
        name = "%s-%s.json" % (f["ticket"], f["head8"])
        nc = ("; not checked: " + ", ".join(f["not_checked"])) if f["not_checked"] else ""
        bad = stale_why(out_dir, f)
        if bad:
            out("%s: %s" % (name, bad))
            rc = 1
        elif not a.write:
            out("%s: dry run, nothing written%s" % (name, nc))
            out(json.dumps(f, indent=1, sort_keys=True))
        else:
            try:
                write_atomic(os.path.join(out_dir, name), json.dumps(f, indent=1, sort_keys=True) + "\n", replace)
                out("%s: written%s" % (name, nc))
            except OSError as e:
                out("%s: NOT CHECKED: not written (%s)" % (name, type(e).__name__))
                rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
