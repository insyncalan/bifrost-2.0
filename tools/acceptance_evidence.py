#!/usr/bin/env python3
"""acceptance_evidence (row 2231, plan N46): the evidence list of the acceptance run for ONE ticket, each field with its source and read time. READ ONLY.

    python3 tools/acceptance_evidence.py TICKET --items FILE --board-orders FILE --notifier FILE --messages FILE
            [--fix-log FILE] [--job-log FILE] [--gh-facts FILE] [--controls-dir DIR] [--watch-log FILE] [--save FILE]

One line per field, tab separated: `field<TAB>value<TAB>source (file or command and its time)`; a field that cannot be read prints `field<TAB>NOT CHECKED<TAB>reason`. Then one count line `fields=N read=N not_checked=N`.
Fields (Fix Plan 2.6, the nine items): kv_row (stage, pr, merge sha, release, gate0 by, gate7 by), fix_log (ledger-fixes.log lines of the row with their by), job_logs, gh_pr_facts, controls (controls-log and switch files), notifier_outbox, headless_watch_log, wall_time (per-stage hours and wall 0-6 from the stage events; the current stage from the row's `entered`), six_move_check (the verdict of row 2206's reader).
Reuse, no copy: the ticket is normalised by v3_acceptance.norm_ticket (row 2211); the six-move check is v3_acceptance_run.main (row 2206), which feeds v3_acceptance.check; file opening, size cap and json loading are v3_acceptance_run's.
Exit 0 = every field read and the six-move check PASS. 1 = a person write in the fix log or a six-move FAIL. 2 = anything NOT CHECKED or a bad argument (the 1 comes first, as in v3_acceptance_run). A NOT CHECKED is never a pass.
Read only: the KV is opened through kv_ledger.cli_open and only rows() is called; no tick, no GitHub call (GitHub facts come from the file --gh-facts), no notifier send. Nothing is written unless --save FILE is given: then the printout is written atomically (temp file in the same folder, fsync, rename); a failed write keeps the old file and exits 2.
Person write: the `by` of a fix log line is judged against the engine job names (heartbeat.JOBS, a '-' read as '_': the KV tools sign as 'drift-daily'). Any other name, a person, a lead or an unknown one, is a person write.
LIMIT: the format of a job log and of the headless_watch log is NOT KNOWN here: a line counts when it holds the ticket as a whole number; no line = NOT CHECKED. Rule (PM ruling, AP6): per-stage hours and wall 0-6 come from the stage events; the current stage comes from the row's `entered`, which holds only the CURRENT stage entry (overwritten by each move, never a log); neither readable = NOT CHECKED; a file time is never used."""
import argparse
import datetime
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import heartbeat, kv_ledger, stage_events, stage_events_store, v3_acceptance  # noqa: E402
import v3_acceptance_run  # noqa: E402

NC = "NOT CHECKED"
FIELDS = ("kv_row", "fix_log", "job_logs", "gh_pr_facts", "controls", "notifier_outbox", "headless_watch_log", "wall_time", "six_move_check")
MAX_SHOWN = 300
SHA40 = re.compile(r"[0-9a-f]{40}")
PATH = (0, 1, 2, 3, 4, 5, 6)


class Bad(Exception):
    """The reason text of a field that cannot be read."""


def clean(x, n=MAX_SHOWN):
    """One ASCII line: control and non-ASCII characters escaped (tab and newline included), cut at n. A value can neither break the line nor start a line of its own."""
    s = x if isinstance(x, str) else repr(x)
    s = ascii(s)[1:-1] if s else s
    return s if len(s) <= n else s[:n] + "...(cut)"


def iso(t):
    return datetime.datetime.fromtimestamp(int(t), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path, label):
    """-> (text, mtime). A missing, non-regular (symlink, folder, FIFO), empty-path, oversize or non-UTF-8 file is Bad."""
    if not path:
        raise Bad("%s: no file given" % label)
    try:
        fd = v3_acceptance_run.open_regular(path)
        try:
            mtime = os.fstat(fd).st_mtime
            data = b""
            while len(data) <= v3_acceptance_run.MAX_INPUT:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                data += chunk
        finally:
            os.close(fd)
    except OSError:
        raise Bad("%s: the file could not be read" % label) from None
    if len(data) > v3_acceptance_run.MAX_INPUT:
        raise Bad("%s: the file is over %d bytes" % (label, v3_acceptance_run.MAX_INPUT))
    try:
        return data.decode("utf-8"), mtime
    except UnicodeDecodeError:
        raise Bad("%s: the file is not UTF-8 text" % label) from None


def load_json(path, label):
    try:
        return v3_acceptance_run.load(label, path)
    except v3_acceptance_run.NotChecked as e:
        raise Bad(str(e).replace(NC + ": ", "", 1)) from None


def file_source(path, mtime, now):
    return "file %s, file time %s, read %s" % (path, iso(mtime), iso(now))


def whole_lines(text):
    return [l for l in text.split("\n") if l.strip()]      # split on \n only: a \r, \x0b or   inside a line stays in its field


FAILURE = re.compile(r"error|fail|traceback|exception|crash|refused|not checked|timeout|timed out", re.I)      # a last line with one of these is never read as clean


def has_ticket(line, ticket):
    return re.search(r"(?<![0-9.])%s(?![0-9])(?!\.[0-9])" % re.escape(ticket), line) is not None


class Run:
    def __init__(self, ticket, a, opener, reader, now):
        self.t, self.a, self.opener, self.reader, self.now = ticket, a, opener, reader, now
        self.fail, self.row, self.row_why, self.rev = False, None, None, None
        self.events, self.events_why = None, None
        self._kv()
        self._events()

    def _kv(self):
        try:
            kv = self.opener("acceptance-evidence")
        except Exception:      # noqa: BLE001
            kv = None
        if kv is None:
            self.row_why = "the KV could not be opened"
            return
        try:
            try:
                rows = kv.rows()
            except Exception as e:      # noqa: BLE001
                self.row_why = "the KV rows could not be read (%s)" % type(e).__name__
                return
        finally:
            try:
                kv.close()
            except Exception:      # noqa: BLE001
                pass
        if not isinstance(rows, dict) or self.t not in rows:
            self.row_why = "ticket %s has no row in the KV" % self.t
        elif not isinstance(rows[self.t], dict):
            self.row_why = "the KV row of ticket %s is not a mapping" % self.t
        else:
            self.row = rows[self.t]

    def _events(self):
        try:
            events, why = stage_events.read_events(self.reader() if self.reader else stage_events_store.open_reader())
        except Exception as e:      # noqa: BLE001
            events, why = None, "the event log reader could not be made: %s" % type(e).__name__
        if events is None:
            self.events_why = "the stage event log could not be read (%s)" % why
        else:
            self.events = [e for e in events if isinstance(e, dict) and e.get("ticket") == self.t]

    # ---- the nine fields: each returns (value, source) or raises Bad(reason)
    def kv_row(self):
        if self.row is None:
            raise Bad(self.row_why)
        r, t = self.row, self.t
        try:
            n = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked as e:
            raise Bad(str(e).replace(NC + ": ", "", 1)) from None
        pr = r.get("pr")
        if not isinstance(pr, int) or isinstance(pr, bool) or not 1 <= pr < 2 ** 31:
            raise Bad("pr %s is not a PR number" % clean(pr))
        g7, g0 = r.get("gate7"), r.get("gate0")
        sha = g7.get("merge_sha") if isinstance(g7, dict) else None
        if not isinstance(sha, str) or not SHA40.fullmatch(sha):
            raise Bad("gate7.merge_sha is absent or not a 40 hex sha")
        rel = r.get("release")
        if not isinstance(rel, str) or not rel.strip():
            raise Bad("release is absent or blank")
        by = []
        for name, g in (("gate0", g0), ("gate7", g7)):
            b = g.get("by") if isinstance(g, dict) else None
            if not isinstance(b, str) or not b.strip():
                raise Bad("%s.by is absent or blank" % name)
            by.append(b)
        return ("stage=%d %s pr=%d merge_sha=%s release=%s gate0_by=%s gate7_by=%s" % (n, kv_ledger.STAGE_NAMES_KV[n], pr, sha, rel, by[0], by[1]),
                "KV ITEMS[%s] read %s" % (t, iso(self.now)))

    def fix_log(self):
        text, mt = read_text(self.a.fix_log, "ledger-fixes.log")
        mine, people = [], []
        for l in whole_lines(text):
            p = l.split("\t")
            if len(p) < 4 or not p[2].startswith(("row ", "key ")):
                continue
            if p[2] != "row " + self.t:
                continue
            if not p[3].startswith("by ") or not p[3][3:].strip():
                raise Bad("a line of row %s has no readable by" % self.t)
            mine.append(p)
            by = p[3][3:].strip()
            if by.replace("-", "_") not in heartbeat.JOBS:
                people.append("%s by %s" % (p[0], by))
        if not mine:
            raise Bad("no ledger-fixes.log line for row %s" % self.t)
        if people:
            self.fail = True
        return ("lines=%d engine=%d person_writes=%d%s" % (len(mine), len(mine) - len(people), len(people), (" [person write: " + "; ".join(people) + "]") if people else ""),
                file_source(self.a.fix_log, mt, self.now))

    def text_log(self, path, label):
        text, mt = read_text(path, label)
        mine = [l for l in whole_lines(text) if has_ticket(l, self.t)]
        if not mine:
            raise Bad("%s: no line for ticket %s" % (label, self.t))
        hit = FAILURE.search(mine[-1])
        if hit:
            raise Bad("%s: the last line of ticket %s holds the failure word %s: %s" % (label, self.t, hit.group(0), clean(mine[-1])))
        return "lines=%d last=%s" % (len(mine), mine[-1]), file_source(path, mt, self.now)

    def job_logs(self):
        return self.text_log(self.a.job_log, "job log")

    def headless_watch_log(self):
        return self.text_log(self.a.watch_log, "headless_watch log")

    def gh_pr_facts(self):
        f = load_json(self.a.gh_facts, "GitHub facts")
        if not isinstance(f, dict):
            raise Bad("the GitHub facts file is not an object")
        if f.get("ticket") != self.t:
            raise Bad("the GitHub facts are for ticket %s, not %s" % (clean(f.get("ticket")), self.t))
        pr = f.get("pr")
        if not isinstance(pr, int) or isinstance(pr, bool) or not 1 <= pr < 2 ** 31:
            raise Bad("the GitHub facts have no PR number")
        if self.row is not None and isinstance(self.row.get("pr"), int) and self.row["pr"] != pr:
            raise Bad("the GitHub facts are for PR %d, the KV row has PR %s" % (pr, clean(self.row["pr"])))
        kv_sha = ((self.row or {}).get("gate7") or {}).get("merge_sha") if isinstance((self.row or {}).get("gate7"), dict) else None
        if isinstance(kv_sha, str) and isinstance(f.get("merge_sha"), str) and kv_sha != f["merge_sha"]:
            raise Bad("the KV gate7 merge_sha %s is not the GitHub merge_sha %s" % (clean(kv_sha), clean(f["merge_sha"])))
        if f.get("pr_state") != "merged":
            raise Bad("the PR is not merged (pr_state %s)" % clean(f.get("pr_state")))
        for k in ("head_sha", "merge_sha"):
            if not isinstance(f.get(k), str) or not SHA40.fullmatch(f[k]):
                raise Bad("%s is absent or not a 40 hex sha" % k)
        if not isinstance(f.get("merged_at"), str) or not f["merged_at"].strip():
            raise Bad("merged_at is absent")
        return ("pr=%d pr_state=merged head_sha=%s merge_sha=%s merged_at=%s" % (pr, f["head_sha"], f["merge_sha"], f["merged_at"]),
                "file %s, file time %s, read %s" % (self.a.gh_facts, iso(os.stat(self.a.gh_facts).st_mtime), iso(self.now)))

    def controls(self):
        d = self.a.controls_dir
        if not d:
            raise Bad("no controls folder given")
        if os.path.islink(d) or not os.path.isdir(d):
            raise Bad("the controls folder is not a folder")
        text, mt = read_text(os.path.join(d, "controls-log.jsonl"), "controls-log")
        mine = []
        for l in whole_lines(text):
            try:
                e = json.loads(l)
            except (ValueError, RecursionError):
                raise Bad("controls-log has a line that is not json") from None
            if not isinstance(e, dict):
                raise Bad("controls-log has a line that is not an object")
            if e.get("target") == self.t:
                mine.append(e)
        live = os.path.isfile(os.path.join(d, "controls.live")) and not os.path.islink(os.path.join(d, "controls.live"))
        return ("log_entries=%d%s controls.live=%s" % (len(mine), (" last=" + json.dumps(mine[-1], sort_keys=True)) if mine else "", "present" if live else "absent"),
                "file %s, file time %s, read %s" % (os.path.join(d, "controls-log.jsonl"), iso(mt), iso(self.now)))

    def notifier_outbox(self):
        rows = load_json(self.a.notifier, "notifier events")
        if isinstance(rows, dict) and isinstance(rows.get("rows"), list):      # row 2232: the export is {"written_at", "rows"}; the same file feeds the six-move check
            rows = rows["rows"]
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise Bad("the notifier file is not a list of rows")
        mine = [r for r in rows if r.get("ticket") == self.t]
        return ("rows=%d sent=%d" % (len(mine), sum(1 for r in mine if r.get("status") == "sent")),
                "file %s, file time %s, read %s" % (self.a.notifier, iso(os.stat(self.a.notifier).st_mtime), iso(self.now)))

    def _stage_hours(self):
        """(text, None) from the stage events (per-stage hours and wall 0-6), or (None, why) when they cannot give it."""
        if self.events is None:
            return None, self.events_why
        if self.row is None:
            return None, self.row_why
        if kv_ledger.numbering_of(self.row) != 2 or any(e.get("actor") == v3_acceptance_run.RENUMBER_ACTOR for e in self.events):
            return None, "the stage numbering of the events is not readable (not 2, or a renumber event)"
        first = {}
        for e in sorted(self.events, key=lambda e: e["ts"]):
            st = v3_acceptance_run.engine_stage(e.get("to"), 2)
            if st is not None and st not in first:
                first[st] = e["ts"]
        missing = [s for s in PATH if s not in first]
        if missing:
            return None, "no stage entry time for stage %s" % ",".join(map(str, missing))
        if any(first[b] < first[a] for a, b in zip(PATH, PATH[1:])):
            return None, "the stage entry times are not in stage order"
        held = ["%d:%.1fh" % (a, (first[b] - first[a]) / 3600.0) for a, b in zip(PATH, PATH[1:])]
        return "wall_0_to_6=%.1fh held %s" % ((first[6] - first[0]) / 3600.0, " ".join(held)), None

    def _current_stage(self):
        """(text, None) from the row's `entered` (row 2207: the entry time of the CURRENT stage only, overwritten by each move), or (None, why)."""
        if self.row is None:
            return None, self.row_why
        t, st = self.row.get("entered"), self.row.get("stage")
        if isinstance(t, bool) or not isinstance(t, int) or t <= 0 or isinstance(st, bool) or not isinstance(st, int):
            return None, "the row has no readable entered time or stage"
        if t > self.now:
            return None, "the row's entered time is in the future"
        return "current stage %d entered %s held so far %.1fh" % (st, iso(t), (self.now - t) / 3600.0), None

    def wall_time(self):
        """Rule (PM ruling, row 2231 AP6): per-stage hours and wall 0-6 come from the stage events; the current stage comes from the row's `entered`
        (it holds only the current stage entry, never a log); neither readable = NOT CHECKED; a file time is never used."""
        hours, why_h = self._stage_hours()
        cur, why_c = self._current_stage()
        if hours is None and cur is None:
            raise Bad("%s; %s" % (why_h, why_c))
        parts = [hours if hours is not None else "wall_0_to_6=NOT CHECKED (%s)" % why_h, cur if cur is not None else "current stage NOT CHECKED (%s)" % why_c]
        return ("; ".join(parts), "stage events ENGINE_EVENTS ts and row entered of ticket %s, read %s" % (self.t, iso(self.now)))

    def six_move_check(self):
        argv = [self.t]
        for flag, v in (("--items", self.a.items), ("--board-orders", self.a.board_orders), ("--notifier", self.a.notifier), ("--messages", self.a.messages)):
            if v is not None:
                argv += [flag, v]
        out = []
        rc = v3_acceptance_run.main(argv, out=out.append, opener=self.opener, reader=self.reader, now=self.now)
        if rc == 2:
            raise Bad(" / ".join(x.replace(NC + ": ", "", 1) for x in out) or "the reader gave no line")
        if rc == 1:
            self.fail = True
        return ("%s (rc %d) %s [%s]" % ("FAIL" if rc == 1 else "PASS", rc, out[-1] if out else "", " / ".join(out[:-1])), "v3_acceptance_run.main (row 2206) via v3_acceptance.check, read %s" % iso(self.now))

    def lines(self):
        out, bad = [], 0
        for name in FIELDS:
            try:
                value, source = getattr(self, name)()
                out.append("\t".join((name, clean(value), clean(source))))
            except Bad as e:
                bad += 1
                out.append("\t".join((name, NC, clean(str(e)))))
            except Exception as e:      # noqa: BLE001  a surprise is NOT CHECKED, never a traceback
                bad += 1
                out.append("\t".join((name, NC, "could not be read: " + type(e).__name__)))
        out.append("fields=%d read=%d not_checked=%d" % (len(FIELDS), len(FIELDS) - bad, bad))
        return out, bad


def save(path, lines):
    """Atomic: temp file in the same folder, fsync, rename. Raises OSError; the old file is then untouched and no temp file is left."""
    if os.path.islink(path) or os.path.isdir(path):
        raise OSError("the save path is a symlink or a folder")
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".acceptance_evidence.", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write("\n".join(lines) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None, out=print, opener=None, reader=None, now=None):
    raw, out = out, (lambda x: raw(clean(x, 2000)))
    argv = sys.argv[1:] if argv is None else argv
    if not isinstance(argv, list) or any(not isinstance(x, str) for x in argv):
        out("%s: arguments are not all text" % NC)
        return 2
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ticket")
    for f in ("--items", "--board-orders", "--notifier", "--messages", "--fix-log", "--job-log", "--gh-facts", "--controls-dir", "--watch-log", "--save"):
        ap.add_argument(f)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    t = v3_acceptance.norm_ticket(a.ticket)      # row 2211
    if t is None or t == "0":
        out("%s: the ticket must be a whole number (1 to 18 digits)" % NC)
        return 2
    try:
        lines = _run(t, a, opener, reader, now)
    except Exception as e:      # noqa: BLE001
        out("%s: acceptance_evidence could not finish (%s)" % (NC, type(e).__name__))
        return 2
    for l in lines[0]:
        raw(l)
    rc = 1 if lines[2] else 2 if lines[1] else 0
    if a.save is not None:
        try:
            save(a.save, lines[0])
        except OSError as e:
            out("%s: the printout could not be saved (%s)" % (NC, type(e).__name__))
            return 2
    return rc


def _run(t, a, opener, reader, now):
    import time
    r = Run(t, a, opener or kv_ledger.cli_open, reader, int(time.time()) if now is None else now)
    lines, bad = r.lines()
    return lines, bad, r.fail


if __name__ == "__main__":
    sys.exit(main())
