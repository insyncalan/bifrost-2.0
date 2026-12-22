#!/usr/bin/env python3
"""exit_facts (row 1987, G11): the producer of the facts file that tools/exit_tick.py --facts reads (until now hand-made input, the LIMIT of rows 1968 and 1984). It decides nothing; the checks stay exit_check's.

    python3 tools/exit_facts.py --gh-facts DIR --bodies FILE --runlog FEED_RUN_LOG --kv --out FILE      (row 2336: --db is RETIRED, refused with one named line, exit 2) [--mirror DIR] [--write]

Sources:
  --gh-facts DIR   the files <ticket>-<head8>.json of tools/gh_facts_collect.py (row 1881), each {ticket: facts}. Per ticket the newest read_at (parsed as a time) wins; a read_at that does not parse, two files with the same newest read_at and different facts, a ticket key that is not the ticket of the file name or of the facts, a file that is not a regular file, not json or not an object = NOT CHECKED for that ticket.
  --runlog + --kv  the READY_FOR_QA signal {head, pr, ticket, actor, time} of each ticket at stage 2, read the way exit_tick --runlog reads it. No signal, or an actor or time that is not text = NOT CHECKED.
  --bodies FILE    {ticket: ticket body text}. The DoD- lines name the tests (id tests/<file>.py::<name>, optional engine/ prefix, class segment dropped, each test once). No DoD line, a line with no |, an id of the wrong shape or over 300 characters, more than 200 tests = NOT CHECKED.
  --mirror DIR     the tower mirror folder (default $DUME_MIRROR or ~/wo/mirror; bare repo DIR/insyncalan__bifrost-2.0.git, main = refs/mirror/heads/main). tests_changed = exit_check.tests_changed(mirror, main, head), also the tests_in_change fact. A mirror that is not there, a git error or a sha not in it = NOT CHECKED; nothing is fetched.
Entry per ticket (exit_check's keys): ticket, head, ready_for_qa, named_tests, tests_in_change, tests_changed, pre_ci {head, result}, scan {head, result}. pre_ci comes from facts.approvals.tests (pass -> "pass", fail -> "fail"), scan from facts.approvals.scan (pass -> "clean", fail -> "fail"); anything else (not read) leaves the ticket out: NOT CHECKED, never a pass. The facts must be of the signal's head, PR and ticket and of the repo insyncalan/bifrost-2.0, and their approvals must name that head.
Dry is the default (read-only git in the mirror, nothing written). --write writes the whole file (temp file, then os.replace, mode 0600); an --out that exists and is not a regular file (link, folder, FIFO, device) is refused, dry too. Every printed line is escaped (exit_tick.safe_line).
Output: a NOT CHECKED line per ticket not written, then ONE line: exit_facts tickets=<n> entries=<n> not_checked=<n> written=<path or ->. Exit 0 = all written or nothing to do; 2 = anything NOT CHECKED, a bad argument, --help or a source that could not be read.
LIMIT: not run against the live Dum-E, mirror, ledger or tower crontab (NOT CHECKED); the bifrost-2.0 dume layout is as assumed in row 1881.
LIMIT: the bodies file is input and whatever writes it is not part of this row; a hand-made bodies or facts file can still say what it likes. This tool removes the hand-made file as the ONLY source, it does not make forging impossible."""
import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import exit_check, file_age, gh_facts, gh_state_writer, qa_named  # noqa: E402
import exit_tick  # noqa: E402

MIRROR_REPO = "insyncalan__bifrost-2.0.git"
MAIN_REF = "refs/mirror/heads/main"
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
READ_AT = re.compile(r"[0-9]{4}-[0-9][0-9]-[0-9][0-9]T")
MAX_TESTS = 200
BODIES_MAX_AGE = 180 * 60      # row 2208: the writer's exit-bodies.json older than this is NOT CHECKED: 3 times an hourly writer (docs/exit-facts-install.md: hourly; the tower crontab line is NOT CHECKED)
MAX_ID = 300
GH_FILE = re.compile(r"([^/]+)-[0-9a-f]{8}\.json\Z")


class NotChecked(Exception):
    pass


def _line(x):
    return " ".join(str(x).split())[:200]


def newest_gh_facts(folder):
    """-> ({ticket: facts}, [{ticket, why}]): the newest read_at of each ticket among the files <ticket>-<head8>.json of folder. Raises NotChecked when the folder cannot be read."""
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        raise NotChecked("the gh facts folder could not be read (%s)" % type(e).__name__)
    seen, nc, bad = {}, [], set()
    for name in names:
        m = GH_FILE.match(name)
        if not m:
            continue
        try:
            data = exit_tick._load(os.path.join(folder, name))
        except (OSError, ValueError, RecursionError) as e:
            nc.append({"ticket": m.group(1), "why": "the gh facts file %s could not be read (%s)" % (name, type(e).__name__)})
            continue
        if not isinstance(data, dict):
            nc.append({"ticket": m.group(1), "why": "the gh facts file %s is not a json object" % name})
            continue
        for t, f in data.items():
            if str(t) != m.group(1):
                nc.append({"ticket": str(t), "why": "the gh facts file %s holds a ticket other than the one in its name" % name})
                continue
            if not isinstance(f, dict) or str(f.get("ticket")) != str(t) or not isinstance(f.get("read_at"), str) or not READ_AT.match(f["read_at"]) or gh_facts._epoch(f["read_at"]) is None:
                nc.append({"ticket": str(t), "why": "the gh facts file %s has no facts of this ticket with a read_at that parses" % name})
                continue
            seen.setdefault(str(t), []).append(f)
    facts = {}
    for t, fs in seen.items():
        top = max(gh_facts._epoch(f["read_at"]) for f in fs)
        newest = [f for f in fs if gh_facts._epoch(f["read_at"]) == top]
        if any(json.dumps(f, sort_keys=True, default=str) != json.dumps(newest[0], sort_keys=True, default=str) for f in newest[1:]):
            nc.append({"ticket": t, "why": "two gh facts files with the same newest read_at say different things"})
            continue
        facts[t] = newest[0]
    return facts, nc


def _signal(ticket, s):
    ok = (isinstance(s, dict) and isinstance(s.get("head"), str) and SHA40.match(s["head"]) and type(s.get("pr")) is int and s["pr"] > 0 and str(s.get("ticket")) == str(ticket))
    if not ok:
        raise NotChecked("no usable READY_FOR_QA signal (head, pr, ticket)")
    if not all(isinstance(s.get(k), str) and s[k] for k in ("actor", "time")):
        raise NotChecked("the READY_FOR_QA signal has no actor and time as text")
    return s


def _record(value, good, what):
    if value == "pass":
        return good
    if value == "fail":
        return "fail"
    raise NotChecked("%s was not read on this head (%s)" % (what, _line(value)))


def _named(body, unchecked=None):
    """the tests named by the DoD lines. A line marked NOT CHECKABLE HERE or an id over MAX_ID is skipped and appended to `unchecked` ({id, why}): UNCHECKED, never a pass."""
    if not isinstance(body, str):
        raise NotChecked("the ticket body is not text")
    out, seen = [], set()
    for line in body.splitlines():
        if not line.startswith("DoD-"):
            continue
        if "|" not in line:
            raise NotChecked("a DoD line has no | column: %s" % _line(line)[:60])
        i = line.rsplit("|", 1)[1].strip()
        marked = qa_named.is_marked(i)
        if marked or len(i) > MAX_ID:
            if unchecked is not None:
                unchecked.append({"id": _line(line if marked else i)[:80], "why": "marked %s" % qa_named.MARKER if marked else "the DoD id is longer than %d characters" % MAX_ID})
            continue
        m = qa_named.ID.match(i)
        if not m:
            raise NotChecked("a DoD id is not of the form tests/<file>.py::<name>: %s" % _line(i)[:80])
        t = "tests/%s.py::%s" % (m.group(1), m.group(2))
        if t not in seen:      # a set, not a list: 100k lines stay linear
            seen.add(t)
            out.append(t)
            if len(out) > MAX_TESTS:
                raise NotChecked("the ticket names more than %d tests" % MAX_TESTS)
    if not out:
        raise NotChecked("the ticket has no DoD line naming a test" + ("; UNCHECKED: all %d DoD line(s) skipped (%s)" % (len(unchecked), unchecked[0]["why"]) if unchecked else ""))
    return out


def entry(ticket, signal, facts, body, changed):
    """-> the exit_check facts of one ticket, or raises NotChecked. changed(head) -> the list of tests changed (called last, only when every other part is good)."""
    s = _signal(ticket, signal)
    if not isinstance(facts, dict):
        raise NotChecked("no gh facts of this ticket")
    if facts.get("repo") != gh_state_writer.BIFROST_REPO:
        raise NotChecked("the facts were read from the repo %s, not %s" % (_line(facts.get("repo")), gh_state_writer.BIFROST_REPO))
    if str(facts.get("ticket")) != str(ticket):
        raise NotChecked("the facts are of ticket %s" % _line(facts.get("ticket")))
    if facts.get("head_sha") != s["head"]:
        raise NotChecked("the facts are for head %s, the READY_FOR_QA event is for head %s" % (_line(facts.get("head_sha"))[:8], s["head"][:8]))
    if str(facts.get("pr")) != str(s["pr"]):
        raise NotChecked("the facts name PR %s, the READY_FOR_QA event names PR %s" % (_line(facts.get("pr")), s["pr"]))
    ap = facts.get("approvals")
    if not isinstance(ap, dict) or ap.get("sha") != s["head"]:
        raise NotChecked("the approvals of the facts are not of this head")
    pre_ci = _record(ap.get("tests"), "pass", "the tests run")
    scan = _record(ap.get("scan"), "clean", "the scan")
    unchecked = []
    named = _named(body, unchecked)
    if unchecked:      # a skipped DoD line is unchecked: the ticket is never green on the rest
        raise NotChecked("UNCHECKED: %d DoD line(s) skipped (%s): %s" % (len(unchecked), unchecked[0]["why"], unchecked[0]["id"]))
    try:
        got = changed(s["head"])
    except NotChecked:
        raise
    except Exception as e:
        raise NotChecked("the tests changed by the head could not be read (%s)" % type(e).__name__)
    if not isinstance(got, list) or not all(isinstance(x, str) and x for x in got):
        raise NotChecked("the tests changed by the head were not a list of names")
    res = {"ticket": str(ticket), "head": s["head"], "ready_for_qa": dict(s), "named_tests": named, "tests_in_change": list(got), "tests_changed": list(got),
           "pre_ci": {"head": s["head"], "result": pre_ci}, "scan": {"head": s["head"], "result": scan}}
    try:
        json.dumps(res, allow_nan=False)      # what is written must be what dry shows: a value json cannot hold is NOT CHECKED now, not at --write
    except (ValueError, TypeError, RecursionError):
        raise NotChecked("the entry cannot be written as json") from None
    return res


def mirror_changed(mirror=None):
    """-> changed(head): exit_check.tests_changed in the tower mirror (bare repo MIRROR/insyncalan__bifrost-2.0.git) against refs/mirror/heads/main. Everything is looked up when called."""
    def read(head):
        gd = os.path.join(mirror or os.environ.get("DUME_MIRROR") or os.path.expanduser("~/wo/mirror"), MIRROR_REPO)
        if not os.path.isdir(gd):
            raise NotChecked("mirror dir not wired")
        try:
            return exit_check.tests_changed(gd, MAIN_REF, head)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            raise NotChecked("git failed in the mirror") from None
    return read


def _out_ok(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError:
        raise NotChecked("the output path could not be looked at") from None
    if not stat.S_ISREG(st.st_mode):
        raise NotChecked("the output path exists and is not a regular file (link, folder, FIFO, device)")


def _write_atomic(path, text):
    _out_ok(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".exit_facts.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class _StaleBodies(Exception):
    pass


def kv_tickets_reader(opener=None):
    """-> read(runlog, None) -> (tickets, [{ticket, why}]): the stage 2 rows of the live KV (READ ONLY: rows, get, close; tower python) and the READY_FOR_QA signal of the run log, as exit_tick --kv reads them. A KV that cannot be opened or read raises NotChecked (rc 2, nothing written)."""
    def read(runlog, _db):
        import exit_tick_kv
        from bifrost import kv_ledger
        events = exit_tick._runlog_events(runlog)
        by_pr = exit_tick._runlog_events_by_pr(runlog)
        kvl = (opener or kv_ledger.cli_open)("exit-facts")
        if kvl is None:
            raise NotChecked("the KV could not be opened")
        try:
            tickets, _revs, lines = exit_tick_kv.kv_tickets(kvl, events, by_pr)
        except kv_ledger.NotChecked as e:
            raise NotChecked(str(e)[:200]) from None
        finally:
            kvl.close()
        nc = []
        for ln in lines:
            m = re.match(r"NOT CHECKED: ticket (\S+?): (.*)\Z", ln)
            nc.append({"ticket": m.group(1), "why": m.group(2)} if m else {"ticket": "<kv>", "why": _line(ln)})
        return tickets, nc
    return read


DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"


def main(argv=None, out=print, tickets_reader=None, changed_reader=None, kv_opener=None, now=None):
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))      # every printed line is escaped (a lone surrogate in a body or name never reaches print)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for k in ("--gh-facts", "--bodies", "--runlog", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--db", help="RETIRED (row 2336): refused with one named line, exit 2")
    ap.add_argument("--kv", action="store_true", help="the ledger is the live KV (bucket ITEMS, read only; tower python); required")
    ap.add_argument("--mirror")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--state-bodies", action="store_true")      # row 2208: --bodies is the writer's exit-bodies.json ({"version", "written", "bodies"}); without it --bodies is a plain {ticket: body} file
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.kv and a.db:
        out("REFUSED: --kv takes no --db (the KV is the ledger), nothing opened")
        return 2
    if a.db is not None:
        out(DB_RETIRED)
        return 2
    if not a.kv:
        out("REFUSED: --kv is required, nothing opened")
        return 2
    nc = {}
    try:
        tickets, pre = (tickets_reader or kv_tickets_reader(kv_opener))(a.runlog, None)
        bodies = exit_tick._load(a.bodies)
        if a.state_bodies:
            why = file_age.stale_line("exit-bodies.json", bodies, int(time.time()) if now is None else now, BODIES_MAX_AGE)
            if why is not None:
                raise _StaleBodies(why)
            bodies = bodies.get("bodies")
        if not isinstance(tickets, dict) or not isinstance(bodies, dict):
            raise ValueError("a source is not a json object")
        gh, ghnc = newest_gh_facts(a.gh_facts)
    except _StaleBodies as e:      # row 2208: the writer's file is stale, unmarked or hostile: nothing is made from it
        out(str(e))
        out("exit_facts tickets=- entries=- not_checked=- written=-")
        return 2
    except Exception as e:      # noqa: BLE001  a source (file, ledger, run log) that cannot be read: one line, rc 2, never a traceback
        if isinstance(e, FileNotFoundError) and e.filename is not None and os.fspath(e.filename) == a.runlog:
            out("NOT CHECKED: the run log file %s does not exist, nothing written" % a.runlog)
        elif isinstance(e, FileNotFoundError) and e.filename is not None and a.bodies is not None and os.fspath(e.filename) == a.bodies:
            out("NOT CHECKED: the bodies file %s does not exist, nothing written" % a.bodies)
        else:
            out("NOT CHECKED: a source could not be read (%s), nothing written" % type(e).__name__)
        out("exit_facts tickets=- entries=- not_checked=- written=-")
        return 2
    for x in list(pre) + ghnc:
        nc.setdefault(str(x.get("ticket")), str(x.get("why")))
    changed = changed_reader or mirror_changed(a.mirror)
    res = {}
    for t in sorted(tickets, key=str):
        v = tickets[t]
        try:
            if t in nc:
                raise NotChecked(nc[t])
            if t not in gh:
                raise NotChecked("no gh facts file of this ticket")
            if t not in bodies:
                raise NotChecked("no ticket body in the bodies file")
            res[t] = entry(t, v.get("ready_for_qa") if isinstance(v, dict) else None, gh[t], bodies[t], changed)
        except NotChecked as e:
            nc[str(t)] = str(e)
        except (ValueError, TypeError, RecursionError, AttributeError, KeyError) as e:
            nc[str(t)] = "the ticket could not be read (%s)" % type(e).__name__
    for t in sorted(nc):
        out("NOT CHECKED: %s: %s" % (_line(t), _line(nc[t])))
    path = os.path.abspath(a.out)
    written = "-"
    try:
        _out_ok(path)
    except NotChecked as e:      # refused in dry too: the same command with --write would be refused
        out("NOT CHECKED: %s" % e)
        nc["<out>"] = "refused"
    if a.write and "<out>" not in nc:
        try:
            _write_atomic(path, json.dumps(res, indent=1, sort_keys=True, allow_nan=False) + "\n")
            written = path
        except (NotChecked, OSError) as e:
            out("NOT CHECKED: the facts file was not written (%s)" % (e if isinstance(e, NotChecked) else type(e).__name__))
            nc["<out>"] = "not written"
    out("exit_facts tickets=%d entries=%d not_checked=%d written=%s" % (len(tickets), len(res), len(nc), written))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
