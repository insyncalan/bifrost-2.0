#!/usr/bin/env python3
"""acceptance_driver (row 2231, plan N46): a READ-ONLY evidence list for one ticket, from the KV row, the feed run log and GitHub facts.
    python3 tools/acceptance_driver.py TICKET [--runlog FEED_RUN_LOG] [--repo REPO] [--no-live]
TICKET is exact ASCII digits (1 to 18), no strip. Output, one line per field in the fixed order of FIELDS:
    field | value | source          (read)
    field | NOT CHECKED | reason     (not readable: never a default, never a pass)
Exit 0 = every field read, 2 = any field NOT CHECKED or bad arguments. Writes nothing, no clock, no network of its own: the three sources are injected (kv_rows(), logs(ticket), gh(pr, ticket)); the real ones are gh_facts_collect.kv_rows (live KV, read only), the feed run log file named by --runlog and gh_facts_collect.collect_one through dume READ ops.
Field list: taken from what the existing tools collect (kv_ledger row fields, the run log trigger_log of tools/exit_tick.py, gh_facts facts). The field list of Fix Plan section 2.7 is NOT CHECKED: that text is not on this box.
--no-live: no source is read, every field is NOT CHECKED (a dry run of the output shape)."""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, pr_set  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exit_tick  # noqa: E402      # open_regular (no symlink, no FIFO, no folder) and MAX_INPUT
import gh_facts_collect  # noqa: E402      # kv_rows, DumeClient, collect_one

NC = "NOT CHECKED"
GH_NC = "not checked"      # the word gh_facts puts in a fact it did not read
TICKET_RE = re.compile(r"[0-9]{1,18}")
MAX_VALUE = 200
FIELDS = ("stage", "stage_numbering", "owner", "entered", "ts", "pr", "fix_log_last", "run_log_events", "run_log_last",
          "gh_pr_state", "gh_head8", "gh_merge_state", "gh_merged_at", "gh_merge_sha", "gh_tests", "gh_scan", "gh_pr_author")
UNSET = object()
SHA40 = re.compile(r"[0-9a-f]{40}")


class Unread(Exception):
    """The reason text of a field that cannot be read."""


def clean(x):
    """One-line ASCII text of x, '|' escaped, cut at MAX_VALUE: a value can neither break the line nor forge a field."""
    s = ascii(x if isinstance(x, str) else repr(x))[1:-1]
    s = s.replace("|", "\\x7c")
    return s if len(s) <= MAX_VALUE else s[:MAX_VALUE] + "...(cut)"


def _int_ok(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 < v < 2 ** 62


def _text(v, what):
    if not isinstance(v, str) or not v.strip() or v == GH_NC:
        raise Unread("%s is not a readable text" % what)
    return v


def _row_fields(ticket, row):
    """{field: value} read from the KV row, or raises Unread per field through the returned callables."""
    def stage():
        n, prov = kv_ledger.row_engine_stage(row, ticket)
        s = "%d %s" % (n, kv_ledger.STAGE_NAMES_KV[n])
        return s + (" (rework)" if row.get("sub_state") == "rework" else "") + (" (provisional)" if prov else "")

    def numbering():
        if kv_ledger.numbering_of(row) != 2 or "stage_numbering" not in row:
            raise Unread("stage_numbering %s is not 2" % clean(row.get("stage_numbering", "absent")))
        return "2"

    def whole(name):
        def f():
            v = row.get(name)
            if not _int_ok(v):
                raise Unread("%s %s is not a whole number above 0" % (name, clean(v) if name in row else "is absent"))
            return str(v)
        return f

    def owner():
        return _text(row.get("owner"), "owner")

    def fix_log():
        log = row.get("fix_log")
        if not isinstance(log, list) or not log:
            raise Unread("fix_log is absent, empty or not a list")
        last = log[-1]
        if not isinstance(last, dict) or not last:
            raise Unread("the last fix_log entry is not a non-empty dict")
        try:
            return json.dumps(last, sort_keys=True, default=str)
        except (ValueError, TypeError, RecursionError):
            raise Unread("the last fix_log entry cannot be shown") from None
    return {"stage": stage, "stage_numbering": numbering, "owner": owner, "entered": whole("entered"), "ts": whole("ts"), "pr": whole_pr(row), "fix_log_last": fix_log}


def whole_pr(row):
    def f():
        v = row.get("pr")
        if isinstance(v, str) and re.fullmatch(r"[0-9]{1,10}", v):
            v = int(v)
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= pr_set.MAX_PR:
            raise Unread("pr %s is not a PR number" % (clean(v) if "pr" in row else "is absent"))
        return str(v)
    return f


def pr_of(row):
    """The PR number of the row as an int, or None."""
    try:
        return int(whole_pr(row)())
    except Unread:
        return None


def runlog_reader(path):
    """logs(ticket) -> the trigger_log entries (dicts) whose ticket is exactly that text, over the whole run log, in file order. Raises OSError or ValueError (a symlink, folder, FIFO, bad json, a line that is no object, a trigger_log that is no list, a file over MAX_INPUT)."""
    def read(ticket):
        fd = exit_tick.open_regular(path, os.O_RDONLY)
        try:
            data = b""
            while len(data) <= exit_tick.MAX_INPUT:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                data += chunk
        finally:
            os.close(fd)
        if len(data) > exit_tick.MAX_INPUT:
            raise ValueError("run log is over %d bytes" % exit_tick.MAX_INPUT)
        got = []
        for raw in data.split(b"\n"):
            if not raw.strip():
                continue
            try:
                rec = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError) as e:
                raise ValueError("a run log line is not json (%s)" % type(e).__name__) from None
            if not isinstance(rec, dict):
                raise ValueError("a run log line is not an object")
            log = rec.get("trigger_log") or []
            if not isinstance(log, list):
                raise ValueError("trigger_log is not a list")
            got += [e for e in log if isinstance(e, dict) and isinstance(e.get("ticket"), str) and e["ticket"] == ticket]
        return got
    return read


def gh_reader(client, repo=gh_facts_collect.DEFAULT_REPO, clock=None):
    """gh(pr, ticket) -> (facts or None, why): the collector's own collect_one over a dume READ client."""
    import time
    clock = clock or time.time

    def read(n, ticket):
        import datetime
        at = datetime.datetime.fromtimestamp(int(clock()), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return gh_facts_collect.collect_one(client, n, at, ticket, repo=repo, clock=clock)
    return read


def _gh_fields(ticket, n, facts, why):
    """{field: callable} over the facts of one PR; raises Unread(why) from every callable when the facts were not read."""
    def bad(msg):
        def f():
            raise Unread(msg)
        return {k: f for k in FIELDS if k.startswith("gh_")}
    if n is None:
        return bad("the KV row has no readable pr: GitHub not read")
    if not isinstance(facts, dict) or not facts:
        return bad(clean(why) if isinstance(why, str) and why else "GitHub facts were not read")
    if facts.get("ticket") != ticket or facts.get("pr") != n or isinstance(facts.get("pr"), bool):
        return bad("the GitHub facts are for ticket %s PR %s, not ticket %s PR %s" % (clean(facts.get("ticket")), clean(facts.get("pr")), ticket, n))
    why_of = facts.get("not_checked_why") if isinstance(facts.get("not_checked_why"), dict) else {}

    def val(path, key, check=None):
        def f():
            v = facts
            for p in path:
                v = v.get(p) if isinstance(v, dict) else None
            if v == GH_NC:
                w = why_of.get(key)
                raise Unread(clean(w) if isinstance(w, str) and w else "GitHub facts say not checked: %s" % key)
            v = _text(v, key)
            if check and not check(v):
                raise Unread("%s %s is not a valid value" % (key, clean(v)))
            return v
        return f
    state = val(("pr_state",), "pr_state", lambda v: v in ("open", "closed", "merged"))

    def merged(path, key, check):
        def f():
            if state() != "merged":
                return "not merged"
            return val(path, key, check)()
        return f
    return {"gh_pr_state": state, "gh_head8": val(("head8",), "head8", lambda v: re.fullmatch(r"[0-9a-f]{8}", v) is not None),
            "gh_merge_state": val(("merge_state",), "merge_state"),
            "gh_merged_at": merged(("gh_state", "merged_at"), "merged_at", lambda v: True),
            "gh_merge_sha": merged(("gh_state", "merge_sha"), "merge_sha", lambda v: SHA40.fullmatch(v) is not None),
            "gh_tests": val(("approvals", "tests"), "approvals.tests"), "gh_scan": val(("approvals", "scan"), "approvals.scan"),
            "gh_pr_author": val(("pr_author",), "pr_author")}


def _log_fields(ticket, events, why):
    def bad(msg):
        def f():
            raise Unread(msg)
        return {"run_log_events": f, "run_log_last": f}
    if events is None:
        return bad(why)
    if not isinstance(events, list) or any(not isinstance(e, dict) for e in events):
        return bad("the run log reader did not return a list of events")
    mine = [e for e in events if isinstance(e.get("ticket"), str) and e["ticket"] == ticket]

    def last():
        if not mine:
            raise Unread("no run log event for the ticket")
        try:
            return json.dumps(mine[-1], sort_keys=True, default=str)
        except (ValueError, TypeError, RecursionError):
            raise Unread("the last run log event cannot be shown") from None
    return {"run_log_events": lambda: str(len(mine)), "run_log_last": last}


def collect(ticket, kv_rows, logs, gh):
    """-> [(field, value or None, source or reason)] in FIELDS order. Each source may be None (not given) or raise: that is NOT CHECKED for its fields."""
    src = {}
    row, why = None, None
    if kv_rows is None:
        why = "no KV source given"
    else:
        try:
            rows = kv_rows()
            if not isinstance(rows, dict):
                why = "the KV rows are not a mapping"
            elif ticket not in rows:
                why = "no KV row for ticket %s" % ticket
            elif not isinstance(rows[ticket], dict):
                why = "the KV row of ticket %s is not a mapping" % ticket
            else:
                row = rows[ticket]
        except Exception as e:      # an errored read is NOT CHECKED, never a pass
            why = "KV read failed: %s" % type(e).__name__
    if row is None:
        for k in ("stage", "stage_numbering", "owner", "entered", "ts", "pr", "fix_log_last"):
            src[k] = (lambda w: (lambda: (_ for _ in ()).throw(Unread(w))))(why)
        n = None
    else:
        src.update(_row_fields(ticket, row))
        n = pr_of(row)
    events, lwhy = None, "no run log source given (--runlog)"
    if logs is not None:
        try:
            events, lwhy = logs(ticket), "run log read failed"
        except Exception as e:
            events, lwhy = None, "run log read failed: %s" % (type(e).__name__ if not isinstance(e, (OSError, ValueError)) else clean(str(e)))
    src.update(_log_fields(ticket, events, lwhy))
    facts, gwhy = None, "no GitHub source given"
    if gh is not None and n is not None:
        try:
            res = gh(n, ticket)
            if not isinstance(res, tuple) or len(res) != 2:
                facts, gwhy = None, "the GitHub reader did not return (facts, why)"
            else:
                facts, gwhy = res
        except Exception as e:
            facts, gwhy = None, "GitHub read failed: %s" % type(e).__name__
    src.update(_gh_fields(ticket, n, facts, gwhy))
    out = []
    for k in FIELDS:
        try:
            out.append((k, src[k](), _source(k, ticket, n, facts)))
        except Unread as e:
            out.append((k, None, str(e)))
        except Exception as e:      # a surprise is NOT CHECKED, not a traceback
            out.append((k, None, "could not be read: %s" % type(e).__name__))
    return out


def _source(k, ticket, n, facts):
    if k.startswith("gh_"):
        repo = facts.get("repo") if isinstance(facts, dict) else None
        return "GitHub PR %s%s via dume" % (n, " of %s" % repo if isinstance(repo, str) else "")
    if k.startswith("run_log"):
        return "feed run log trigger_log"
    return "KV ITEMS[%s].%s" % (ticket, "fix_log" if k == "fix_log_last" else k)


def render(lines):
    return ["%s | %s | %s" % (k, clean(v), clean(s)) if v is not None else "%s | %s | %s" % (k, NC, clean(s)) for k, v, s in lines]


def _usage(err, msg):
    print("%s: %s. usage: acceptance_driver.py TICKET [--runlog FILE] [--repo REPO] [--no-live]" % (NC, msg), file=err)
    return 2


def main(argv=None, out=print, err=None, kv_rows=UNSET, logs=UNSET, gh=UNSET):
    err = err or sys.stderr
    argv = sys.argv[1:] if argv is None else argv
    if not isinstance(argv, list) or any(not isinstance(a, str) for a in argv):
        return _usage(err, "arguments are not all text")
    pos, runlog, repo, live, i = [], None, gh_facts_collect.DEFAULT_REPO, True, 0
    while i < len(argv):
        a = argv[i]
        if a in ("--runlog", "--repo"):
            if i + 1 >= len(argv):
                return _usage(err, "%s needs a value" % a)
            if a == "--runlog":
                runlog = argv[i + 1]
            else:
                try:
                    repo = gh_facts_collect.repo_arg(argv[i + 1])
                except Exception:
                    return _usage(err, "--repo must be a repo name such as code or insyncalan/bifrost-2.0")
            i += 2
        elif a == "--no-live":
            live, i = False, i + 1
        elif a.startswith("-"):
            return _usage(err, "unknown option")
        else:
            pos.append(a)
            i += 1
    if len(pos) != 1 or not TICKET_RE.fullmatch(pos[0]):
        return _usage(err, "the ticket must be 1 to 18 ASCII digits, exactly")
    ticket = pos[0]
    if kv_rows is UNSET:
        kv_rows = gh_facts_collect.kv_rows if live else None
    if logs is UNSET:
        logs = runlog_reader(runlog) if live and runlog is not None else None
    if gh is UNSET:
        gh = gh_reader(gh_facts_collect.DumeClient(repo=repo), repo) if live else None
    lines = collect(ticket, kv_rows, logs, gh)
    for l in render(lines):
        out(l)
    return 2 if any(v is None for _, v, _ in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
