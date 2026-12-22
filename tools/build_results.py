#!/usr/bin/env python3
"""build_results (G11 N3a): makes the results file that tools/build_progress_tick.py --results reads, from the stage clock events, the DoD lines of the ticket bodies and the junit.xml that
tools/qa_server/qa_junit.py (row N3c) writes into the QA run folder RUNS/<pr>-<head8>/. Read only: it never runs a test or any code of a PR.

    python3 tools/build_results.py --events FILE --bodies FILE [--runs DIR] [--history FILE] [--out FILE] [--write]
    python3 tools/build_results.py --print-cron --state-dir DIR [--python P] [--checkout D] [--logs-dir D] [--runs D]

Per ticket at stage 2 (KV read only): hour and since = the latest clock event of engine/rules/sweep.json clocks["2"] in --events; named = the DoD lines of the body in --bodies (exit_facts._named);
results = pass | fail | missing per named test from RUNS/<pr>-<head8>/junit.xml (pr = row["pr"], head = row["gh_state"]["head_sha"]); the junit root must carry head and ref of that ticket.
history = the counts logged at EARLIER hours of the same window (--history FILE {ticket: {"since", "by_hour"}}); a new since starts a new window; the current hour's count is never in history.
A ticket this tool cannot read in full is left out and listed NOT CHECKED, never a count and never a pass. Every input is hostile: regular files only, at most MAX_INPUT bytes.
Dry is the default: nothing is written. --write (needs --out and --history) writes both by temp file and os.replace, mode 0600; a run with 0 entries rewrites an existing --out as {} (row 2172: no stale entry stays; no file yet = nothing written), --out and --history must not be the same path (NOT CHECKED, nothing written), a run that cannot write prints a STALE line (file age by mtime, old hour), by_hour keeps at most MAX_HOURS (2000) newest hours below the current hour.
Output: one `NOT CHECKED: ticket <t>: <why>` line per ticket left out, then `build_results tickets=<n> entries=<n> not_checked=<n> written=<path or ->`.
Exit 0 = every entry made (or no ticket at stage 2), 2 = anything NOT CHECKED, a bad argument, an unreadable input or REFUSED.
A row with a row-N branch and no pr (pr null, no head on the row) takes its head from the injected head_reader(ticket, row) (main(head_reader=...)); the KV row is never the source. The default is None: such a row is NOT CHECKED
("branch head not read: no head reader wired"); an unreadable head is NOT CHECKED "branch head not read: <why>" (row 2288). The cron entry (the __main__ block) wires the live head source: tools/head_source.live_reader over the Dum-E commit.get READ op through engine/bifrost/head_source.as_head_reader (clark-plan #2143); no gh call. With --head-source (row 2128 part 2) the same live head source is wired for a run by hand; --repo (default insyncalan/bifrost-2.0) names its repo and, when given, replaces the reader the cron entry pre-wires. Called as a function with no --head-source, no --repo and no injected head_reader no live source is wired (NOT CHECKED); the cron entry and the command line always wire one. Its results come from RUNS/row-<t>-<head8>/junit.xml (root ref row-<t>); no folder = NOT CHECKED "no run started on that head" (no entry, never count 0).
A PR row or a branch-only row whose run folder is absent is NOT CHECKED "no run started on that head" (row 2288, NoRunFolder), told apart from a head that was not read.
If the row carries a branch field it must be row-<t>, else NOT CHECKED; a row with no branch field is read through the head_reader alone.
--repos FILE (row 2312, with --head-source): the repos.json of tools/pickup_inputs.py; each branch-only row is read from the repo it names ("code" = insyncalan/clark); a row with no entry or an unknown name is NOT CHECKED "branch head not read: repo not told" and nothing is read; --repo wins for every row. The cron line is unchanged (one default repo).
--write also makes the --runs folder when absent.
LIMIT: not run against the live KV, GitHub, Dum-E or the tower crontab (NOT CHECKED)."""
import argparse
import json
import os
import re
import shlex
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import build_progress_tick  # noqa: E402
import exit_facts  # noqa: E402
import exit_tick  # noqa: E402
import sweep_tick  # noqa: E402
from exit_tick import safe_line  # noqa: E402
from bifrost import build_progress, kv_ledger, sweep_runner  # noqa: E402

DEFAULT_RUNS = "/home/creaite/bifrost2/qa-runs/facts"
JUNIT = "junit.xml"
MAX_JUNIT = 8 * 1024 * 1024
MAX_DEPTH = 100
SUMMARY = "build_results tickets=%s entries=%s not_checked=%s written=%s"
NO_COUNTS = SUMMARY % ("-", "-", "-", "-")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
PR_TEXT = re.compile(r"[0-9]{1,10}\Z")
MODULE = re.compile(r"test_[A-Za-z0-9_]+\Z")
BAD_CHILD = ("failure", "error", "skipped")
NO_HEAD = "branch head not read: "
NO_RUN = "no run started on that head"

class Cannot(Exception):
    """this ticket is left out; the text is the why of its NOT CHECKED line"""

class HeadNotRead(Exception):
    """a head_reader raises this with the reason; the NOT CHECKED line names it (row 2288 AP2)"""


class NoBranch(HeadNotRead):
    """row 2311: the reason is 'no branch row-N (Dum-E answered <code>)'; the line carries it as it is, without the 'branch head not read' words"""

class NoRunFolder(Cannot):
    """the run folder itself is absent (no run started on that head); a folder that exists without junit.xml is a plain Cannot"""

def _walk_depth(root):
    stack = [(root, 1)]
    while stack:
        el, d = stack.pop()
        if d > MAX_DEPTH:
            return True
        stack.extend((c, d + 1) for c in el)
    return False

def read_junit(runs, pr, head, name=None):
    name = name or "%s-%s" % (pr, head[:8])
    folder = os.path.join(runs, name)
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        if not os.path.isdir(runs):      # a wrong or absent --runs is NOT CHECKED, never "no test ran" (Hawkeye, #995)
            raise Cannot("the QA runs folder %s does not exist" % runs) from None
        raise NoRunFolder("%s: no junit.xml in the QA run folder %s" % (NO_RUN, name)) from None
    except OSError as e:
        raise Cannot("junit file %s: the run folder cannot be read (%s)" % (JUNIT, type(e).__name__)) from None
    if not stat.S_ISDIR(st.st_mode):
        raise Cannot("junit file %s: the run folder is a symlink or not a folder" % JUNIT)
    try:
        fd = exit_tick.open_regular(os.path.join(folder, JUNIT), os.O_RDONLY)
    except FileNotFoundError:
        raise Cannot("no junit.xml in the QA run folder %s" % name) from None
    except OSError:
        raise Cannot("junit file %s: not a regular file" % JUNIT) from None
    try:
        data = b""
        while len(data) <= MAX_JUNIT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_JUNIT:
        raise Cannot("junit file %s: over %d bytes" % (JUNIT, MAX_JUNIT))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Cannot("junit file %s: not UTF-8" % JUNIT) from None
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
        raise Cannot("junit file %s: has a DOCTYPE or ENTITY, refused before any parse" % JUNIT)
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, MemoryError, RecursionError):
        raise Cannot("junit file %s: not well-formed xml" % JUNIT) from None
    if _walk_depth(root):
        raise Cannot("junit file %s: nested deeper than %d" % (JUNIT, MAX_DEPTH))
    if root.tag != "testsuites":
        raise Cannot("junit file %s: the root is not testsuites" % JUNIT)
    got = root.get("head")
    if got is None:
        raise Cannot("junit file %s: the root has no head" % JUNIT)
    if got != head:
        raise Cannot("junit file is for head %s but the ticket head is %s" % (got[:8], head[:8]))
    if root.get("ref") != pr:
        raise Cannot("junit file %s: ref is %s but the row's pr is %s" % (JUNIT, str(root.get("ref"))[:20], pr))
    return root

def results_of(root, named):
    """PURE. junit root, named ids -> {id: "pass" | "fail" | "missing"}. A testcase with classname test_x.Class, engine.tests.test_x.Class or tests.test_x and name test_y is tests/test_x.py::test_y;
    a failure, error or skipped child, or any such testcase among two of one id, is fail; a named id with no testcase is missing."""
    seen = {}
    for tc in root.iter("testcase"):
        mod = next((s for s in (tc.get("classname") or "").split(".") if MODULE.match(s)), None)
        if mod is None or not tc.get("name"):
            continue
        i = "tests/%s.py::%s" % (mod, tc.get("name"))
        seen[i] = seen.get(i, True) and not any(c.tag in BAD_CHILD for c in tc)
    return {i: ("missing" if i not in seen else "pass" if seen[i] else "fail") for i in named}

def clock_of(sweep, events, now):
    names = sweep["clocks"]["2"]
    ts = [e["ts"] for e in events if e["event"] in names]
    hour = sweep_runner.hour_of(sweep, {"stage": 2, "events": events}, now)
    if not ts or hour is None:
        raise Cannot("no stage 2 clock event in the events file")
    return hour, max(ts)

def branch_head(head_reader, t, row):
    """the head of the row-N branch from the injected head_reader(ticket, row) -> 40-hex; None, a raise or anything else is Cannot (NOT CHECKED, never a pass). The KV row is not a source."""
    if head_reader is None:
        raise Cannot(NO_HEAD + "no head reader wired")
    try:
        head = head_reader(t, row)
    except NoBranch as e:
        raise Cannot(str(e)[:200]) from None
    except HeadNotRead as e:
        raise Cannot(NO_HEAD + str(e)[:200]) from None
    except Exception as e:      # noqa: BLE001
        raise Cannot(NO_HEAD + type(e).__name__) from None
    if not isinstance(head, str) or not SHA40.match(head):
        raise Cannot(NO_HEAD + "the reader gave no 40-hex head")
    return head

MARKED_WHY = "marked "      # the start of exit_facts._named's reason for a NOT CHECKABLE HERE line (row 2356)


def one_ticket(t, row, sweep, events, bodies, runs, now, head_reader=None):
    pr, gs = row.get("pr"), row.get("gh_state")
    head = gs.get("head_sha") if isinstance(gs, dict) else None
    branch_only = pr is None and not (isinstance(head, str) and SHA40.match(head))
    pr = str(pr) if isinstance(pr, (int, str)) and not isinstance(pr, bool) else None
    if branch_only:
        if "branch" in row and row["branch"] != "row-%s" % t:
            raise Cannot("the row's branch is not row-%s" % t)      # a row with no branch field still works: the reader names the head
        head = branch_head(head_reader, t, row)
    elif pr is None or not PR_TEXT.match(pr) or not isinstance(head, str) or not SHA40.match(head):
        raise Cannot("no pr or head on the row")
    hour, since = clock_of(sweep, events.get(t, []), now)
    try:
        if t not in bodies:
            raise exit_facts.NotChecked("no body")
        unchecked = []
        named = exit_facts._named(bodies[t], unchecked)
    except exit_facts.NotChecked:
        raise Cannot("the ticket body names no test") from None
    other = [u for u in unchecked if not u["why"].startswith(MARKED_WHY)]
    if other:      # row 2356: a skipped line that is NOT a NOT CHECKABLE HERE marker (an id over 300 characters) is UNCHECKED: never a green row on the rest, the ticket gets no entry
        raise Cannot("UNCHECKED: %d DoD line(s) skipped (%s)" % (len(unchecked), other[0]["why"]))
    extra = {"unchecked": len(unchecked)} if unchecked else {}      # row 2356: marker lines are declared live checks (every ticket ends with one): the entry is for the named tests only, with the count; a skipped line is never named, so never passed
    if branch_only:
        # no pr, so no run folder is named by a pr: row-<t>-<head8> with ref row-<t>
        ref = "row-%s" % t
        root = read_junit(runs, ref, head, name="%s-%s" % (ref, head[:8]))      # an absent folder raises NoRunFolder: NOT CHECKED "no run started on that head", no entry (PM ruling 10:40)
        return dict({"named": named, "results": results_of(root, named), "hour": hour, "since": since, "head": head, "branch": ref}, **extra)
    return dict({"named": named, "results": results_of(read_junit(runs, pr, head), named), "hour": hour, "since": since, "head": head}, **extra)

def load_history(path):
    try:
        v = exit_tick._load(path)
    except FileNotFoundError:
        return {}
    if not isinstance(v, dict):
        raise ValueError("the history file must hold a json object")
    good = {}
    for t, h in v.items():
        by = h.get("by_hour") if isinstance(h, dict) else None
        if isinstance(by, dict) and isinstance(h.get("since"), int) and not isinstance(h["since"], bool) and all(
                isinstance(k, str) and k.isascii() and k.isdigit() and isinstance(c, int) and not isinstance(c, bool) for k, c in by.items()):
            good[t] = {"since": h["since"], "by_hour": dict(by)}
    return good

MAX_HOURS = 2000      # row 2172: at most this many by_hour keys are kept per ticket (the newest hours)
MAX_KEY = 12      # a by_hour key longer than this is not an hour (also keeps int() off a huge digit string)

def next_history(old, ticket, since, hour, count):
    cur = old.get(ticket)
    by = dict(cur["by_hour"]) if cur is not None and cur["since"] == since else {}
    by = {k: v for k, v in by.items() if len(k) <= MAX_KEY and int(k) < hour}      # row 2172: a key at or after this hour is not history of an earlier hour
    for k in sorted(by, key=int)[:max(0, len(by) - (MAX_HOURS - 1))]:
        del by[k]      # row 2172: the cap keeps the newest hours; the current hour is added below
    hist = [by[k] for k in sorted(by, key=int)]
    by[str(hour)] = count
    return hist, {"since": since, "by_hour": by}

def stale_line(path, now):
    """row 2172: when a --write run cannot rewrite the results file, one STALE line names the file's age (mtime) and the old hour(s) it still holds; None when there is no such file."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    age = max(0, now - int(st.st_mtime))
    try:
        v = exit_tick._load(path)
        hours = sorted({e["hour"] for e in v.values() if isinstance(e, dict) and isinstance(e.get("hour"), int) and not isinstance(e["hour"], bool)}) if isinstance(v, dict) else []
        old = ",".join(str(h) for h in hours[:10]) if hours else "none"
    except (OSError, ValueError, RecursionError):
        old = "not read"
    return "STALE: %s was not rewritten, it is %d s old (mtime), old hour %s" % (path, age, old)

def refused(path):
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False

def live_body_reader():
    """row 2351: t -> the stored body text of ticket t or None, through the Dum-E store reader of tools/pickup_inputs.py (the live tower reader; not run in tests)"""
    import pickup_inputs
    live = pickup_inputs.Live()

    def read(t):
        d = live.doc(t)
        return d["body"] if isinstance(d, dict) and isinstance(d.get("body"), str) else None
    return read


def body_tickets(rows, tickets):
    """PURE. The tickets whose stored body --refresh-bodies reads: the stage 2 rows this run counts AND the rows at stage 3 (QA). A row the merged_catchup route moved 1 -> 3 never was at stage 2, so bodies.json never got its body and qa_facts_make said `no ticket body` (WO-M74322). Stage 1, 4, 5, 6 and a key that is not a plain number are left alone; a row engine_view refuses is skipped (the stage 2 pass already says it). -> sorted ticket numbers as text."""
    got = set(tickets)
    for t, r in (rows or {}).items():
        if not (isinstance(r, dict) and isinstance(t, str) and t.isascii() and t.isdigit()):
            continue
        try:
            if kv_ledger.engine_view(r)[0] == 3:
                got.add(t)
        except kv_ledger.NotChecked:
            continue
    return sorted(got, key=int)


def refresh_bodies(a, tickets, bodies, body_reader, out):
    """row 2351: merge the stored body of each stage-2 or stage-3 ticket (body_tickets) into `bodies` (and, with --write, into the --bodies file, whole; without --write one would-write line and nothing written). A body that cannot be read keeps its old entry and is one NOT CHECKED line; nothing is ever dropped. -> True when anything is NOT CHECKED."""
    bad = False
    for t in tickets:
        try:
            body = body_reader(t)
        except Exception:      # noqa: BLE001
            body = None
        if isinstance(body, str):
            bodies[t] = body
            continue
        bad = True
        out("NOT CHECKED: ticket %s: the stored body was not read, the %s is kept" % (t, "old entry" if t in bodies else "file without an entry"))
    if not a.write:      # Romanoff ruling M69786: the file is rewritten ONLY with --write; without it one line says what would be written and nothing is written
        out("would write: bodies file %s (%d entries)" % (os.path.basename(a.bodies), len(bodies)))
        return bad
    try:
        write_atomic(a.bodies, bodies)
    except OSError as e:
        bad = True
        out("NOT CHECKED: the bodies file %s was not written (%s), the old file is kept" % (os.path.basename(a.bodies), type(e).__name__))
    return bad


def write_atomic(path, obj):
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix="." + os.path.basename(path) + ".")
        try:
            os.fchmod(fd, 0o600)
            data = (json.dumps(obj, sort_keys=True, indent=1) + "\n").encode("utf-8")
            while data:
                data = data[os.write(fd, data):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass

def cron_lines(a):
    state = a.state_dir
    logs = a.logs_dir or os.path.join(state, "logs")
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "build_results.py")
    q = shlex.quote
    j = lambda n: q(os.path.join(state, n))      # noqa: E731
    cmd = "%s %s --events %s --bodies %s --runs %s --history %s --out %s" % (q(a.python), q(tool), j("sweep-events.json"), j("bodies.json"), q(a.runs or DEFAULT_RUNS), j("build-history.json"), j("build-results.json"))
    if getattr(a, "head_source", False):
        cmd += " --head-source"      # row 2128 part 2: the live head of row-<ticket> through Dum-E (read only)
    return ["# once, by hand, before installing the line below: mkdir -p %s" % q(logs),
            "2-57/5 * * * * flock -n %s timeout -k 10 120 %s >> %s 2>&1" % (j("build-results.cron.lock"), cmd, q(os.path.join(logs, "build-results.out")))]


def repo_of_row(repos, ticket):
    """row 2312: -> the Dum-E repo name of the ticket from repos.json ({ticket: name}, written by tools/pickup_inputs.py, whose ALLOWED_REPOS and CLARK_REPO are the one rule), or None = not told. "code" is the clark repo, read as insyncalan/clark."""
    import pickup_inputs as pi
    name = repos.get(str(ticket)) if isinstance(repos, dict) else None
    if not isinstance(name, str) or name not in pi.ALLOWED_REPOS:
        return None
    return "insyncalan/clark" if name == pi.CLARK_REPO else name


def load_repos(path):
    """row 2312: the repos.json file -> dict, or {} (every row then says "repo not told") when it cannot be read or is not a JSON object"""
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


_BODIES = {}      # the --bodies file as _main read it (filled in place before the rows are read): the only per-row repo data this tool already has when no --repos file is given


def repo_from_body(bodies, ticket):
    """-> (repo name for Dum-E, True) when the stored body of the ticket has ONE `Repo: clark` / `Repo: bifrost-2.0` line (the pickup_inputs rule; "clark" is read as insyncalan/clark), else (None, False) = repo not told"""
    import pickup_inputs as pi
    body = bodies.get(str(ticket)) if isinstance(bodies, dict) else None
    if not isinstance(body, str):
        return None, False
    lines = pi.REPO_LINE.findall(pi.outside_fences(body))
    if len(lines) != 1 or lines[0] not in pi.REPO_VALUES:
        return None, False
    name = pi.REPO_VALUES[lines[0]]
    return ("insyncalan/clark" if name == pi.CLARK_REPO else name), True


def live_head_reader(repo=None, source=None, wo=None, repos=None, bodies=None):
    """Row 2288 AP1 + row 2128 part 2: head_reader(ticket, row) over Dum-E commit.get (READ only, no gh). source = a reader(repo, branch) for tests, none = the tower's Dum-E (tools/head_source.live_reader(wo)); repo default insyncalan/bifrost-2.0.
    Row 2312: repos = {ticket: Dum-E repo name} (pickup_inputs repos.json) reads each row from its own repo; a row it does not tell raises HeadNotRead("repo not told") and nothing is read; an explicit repo wins for every row.
    Defect (clark rows 422): with no repo and no repos, bodies = {ticket: stored body} names the repo of a row by its `Repo:` line (clark -> insyncalan/clark); a row whose body names none keeps the old default insyncalan/bifrost-2.0 and, if its head cannot be read, the NOT CHECKED reason adds "repo not told" (never an error of its own).
    A head that cannot be read raises HeadNotRead with the reason (never a bare None, never a sha)."""
    import head_source as tool
    from bifrost import head_source as hs
    reader = source or tool.live_reader(wo)
    repo_arg = repo
    if repos is None:
        repo = repo or tool.DEFAULT_REPO

    def head_reader(ticket, row=None):
        if isinstance(row, dict) and row.get("branch") is not None and row["branch"] != hs.branch_of(ticket):
            raise HeadNotRead("the row's branch is not %s" % hs.branch_of(ticket))
        rrepo, told = repo, True
        if repos is None and repo_arg is None and bodies is not None:
            found, told = repo_from_body(bodies, ticket)
            rrepo = found or tool.DEFAULT_REPO
        if repos is not None and repo is None:      # row 2312: no default repo for a row the repos input does not tell
            rrepo = repo_of_row(repos, ticket)
            if rrepo is None:
                raise HeadNotRead("repo not told")
        r = hs.read_head(str(ticket), reader, rrepo)
        why = "" if told else " (repo not told, read from the default %s)" % rrepo
        if r["sha"] is None and r.get("missing"):
            raise NoBranch(str(r["note"]).replace(hs.NC, "", 1)[:200 - len(why)] + why)
        if r["sha"] is None:
            raise HeadNotRead(str(r["note"]).replace(hs.NC, "", 1)[:200 - len(why)] + why)
        return r["sha"]
    return head_reader


def main(argv=None, reader=None, clock=None, out=print, head_reader=None, body_reader=None):
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, reader, clock, out, head_reader, body_reader)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: build_results crashed (%s), nothing more done" % type(e).__name__)
        out(NO_COUNTS)
        return 2


def _main(argv, reader, clock, out, head_reader=None, body_reader=None):
    import time
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for f in ("events", "bodies", "runs", "history", "out", "state-dir", "python", "checkout", "logs-dir"):
        ap.add_argument("--" + f)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--refresh-bodies", action="store_true", help="row 2351: read the stored body of each stage-2 row (the Dum-E store reader of tools/pickup_inputs.py) and merge it into the --bodies file, whole; an unreadable body keeps its old entry and is NOT CHECKED (exit 2); off by default")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--head-source", action="store_true", help="read the head of row-<ticket> for a branch-only row through Dum-E commit.get (tools/head_source.py, read only); without it such a row is NOT CHECKED")
    ap.add_argument("--repos", default=None, help="row 2312: the repos.json of tools/pickup_inputs.py ({ticket: repo}): with --head-source each row is read from its own repo, a row it does not tell is NOT CHECKED; --repo wins when given")
    ap.add_argument("--repo", default=None, help="the repo of --head-source (default insyncalan/bifrost-2.0)")
    try:
        a = ap.parse_args(argv)
        if a.print_cron:
            if not a.state_dir:
                ap.error("--print-cron needs --state-dir")
        elif not (a.events and a.bodies):
            ap.error("--events and --bodies are needed")
        elif a.write and not (a.out and a.history):
            ap.error("--write needs --out and --history")
    except SystemExit as e:
        return 0 if e.code in (None, 0) else 2
    if a.print_cron:
        a.python = a.python or "python3"
        for ln in cron_lines(a):
            out(ln)
        return 0
    if a.repo or a.repos or (a.head_source and head_reader is None):      # --repo always wins over the reader the cron entry pre-wires (row 2288): it names the repo of the head source; --repos (row 2312) gives one repo per row
        head_reader = live_head_reader(a.repo, repos=load_repos(a.repos) if a.repos and not a.repo else None, bodies=_BODIES)
    runs = a.runs or DEFAULT_RUNS
    now = int((clock or time.time)())

    def stale(extra=None):
        if extra:
            out(extra)
        ln = stale_line(a.out, now) if a.write and a.out else None
        if ln:
            out(ln)
        out(NO_COUNTS)
        return 2
    bad = [p for p in (a.out, a.history) if p and refused(p)]
    for p in bad:
        out("REFUSED: %s exists and is not a regular file" % p)
    if bad:
        return stale()
    if a.out and a.history and os.path.realpath(a.out) == os.path.realpath(a.history):
        return stale("NOT CHECKED: REFUSED, --out and --history are the same path (%s), nothing written" % a.out)      # row 2172 AP3
    try:
        got = (reader or build_progress_tick.live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict) and isinstance(got[1], list)):
            raise ValueError("KV answered a wrong shape")
        tickets = build_progress_tick.stage_2(got[0], got[1])
    except kv_ledger.NotChecked as e:
        return stale(str(e)[:300])
    except Exception as e:      # noqa: BLE001
        return stale("NOT CHECKED: KV not read (%s)" % type(e).__name__)
    for n in got[1]:
        out(str(n)[:300])
    rc = 2 if got[1] else 0
    try:
        events, why = sweep_tick.events_from_file(a.events)
        if why and not events and not (why[0][:1].isascii() and why[0][:1].isdigit()):
            raise ValueError("events file: %s" % why[0])
        if why:
            out("NOT CHECKED: events file: %s" % why[0])
            rc = 2
        for t in tickets:
            if events.get(t):
                events[t], why2, _limit = sweep_tick.fresh_events(t, events[t], got[0][t].get("entered") if isinstance(got[0][t], dict) else None, now)      # row 2168: an old or bad entry is no stage 2 clock. LIMIT: the entered-missing case is not printed here, a main test of this tool pins an empty stderr and an exact output (R4)
                if why2:
                    out("NOT CHECKED: ticket %s: %s" % (t, why2))
                    rc = 2
        events = {t: [{"event": e["event"], "ts": e["ts"]} for e in v] for t, v in events.items()}
        bodies = exit_tick._load(a.bodies)
        if not isinstance(bodies, dict):
            raise ValueError("the bodies file must hold a json object")
        old = load_history(a.history) if a.history else {}
        sweep = sweep_runner.load()
    except (OSError, ValueError, RecursionError) as e:
        return stale("NOT CHECKED: an input file was not read (%s: %s)" % (type(e).__name__, e))
    if a.refresh_bodies:      # row 2351: only the stage-2 rows this run counts (WO-M74322: and the stage-3 rows); the rest of the file stays as it is
        if refresh_bodies(a, body_tickets(got[0], tickets), bodies, body_reader or live_body_reader(), out):
            rc = 2
    _BODIES.clear()
    _BODIES.update({str(k): v for k, v in bodies.items()})      # the per-row repo of the head reader (Repo: line)
    if a.write:
        try:
            os.makedirs(runs, mode=0o700, exist_ok=True)      # --write makes the facts folder first, so an absent --runs on the first run is not read as a wrong path
        except OSError:
            pass      # the write below says NOT CHECKED
    entries, log, nc = {}, dict(old), 0
    for t in list(log):
        if t not in tickets:
            del log[t]
    for t in tickets:
        try:
            ent = one_ticket(t, got[0][t], sweep, events, bodies, runs, now, head_reader)
        except Cannot as e:
            nc += 1
            out("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        if ent.get("unchecked"):
            out("UNCHECKED: ticket %s: %d line(s) marked NOT CHECKABLE HERE, entry written for %d named test(s)" % (t, ent["unchecked"], len(ent["named"])))
        count = build_progress.passing(ent["named"], ent["results"])
        ent["history"], log[t] = next_history(old, t, ent["since"], ent["hour"], count)
        entries[t] = ent
    written = "-"
    if a.write and (entries or os.path.lexists(a.out)):      # row 2172: a 0-entry run also rewrites a file that exists, so a ticket without a fresh result leaves it ({} when none); no file = nothing to clean, nothing written as before
        try:
            os.makedirs(runs, mode=0o700, exist_ok=True)      # the facts folder the cron line names must exist
            write_atomic(a.history, log)
            write_atomic(a.out, entries)
            written = a.out
        except OSError as e:
            out("NOT CHECKED: build_results could not write its files (%s)" % type(e).__name__)
            ln = stale_line(a.out, now)
            if ln:
                out(ln)
            rc = 2
    out(SUMMARY % (len(tickets), len(entries), nc, written))
    return 2 if nc or rc else 0


if __name__ == "__main__":
    import functools
    from bifrost import heartbeat
    main = functools.partial(main, head_reader=live_head_reader(bodies=_BODIES))      # row 2288 AP1: the cron entry reads heads through Dum-E
    sys.exit(heartbeat.run("build_results", main, os.environ.get("BIFROST_HEARTBEATS")))
