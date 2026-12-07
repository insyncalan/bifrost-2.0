#!/usr/bin/env python3
"""gh_facts_collect (row 1881): read open PRs through Dum-E READ ops only and write ONE facts file per ticket and head, <ticket>-<head8>.json, holding {ticket: facts} (the shape tools/live_gates_write.py --facts reads; gh_state, merge and approvals stay inside the ticket's facts).
    python3 tools/gh_facts_collect.py (--prs N[,N...] | --open) [--out-dir DIR] [--write] --repo REPO
Dry by default: prints the facts, writes nothing. --write writes (temp file in the same folder, then os.replace). Default --out-dir: ~/wo/state/gh-facts (expanded when the tool runs).
The ticket of a PR comes from the KV rows (the row whose pr field is the PR number, at KV stage 2 to 6); the 'Row N' of the PR title is only a cross-check. A PR with no such row, a row outside stage 2 to 6, two rows for one PR, or a title that does not agree is NOT CHECKED: listed, not written.
A file whose head differs from an existing file of the same ticket with a read_at equal or later is REFUSED (listed, nothing written); an existing file that cannot be read (an old flat file included) is refused too.
Real dume layouts (detail.pr.head_sha, check_runs with complete flags, comments last-vs-count, pr list complete): see engine/bifrost/gh_facts.py. A checks, comments or open-list read that is not shown complete, or has an unexpected layout, is NOT CHECKED. --repo REPO (REQUIRED since row 2176, no default; 'code' = the clark repo) is passed as `--repo REPO` to every dume read; the facts' `repo` key and gh_state.repo name the repo the facts were read from ('code' = insyncalan/clark, anything else as given, e.g. insyncalan/bifrost-2.0). After the read the PR title must carry the KV row's 'Row N', else NOT CHECKED.
A read that is queued, failed, rate limited or raises is that fact NOT CHECKED (the key says "not checked"); the ticket is still written. A PR whose own read failed has no head and is listed, not written.
With --repo insyncalan/bifrost-2.0 this collector reads bifrost-2.0 PRs through dume. ASSUMED: the layout of pr get, commit checks, comments list and pr list for that repo is the same as clark's. Only pr get on bifrost PR 632 was tested: NOT CHECKED the checks and comments layout for that repo. With --repo code a PR whose title Row differs from the KV row is a clark PR with another Row (the dume repo guard).
CHECK NAMES PER REPO (gh_facts.CHECK_NAMES, keyed by the repo the facts were read from, the value of the facts' repo key): for insyncalan/bifrost-2.0 the check 'engine' is the tests run (recorded as 'Bifrost CI', original name in facts.check_source_names); a bifrost commit with no 'Scan' run leaves approvals.scan NOT CHECKED with the reason. The clark repo keeps 'Tests passed' and 'Scan'. pr_author comes from the 'Built by:' line of the PR body (detail.pr.built_by; exactly one line), else NOT CHECKED with the reason; the GitHub login detail.pr.user_login is kept as pr_login and is never pr_author.
HOW THE REPO IS CHOSEN PER TICKET (read from the code): there is NO per-ticket repo choice. --repo is ONE global value for the whole run (no default, --repo is required); every dume read of every PR in that run goes to it, and the facts' repo key is that value for every ticket written. The KV rows read here are used for their pr and stage fields only; no row['repo'] is read (kv_ledger has no such field), so a run mixing clark and bifrost-2.0 PRs needs two runs. live_gates and gh_state_writer only read the facts' repo key (per-ticket facts field; bifrost-2.0 or anything else = clark default). What protects a wrong-repo read: after the read the PR title 'Row N' must equal the KV row's ticket, else NOT CHECKED and nothing written (a PR number that exists in both repos is caught only because the title Row differs; the same Row in both repos would not be).
--repo is checked before anything runs: re.fullmatch of ^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$, no part (split at '/') starting with '-' or equal to '.', no '..' anywhere, 100 characters at most; else exit 2 with 'NOT CHECKED: --repo must be a repo name such as code or insyncalan/bifrost-2.0'. dume is run with an argv list (no shell), the value is one argv element.
FULL COMMENT LIST (row 1902): when the comments reply shows fewer comments than it counts, the full list is read from the store the reply names (detail.store) through queue_tick.full_list_raw (complete true in reply and store, store length == count, fetched_at not before the request second) and a reply with a next/truncated marker is refused; any failure keeps 'only the last N of M comments were read; full list not read: <reason>'. A client without store_get reads no store.
Reads only: the KV rows, dume pr get, dume commit checks, dume comments list, dume pr list. Never a dume write op, no ledger, nothing outside --out-dir.
Exit 0 = ok, 1 = something refused or not written, 2 = could not run (bad arguments, the open list not read, the folder not usable)."""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gh_facts, kv_ledger  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exit_tick  # noqa: E402      # a FIFO facts file is refused, never opened
import queue_tick  # noqa: E402      # its store reader is the one this collector uses (row 1902)

DEFAULT_DIR = "~/wo/state/gh-facts"
DEFAULT_REPO = "code"
CLARK_REPO = "insyncalan/clark"      # what dume's 'code' repo is (the same string dume_client maps it to); gh_state_writer treats any value but BIFROST_REPO as the clark default
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$")
REPO_MSG = "NOT CHECKED: --repo must be a repo name such as code or insyncalan/bifrost-2.0"
TITLE_RE = re.compile(r"\ARow (0|[1-9][0-9]*)(?:[ :]|\Z)")      # row 2176: exactly 'Row N' then a space, a colon or the end (ASCII digits, no leading zero, no trailing newline)
READ_OPS = ("pr get", "commit checks", "comments list", "pr list")


class DumeClient:
    """The real client: shells the dume read commands. Every method returns the dume result object, or {"status": "queued"|"failed"} when no final JSON came back; it may raise."""

    def __init__(self, run=subprocess.run, timeout=120, repo=DEFAULT_REPO, store_get=queue_tick.default_store_get):
        self.run, self.timeout, self.repo, self.store_get = run, timeout, repo, store_get      # store_get: READ of one tower store object (comments full list, row 1902), never a write

    def _call(self, args):
        assert " ".join(args[:2]) in READ_OPS, "not a read op"
        r = self.run(["dume"] + args + ["--json"], capture_output=True, text=True, timeout=self.timeout)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            return {"status": "queued" if r.returncode == 3 else "failed"}
        return out if isinstance(out, dict) else {"status": "failed"}

    def pr(self, n):
        return self._call(["pr", "get", str(n), "--repo", self.repo])

    def checks(self, sha):
        return self._call(["commit", "checks", sha, "--repo", self.repo])

    def comments(self, n):
        return self._call(["comments", "list", str(n), "--repo", self.repo])

    def open_prs(self):
        return self._call(["pr", "list", "--state", "open", "--repo", self.repo])


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        if "--repo" in message:      # a bad or missing --repo value: the plain message only
            print(REPO_MSG, file=sys.stderr)
            raise SystemExit(2)
        super().error(message)


def repo_arg(v):
    """argparse type: a plain repo name only (code, or owner/name); anything else is refused with exit 2."""
    if len(v) > 100 or not REPO_RE.fullmatch(v) or ".." in v or any(x.startswith("-") or x == "." for x in v.split("/")):
        raise argparse.ArgumentTypeError(REPO_MSG)
    return v


def _numbers(res):
    d = gh_facts.detail_of(res)
    why = gh_facts.pr_list_why(res, d)
    if why:
        raise ValueError(why)
    items = d.get("prs") if isinstance(d, dict) and isinstance(d.get("prs"), list) else d if isinstance(d, list) else None
    if items is None:
        raise ValueError("the open PR list was not read")
    return [x["number"] for x in items if isinstance(x, dict) and isinstance(x.get("number"), int) and not isinstance(x["number"], bool)]


def kv_rows():
    """The real rows reader: {ticket: row dict} from the live KV (read only). Raises when it cannot be read."""
    kvl = kv_ledger.open_live(by="gh-facts-collect")
    try:
        rows = kvl.rows()
        if kvl.failed:
            raise kv_ledger.NotChecked("; ".join(kv_ledger.failed_lines(kvl.failed)))
        return rows
    finally:
        kvl.close()


def ticket_for_pr(rows, n):
    """-> (ticket, why). The ticket of the KV row whose pr field is n, only for engine stage 2 to 4 (row_engine_stage); why = the NOT CHECKED line when none."""
    hit = [t for t, r in rows.items() if isinstance(r, dict) and r.get("pr") not in (None, "") and not isinstance(r.get("pr"), bool) and str(r["pr"]) == str(n)]
    if not hit:
        return None, "PR %s: NOT CHECKED: no KV row has this PR" % n
    if len(hit) > 1:
        return None, "PR %s: NOT CHECKED: %d KV rows have this PR (%s)" % (n, len(hit), ", ".join(sorted(hit)))
    t = hit[0]
    try:
        engine_stage = kv_ledger.row_engine_stage(rows[t], t)[0]
    except kv_ledger.NotChecked as e:
        return None, "PR %s: NOT CHECKED: %s" % (n, e)
    if rows[t]["stage"] not in (2, 3, 4, 5, 6) or engine_stage not in (2, 3, 4):   # row 2104: the engine stage decides too, so a numbering-2 Merged (5) or Released (6) row never matches an open PR
        return None, "PR %s: NOT CHECKED: KV row %s is at KV stage %s, not 2 to 6" % (n, t, rows[t]["stage"])
    return t, None


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:   # an errored read is NOT CHECKED, never a pass
        return {"status": "failed", "detail": str(type(e).__name__)}


def collect_one(client, n, read_at, ticket, repo=DEFAULT_REPO, clock=time.time):
    """-> (facts or None, why when None). The PR read decides the head; checks need the head. ticket = the KV row's ticket; the PR title's Row N must agree."""
    pr = _safe(client.pr, n)
    head = gh_facts.detail_of(pr)
    sha = head["pr"].get("head_sha") if isinstance(head, dict) and isinstance(head.get("pr"), dict) else None
    chk = _safe(client.checks, sha) if isinstance(sha, str) and len(sha) == 40 else None
    repo_name = CLARK_REPO if repo == DEFAULT_REPO else repo
    sg = getattr(client, "store_get", None)
    asked = int(clock())      # the second of the comments request: the store object must be from then or later
    full = (lambda rd: queue_tick.full_list_raw(rd, sg, asked)) if callable(sg) else None
    f = gh_facts.facts_of(pr, chk, _safe(client.comments, n), read_at, repo_name=repo_name, full_list=full)
    if f is None:
        return None, "PR %s: NOT CHECKED: the PR was not read (no head sha)" % n
    prd = head["pr"]
    base = gh_facts._get(prd, "base", "repo", "full_name")
    if isinstance(base, str) and base != repo_name:      # row 2176 AP1: the PR's own base repo (when the reply carries it) must be the repo asked
        return None, "PR %s: NOT CHECKED: the PR base repo is %s, --repo asks for %s" % (n, base, repo_name)
    if f["ticket"] == gh_facts.NC:
        return None, "PR %s: NOT CHECKED: no 'Row N' in the PR title to cross-check KV ticket %s" % (n, ticket)
    if f["ticket"] != ticket:
        if repo == DEFAULT_REPO:
            return None, "PR %s: NOT CHECKED: the PR read through dume is a clark PR with another Row, bifrost-2.0 PRs are not readable through dume (title says Row %s, KV row says %s)" % (n, f["ticket"], ticket)
        return None, "PR %s: NOT CHECKED: PR title says Row %s, KV row says %s" % (n, f["ticket"], ticket)
    if prd.get("number") != n:      # row 2176 AP2: the reply must be for the PR asked
        return None, "PR %s: NOT CHECKED: the reply is for PR %s, not the PR asked" % (n, prd.get("number"))
    tm = TITLE_RE.match(prd.get("title") if isinstance(prd.get("title"), str) else "")
    if not tm or tm.group(1) != ticket:      # row 2176 AP3
        return None, "PR %s: NOT CHECKED: PR title must be exactly 'Row %s' followed by a space, a colon or the end" % (n, ticket)
    f["repo"] = f["gh_state"]["repo"] = base if isinstance(base, str) else repo_name
    return f, None


def _read_at_of(path):
    try:
        d = exit_tick._load(path)
        v = d[os.path.basename(path).split("-")[0]]["read_at"]      # {ticket: facts}; an old flat file has no such key = not readable
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None
    return gh_facts._epoch(v)


def stale_why(out_dir, f):
    """-> why text when an existing file of the same ticket records ANOTHER head with a read_at equal or later (or cannot be read), else None."""
    mine = gh_facts._epoch(f["read_at"])
    for p in sorted(Path(out_dir).glob("%s-*.json" % f["ticket"])) if Path(out_dir).is_dir() else []:
        theirs = _read_at_of(p)
        if theirs is None or mine is None or theirs >= mine:
            if p.name == "%s-%s.json" % (f["ticket"], f["head8"]):      # row 2176 AP4: the same-head file is read too before it is overwritten
                return "REFUSED: %s: %s records this head with read_at %s (not older than this read): never overwritten" % (f["ticket"], p.name, "not readable" if theirs is None else f["read_at"] if theirs == mine else "later")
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


def main(argv=None, client=None, now=None, out=print, replace=os.replace, rows=None, clock=time.time):
    ap = _Parser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs")
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--out-dir")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--repo", type=repo_arg, required=True, help="the dume repo every read goes to (required, no default; code = the clark repo; insyncalan/bifrost-2.0 reads bifrost PRs, layout ASSUMED the same as clark's)")
    a = ap.parse_args(argv)
    if bool(a.prs) == bool(a.open):
        print("usage: give --prs N[,N...] or --open", file=sys.stderr)
        return 2
    client = client or DumeClient(repo=a.repo)
    read_at = (now or (lambda: datetime.datetime.now(datetime.timezone.utc)))().strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        nums = [int(x) for x in a.prs.split(",")] if a.prs else _numbers(_safe(client.open_prs))
    except ValueError as e:
        print("NOT CHECKED: %s" % e, file=sys.stderr)
        return 2
    try:
        kvrows = (rows or kv_rows)()
        if not isinstance(kvrows, dict):
            raise ValueError("not an object")
    except Exception as e:
        print("NOT CHECKED: KV rows not read (%s)" % type(e).__name__, file=sys.stderr)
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
        ticket, why = ticket_for_pr(kvrows, n)
        f = None
        if ticket is not None:
            f, why = collect_one(client, n, read_at, ticket, a.repo, clock)
        if f is None:
            out(why)
            rc = 1
            continue
        name = "%s-%s.json" % (f["ticket"], f["head8"])
        why = f.get("not_checked_why") or {}
        nc = ("; not checked: " + ", ".join(k + (" (%s)" % why[k] if k in why else "") for k in f["not_checked"])) if f["not_checked"] else ""
        bad = stale_why(out_dir, f)
        if bad:
            out("%s: %s" % (name, bad))
            rc = 1
        elif not a.write:
            out("%s: dry run, nothing written%s" % (name, nc))
            out(json.dumps({f["ticket"]: f}, indent=1, sort_keys=True))
        else:
            try:
                write_atomic(os.path.join(out_dir, name), json.dumps({f["ticket"]: f}, indent=1, sort_keys=True) + "\n", replace)
                out("%s: written%s" % (name, nc))
            except OSError as e:
                out("%s: NOT CHECKED: not written (%s)" % (name, type(e).__name__))
                rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
