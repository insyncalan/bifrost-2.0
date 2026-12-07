#!/usr/bin/env python3
"""Row 2228 (plan row N10): the daily escalation and improvement digest FILE. READ ONLY: it writes the --out file and nothing else (no ledger, no KV write, no network, no board, no GitHub). The retro stays Wanda's: this writes no retro.

    python3 tools/daily_digest.py --out DIR/daily-digest-{day}.md --kv [--logs-dir DIR] [--facts-dir DIR] [--stuck-hours N] [--day YYYY-MM-DD]
    python3 tools/daily_digest.py --print-cron --out DIR/daily-digest-{day}.md [--kv-less options as above] [--python PATH] [--checkout DIR]

ONE markdown file with four headings: '# Daily digest YYYY-MM-DD (Dubai)', '## Escalations of the day', '## Stuck rows', '## NOT CHECKED'. The Dubai day is computed from now with a fixed +04:00 offset; --day overrides it.
--out is the file: its name must contain the Dubai day and end .md or .txt ({day} in it is replaced by the day), its folder must exist, an existing target must be a regular file (a symlink, folder or FIFO is REFUSED, nothing is followed).
Written atomically: a tmp file in the same folder, fsync, os.replace; no tmp file is left behind.
Sources (each one named in NOT CHECKED with the reason when it could not be read; an empty list always says 'none (checked ...)', never silence):
  KV rows: --kv, read only through kv_ledger.cli_open('daily-digest') -> rows() (the same path as the other tools; the KV object is only asked for rows(), failed_lines(), close()). Without --kv: NOT CHECKED 'KV not asked'.
  tick logs: --logs-dir, every regular file of the folder (no sub folder walk): a JSON object line {kind: escalation, job, since, ts} with ts in the Dubai day is an escalation of the day (the heartbeat escalation line, bifrost/heartbeat.py). Text lines are skipped: they carry no date.
  gh facts: --facts-dir, the <ticket>-<head8>.json files of tools/gh_facts_collect.py; a stuck row shows its head8 or 'no facts file'.
Stuck rows: a KV row at engine stage 1..4 (4R = sub_state rework) whose `entered` (a whole number, the only clock: ts is NOT used) is OLDER than --stuck-hours (default 24; exactly the limit is not stuck). A row with no usable `entered` is NOT CHECKED. Stage 0, 5 and 6 are never stuck.
Limits: a file over 8 MiB, a line nested too deep for json, a non UTF-8 file, a symlink, FIFO or sub folder in a source folder is NOT CHECKED by name; the lists show 200 items then 'and N more'.
Exit 0 = every source checked and the file written; 2 = REFUSED, a usage error, or anything NOT CHECKED (the file is still written with its NOT CHECKED section, except for a REFUSED/usage error). Never a traceback.
NOT CHECKED: the live KV, the tower python, the real cron and the real tick logs (tests use fakes and temp folders)."""
import argparse
import datetime
import json
import math
import os
import re
import shlex
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402  (open_regular: lstat, no block, no symlink; safe_line)
from bifrost import kv_ledger  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
DEFAULT_STUCK_HOURS = 24
MAX_FILE = 8 * 1024 * 1024
MAX_ENTRIES = 5000
SHOW = 200
_UNSET = object()
DAY_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
FACTS_RE = re.compile(r"([0-9]+)-([0-9a-f]{8})\.json")
KV_BY = "daily-digest"


class Refused(Exception):
    pass


def _s(x, n=120):
    try:
        t = str(x)
    except Exception:      # a huge int or a broken __str__
        t = "<unprintable %s>" % type(x).__name__
    return exit_tick.safe_line(t)[:n]


def _usable(ts):
    """A finite whole or real number (not a bool) from 0 to 10**15."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    try:
        return math.isfinite(ts) and 0 <= ts <= 10 ** 15
    except (OverflowError, ValueError):
        return False


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%Y-%m-%d %H:%M:%S +04:00")


def dubai_day(now):
    return datetime.datetime.fromtimestamp(now, DUBAI).strftime("%Y-%m-%d")


def day_window(day):
    d = datetime.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=DUBAI)
    start = int(d.timestamp())
    return start, start + 86400


def _hours(text):
    if not isinstance(text, str) or not re.fullmatch("[0-9]+", text) or not 1 <= int(text) <= 8760:
        raise argparse.ArgumentTypeError("--stuck-hours must be a whole number 1..8760, got %r" % _s(text))
    return int(text)


def _day_arg(text):
    if not isinstance(text, str) or not DAY_RE.fullmatch(text):
        raise argparse.ArgumentTypeError("--day must be YYYY-MM-DD, got %r" % _s(text))
    try:
        datetime.datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError("--day is not a real date: %r" % _s(text)) from None
    return text


def _read_regular(path):
    """bytes of a regular file of at most MAX_FILE; a symlink, folder, FIFO, too big file raises ValueError/OSError (the caller says NOT CHECKED with the reason)."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise ValueError("a symlink")
    if stat.S_ISDIR(st.st_mode):
        raise ValueError("a folder")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("not a regular file")
    if st.st_size > MAX_FILE:
        raise ValueError("too large (over %d bytes)" % MAX_FILE)
    fd = exit_tick.open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= MAX_FILE:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_FILE:
        raise ValueError("too large (over %d bytes)" % MAX_FILE)
    return data


def _folder(path, label, flag):
    """-> (sorted names, NOT CHECKED lines). A missing, symlinked or non-folder path is the reason, names past MAX_ENTRIES are counted."""
    if path is None:
        return None, ["%s: %s not given" % (label, flag)]
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return None, ["%s: %s is a symlink, not read" % (label, _s(path))]
        if not stat.S_ISDIR(st.st_mode):
            return None, ["%s: %s is not a folder" % (label, _s(path))]
        names = sorted(os.listdir(path))
    except (OSError, ValueError) as e:
        return None, ["%s: %s cannot be read (%s)" % (label, _s(path), _s(getattr(e, "strerror", None) or type(e).__name__))]
    nc = []
    if len(names) > MAX_ENTRIES:
        nc.append("%s: %d more entries than the %d read, not read" % (label, len(names) - MAX_ENTRIES, MAX_ENTRIES))
        names = names[:MAX_ENTRIES]
    return names, nc


def escalations(logs_dir, start, end):
    """-> (list of {job, since, ts, file}, files checked or None, NOT CHECKED lines). Only JSON object lines of kind 'escalation' count."""
    names, nc = _folder(logs_dir, "tick logs", "--logs-dir")
    if names is None:
        return [], None, nc
    found, checked, bad = [], 0, 0
    for n in names:
        p = os.path.join(logs_dir, n)
        try:
            data = _read_regular(p)
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            nc.append("tick logs: file %s is not UTF-8, not read" % _s(n))
            continue
        except (OSError, ValueError) as e:
            nc.append("tick logs: file %s not read (%s)" % (_s(n), _s(getattr(e, "strerror", None) or e)))
            continue
        got, bad_here, deep = [], 0, False
        for ln in text.split("\n"):
            if "escalation" not in ln:
                continue
            try:
                r = json.loads(ln)
            except RecursionError:
                deep = True
                break
            except ValueError:
                if '"escalation"' in ln:
                    bad_here += 1      # an escalation line that is not readable json is never skipped silently
                continue
            if not isinstance(r, dict) or r.get("kind") != "escalation":
                continue
            if not isinstance(r.get("job"), str) or not _usable(r.get("ts")):
                bad_here += 1
                continue
            if start <= r["ts"] < end:
                got.append({"job": r["job"], "since": r.get("since"), "ts": r["ts"], "file": n})
        if deep:
            nc.append("tick logs: file %s has a line nested too deep for json, not read" % _s(n))
            continue
        checked += 1
        found += got
        bad += bad_here
    if bad:
        nc.append("tick logs: %d escalation lines have no usable job or ts (not listed)" % bad)
    found.sort(key=lambda e: (e["ts"], e["job"], e["file"]))
    return found, checked, nc


def facts_index(facts_dir):
    """-> ({ticket text: [head8]} or None, NOT CHECKED lines). A file that is not a regular json object file of the <ticket>-<head8>.json name is NOT CHECKED by name."""
    names, nc = _folder(facts_dir, "gh facts", "--facts-dir")
    if names is None:
        return None, nc
    idx = {}
    for n in names:
        m = FACTS_RE.fullmatch(n)
        if not m:
            nc.append("gh facts: file %s has not the name <ticket>-<head8>.json, not read" % _s(n))
            continue
        try:
            obj = json.loads(_read_regular(os.path.join(facts_dir, n)).decode("utf-8"))
        except (OSError, ValueError, RecursionError) as e:      # UnicodeDecodeError and json errors are ValueError
            nc.append("gh facts: file %s not read (%s)" % (_s(n), _s(getattr(e, "strerror", None) or e if not isinstance(e, RecursionError) else "nested too deep")))
            continue
        if not isinstance(obj, dict):
            nc.append("gh facts: file %s is not a json object" % _s(n))
            continue
        idx.setdefault(m.group(1), []).append(m.group(2))
    return idx, nc


def stuck_rows(rows, now, hours):
    """PURE. -> (list of {ticket, stage, age_h, entered}, rows looked at, NOT CHECKED lines)."""
    if not isinstance(rows, dict):
        return [], None, ["KV rows: the read is not an object (%s), no row checked" % type(rows).__name__]
    stuck, nc, seen = [], [], 0
    for t, r in rows.items():
        try:
            st, _prov = kv_ledger.row_engine_stage(r, t)
            if st is None:
                nc.append("ticket %s: no row object" % _s(t))
                continue
            if st not in (1, 2, 3, 4):
                continue
            seen += 1
            e = r.get("entered")
            if isinstance(e, bool) or not isinstance(e, int) or not 0 < e <= now or e > 10 ** 15:
                nc.append("ticket %s: no usable entered (a whole number up to now), stage age not checked" % _s(t))
                continue
            age = now - e
            if age > hours * 3600:
                name = "4R Rework" if r.get("sub_state") == "rework" else kv_ledger.STAGE_NAMES_KV[st]
                stuck.append({"ticket": _s(t), "stage": name, "age_h": age // 3600, "entered": e, "age": age})
        except Exception as ex:      # one bad row never stops the others (NotChecked, TypeError from a bad sub_state, ...)
            nc.append("ticket %s: not checked (%s)" % (_s(t), _s(str(ex) if isinstance(ex, kv_ledger.NotChecked) else type(ex).__name__)))
    stuck.sort(key=lambda s: (-s["age"], s["ticket"]))
    return stuck, seen, nc


def _bounded(lines):
    out = list(lines[:SHOW])
    if len(lines) > SHOW:
        out.append("and %d more" % (len(lines) - SHOW))
    return out


def render(day, hours, esc, esc_checked, stuck, rows_seen, facts, not_checked):
    out = ["# Daily digest %s (Dubai)" % day, "", "Read only: this file is the only thing the script writes. The retro is not here.", "", "## Escalations of the day", ""]
    if esc_checked is None:
        out.append("not checked (see NOT CHECKED)")
    elif not esc:
        out.append("none (checked %d files)" % esc_checked)
    else:
        out += _bounded(["- job %s since %s raised %s (file %s)" % (_s(e["job"]), _iso(e["since"]) if _usable(e["since"]) else "unknown", _iso(e["ts"]), _s(e["file"])) for e in esc])
    out += ["", "## Stuck rows", "", "Stage age older than %d h (row field entered; ts is not used)." % hours, ""]
    if rows_seen is None:
        out.append("not checked (see NOT CHECKED)")
    elif not stuck:
        out.append("none (checked %d rows at stage 1..4)" % rows_seen)
    else:
        lines = []
        for s in stuck:
            extra = ""
            if facts is not None:
                h = facts.get(s["ticket"])
                extra = ", facts %s" % ",".join(sorted(h)) if h else ", no facts file"
            lines.append("- ticket %s %s %d h (entered %s%s)" % (s["ticket"], s["stage"], s["age_h"], _iso(s["entered"]), extra))
        out += _bounded(lines)
    out += ["", "## NOT CHECKED", ""]
    out += _bounded(["- " + _s(x, 300) for x in not_checked]) if not_checked else ["none"]
    return "\n".join(out) + "\n"


def write_atomic(path, text):
    """tmp file in the same folder (O_EXCL, no symlink), fsync, os.replace. Raises OSError; a failed write leaves no tmp file."""
    tmp = os.path.join(os.path.dirname(path), ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    fd = exit_tick.open_regular(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "replace"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def check_out(out, day):
    """-> the resolved path, or raises Refused."""
    if not isinstance(out, str) or not out or "\x00" in out:
        raise Refused("REFUSED: --out must be a file path")
    path = out.replace("{day}", day)
    base = os.path.basename(path)
    if day not in base or not base.endswith((".md", ".txt")):
        raise Refused("REFUSED: the --out file name must contain the Dubai day %s and end .md or .txt" % day)
    parent = os.path.dirname(path) or "."
    try:
        if not stat.S_ISDIR(os.stat(parent).st_mode):
            raise Refused("REFUSED: the --out folder is not a folder")
        try:
            if not stat.S_ISREG(os.lstat(path).st_mode):
                raise Refused("REFUSED: --out exists and is not a regular file (symlink, folder or FIFO)")
        except FileNotFoundError:
            pass
    except OSError as e:
        raise Refused("REFUSED: --out cannot be used (%s)" % _s(e.strerror or type(e).__name__)) from None
    return path


def cron_lines(a):
    outdir = os.path.dirname(a.out) or "."
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "daily_digest.py")
    cmd = [a.python, tool, "--kv", "--out", a.out]
    for flag, v in (("--logs-dir", a.logs_dir), ("--facts-dir", a.facts_dir)):
        if v:
            cmd += [flag, v]
    cmd += ["--stuck-hours", str(a.stuck_hours)]
    q = shlex.quote
    return ["# once, by hand, before installing the line below: mkdir -p %s" % q(outdir), "CRON_TZ=Asia/Dubai",
            "30 3 * * * timeout -k 10 600 flock -n %s %s >> %s 2>&1" % (q(os.path.join(outdir, "daily-digest.cron.lock")), " ".join(q(c) for c in cmd), q(os.path.join(outdir, "daily-digest.cron.out")))]


def read_kv(kv_open):
    """-> (ok, rows, NOT CHECKED lines). The KV object is asked for rows(), failed_lines() and close() only."""
    try:
        kvl = kv_open(KV_BY)
    except Exception as e:
        return False, None, ["KV rows: the KV could not be opened (%s)" % _s(type(e).__name__)]
    if kvl is None:
        return False, None, ["KV rows: the KV could not be opened (see the line on stderr)"]
    try:
        try:
            rows = kvl.rows()
            failed = list(kvl.failed_lines())
        except Exception as e:
            return False, None, ["KV rows: the read failed (%s)" % _s(str(e) if isinstance(e, kv_ledger.NotChecked) else type(e).__name__)]
        return True, rows, [_s(x, 300) for x in failed]
    finally:
        try:
            kvl.close()
        except Exception:
            pass


def _main(args, out, now, kv_open):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--out")
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--logs-dir")
    ap.add_argument("--facts-dir")
    ap.add_argument("--stuck-hours", type=_hours, default=DEFAULT_STUCK_HOURS)
    ap.add_argument("--day", type=_day_arg)
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(args)
    except SystemExit:
        return 2
    if a.print_cron:
        if not a.out or "{day}" not in a.out:
            out("REFUSED: --print-cron needs --out with {day} in the file name")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if now is _UNSET:
        import time
        now = time.time()
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now) or not 0 <= now <= 10 ** 12:
        out("REFUSED: now is not a usable time")
        return 2
    now = int(now)
    day = a.day or dubai_day(now)
    if a.out is None:
        out("REFUSED: --out is required")
        return 2
    try:
        path = check_out(a.out, day)
    except Refused as e:
        out(str(e))
        return 2
    start, end = day_window(day)
    nc = []
    rows, rows_seen, stuck = None, None, []
    if a.kv:
        ok, rows, kv_nc = read_kv(kv_open or kv_ledger.cli_open)
        if not ok:
            nc += kv_nc
        else:
            stuck, rows_seen, row_nc = stuck_rows(rows, now, a.stuck_hours)
            nc += kv_nc + row_nc
    else:
        nc.append("KV rows: KV not asked (--kv not given)")
    esc, esc_checked, esc_nc = escalations(a.logs_dir, start, end)
    facts, facts_nc = facts_index(a.facts_dir)
    nc += esc_nc + facts_nc
    text = render(day, a.stuck_hours, esc, esc_checked, stuck, rows_seen, facts, nc)
    try:
        write_atomic(path, text)
    except (OSError, ValueError) as e:
        out("NOT CHECKED: the digest file was not written (%s)" % _s(getattr(e, "strerror", None) or type(e).__name__))
        return 2
    out("daily_digest %s escalations=%s stuck=%s not_checked=%d file=%s" % (day, "not_checked" if esc_checked is None else len(esc), "not_checked" if rows_seen is None else len(stuck), len(nc), _s(path)))
    return 2 if nc else 0


def main(argv=None, out=print, now=_UNSET, kv_open=None):
    """a crash that is not a named case is NOT CHECKED, rc 2: never a traceback"""
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    try:
        return _main(list(sys.argv[1:] if argv is None else argv), out, now, kv_open)
    except Exception as e:
        out("NOT CHECKED: daily_digest stopped (%s)" % type(e).__name__)
        return 2


if __name__ == "__main__":
    sys.exit(main())
