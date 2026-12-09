"""Row 2048 (G11): the up-to-date tower state file. Reads Prometheus on the tower (HTTP GET only, the one --prom URL, normally http://127.0.0.1:9090, which scrapes node_exporter :9100 on each box)
and writes ONE JSON state file of box health for Jarvis. Read-only toward every box and toward Prometheus.

  python3 tools/box_state.py --prom URL --boxes FILE --state FILE [--write]      dry by default: prints the state JSON and the summary line, writes nothing
  python3 tools/box_state.py --print-cron --prom URL --boxes FILE --state FILE    prints a comment line and one `*/5 * * * *` crontab line (flock); installs nothing, writes nothing

--boxes: a text file, one box name per line (blank lines and lines starting # are ignored) or a JSON list of names; a name is letters, digits, . _ - only (it goes into a PromQL regex). The tool never guesses the list.
State file: {"read_time", "source", "boxes": {name: {"up", "load_per_core", "mem_free_pct", "disk_free_pct", "heartbeat_age_s": {"value", "read_time"} (up also "not_checked" text when false), "read_time"}}}.
Computed here from the raw samples: load per core = node_load1 / CPU count (node_cpu_seconds_total mode idle), memory free % = MemAvailable / MemTotal, disk free % = avail / size of the root filesystem (the largest series of mountpoint "/").
heartbeat_age_s = seconds since the box's last good scrape (the Prometheus up sample), NOT the kv-exporter job heartbeat. A box with up 0, no up sample or an up sample older than 45 s (3 scrapes) is up:false with
NOT CHECKED text and null values, never an old value; a single value with no fresh sample is null with a null read_time. Prometheus unreachable or an answer that is not a Prometheus vector: every box NOT CHECKED, exit 2, the existing file untouched.
Write: a temp file in the same folder, read back, then os.replace; a failure leaves the old file whole and no temp file.
Printed lines: `NOT CHECKED: box <name>: <why>`; `box-state <ts Dubai> mode=<dry|write> boxes=<n> up=<n> not_checked=<n> written=<path or ->`; `NOT CHECKED: state file <path>: <why>` (a failed write);
`REFUSED: --prom <v>: <why>` and `REFUSED: --boxes <path>: <why>` (a bad flag; nothing is read or written). Exit 0 = Prometheus answered (a box that is down is a reading, shown as not_checked); 2 = not checked or refused.
LIMIT: not run against the live Prometheus (NOT CHECKED); the metric and label names are the node_exporter defaults."""
import argparse
import datetime
import json
import os
import re
import shlex
import stat
import sys
import tempfile
import time
import urllib.parse
import urllib.request

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
FRESH_S = 45
TIMEOUT_S = 10
DEADLINE_S = 20      # one query, start to last byte: a total wall-clock cap (row 2185), checked after every socket read
SKEW_S = 5           # a sample stamped more than this far ahead of now is not fresh
NAME = re.compile(r"[A-Za-z0-9._-]{1,63}\Z")
VALUES = ("load_per_core", "mem_free_pct", "disk_free_pct")


class Down(Exception):
    """Prometheus could not be read or its answer is not a vector."""


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).isoformat(timespec="seconds")


def read_boxes(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)      # O_NONBLOCK: a FIFO opens at once instead of waiting for a writer
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, encoding="utf-8", closefd=False) as f:
            text = f.read(65537)
    finally:
        os.close(fd)
    if len(text.encode("utf-8")) > 65536:
        raise ValueError("file is over 65536 bytes")
    s = text.strip()
    if s.startswith("["):
        try:
            names = json.loads(s)
        except RecursionError:
            raise ValueError("the list is nested too deep") from None
        if not isinstance(names, list):
            raise ValueError("not a list")
    else:
        names = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not names:
        raise ValueError("no box names")
    for n in names:
        if not isinstance(n, str) or not NAME.match(n):
            raise ValueError("bad box name %r" % (str(n)[:40],))
    if len(set(names)) != len(names):
        raise ValueError("a box name twice")
    return names


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def get_vector(prom, query):
    """ONE HTTP GET to <prom>/api/v1/query. -> the list of {metric, value}; raises Down."""
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": query})
    try:
        end = time.monotonic() + DEADLINE_S
        with OPENER.open(urllib.request.Request(url, method="GET"), timeout=TIMEOUT_S) as r:
            buf = b""
            while len(buf) <= 8 * 1024 * 1024:
                if time.monotonic() > end:
                    raise TimeoutError("deadline")
                chunk = r.read1(65536)      # returns after ONE socket read: the deadline is checked after every chunk, not after 65536 bytes
                if not chunk:
                    break
                buf += chunk
            data = json.loads(buf.decode("utf-8"))
    except Exception as e:      # noqa: BLE001  (a refused connection, a timeout, a 500, bad JSON: all the same, NOT CHECKED)
        raise Down("Prometheus %s: %s" % (urllib.parse.urlsplit(prom).netloc, type(e).__name__)) from None
    res = data.get("data", {}).get("result") if isinstance(data, dict) and data.get("status") == "success" and isinstance(data.get("data"), dict) else None
    if not isinstance(res, list):
        raise Down("Prometheus %s: the answer is not a vector" % urllib.parse.urlsplit(prom).netloc)
    return res


def box_of(metric):
    inst = metric.get("instance") if isinstance(metric, dict) else None
    return re.sub(r":[0-9]+\Z", "", inst) if isinstance(inst, str) else None


def number(v):
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def table(vec):
    """-> {(box, series labels): (value, sample ts)} for the readable samples."""
    out = {}
    for r in vec:
        try:
            m, (ts, val) = r["metric"], r["value"]
        except (KeyError, TypeError, ValueError):
            continue
        b, x, t = box_of(m), number(val), number(ts)
        if not isinstance(m, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in m.items()):
            continue
        if b is not None and x is not None and t is not None and 0 <= t < 1e11:
            out[(b, tuple(sorted((k, v) for k, v in m.items() if k not in ("__name__", "instance"))))] = (x, t)
    return out


def one(tab, box):
    """The one sample of a box, or None: no series, or more than one (which one is meant is not guessed)."""
    got = [v for (b, _), v in tab.items() if b == box]
    return got[0] if len(got) == 1 else None


def fresh(ts, now):
    return -SKEW_S <= now - ts <= FRESH_S


def sane(x, top=None):
    return x is not None and x >= 0 and (top is None or x <= top)


def _stale(up, n, now):
    """row 2256: True when box n has no up sample, or its single up sample is not fresh."""
    got = [v for (b, _), v in up.items() if b == n]
    return not got or (len(got) == 1 and not fresh(got[0][1], now))


def read_state(prom, names, now):
    sel = 'instance=~"^(%s)(:9100)?$"' % "|".join(n.replace(".", "\\\\.") for n in names)
    q = lambda metric, extra="": get_vector(prom, "%s{%s%s}" % (metric, sel, extra))      # noqa: E731
    up = table(q("up"))
    if not any(one(up, n) or sum(1 for (bx, _) in up if bx == n) for n in names):
        raise Down("Prometheus answered no up sample for any box (a wrong --prom or a restart)")      # all boxes null is not a reading (row 2185)
    if all(_stale(up, n, now) for n in names):
        raise Down("no box has a fresh up sample (all STALE: no sample or an up sample too old to trust), the old file is kept (row 2256)")      # STALE = no up sample or one older than FRESH_S; a fresh up 0 is a true Down and is still written; two series for one box is a conflict, not STALE (never guessed, written as up false with its reason)
    load = table(q("node_load1"))
    cpus = table(get_vector(prom, "count by (instance) (node_cpu_seconds_total{%s,mode=\"idle\"})" % sel))
    ma, mt = table(q("node_memory_MemAvailable_bytes")), table(q("node_memory_MemTotal_bytes"))
    da, ds = table(q("node_filesystem_avail_bytes", ',mountpoint="/"')), table(q("node_filesystem_size_bytes", ',mountpoint="/"'))
    boxes = {}
    for n in names:
        u = one(up, n)
        why = None
        if u is None:
            why = "more than one up series" if sum(1 for (bx, _) in up if bx == n) > 1 else "no up sample"
        elif not fresh(u[1], now):
            why = "the last up sample is %d s from now (fresh means within %d s)" % (now - u[1], FRESH_S)
        elif u[0] != 1:
            why = "up 0 (the scrape failed)"
        nullv = {"value": None, "read_time": None}
        b = {"up": {"value": why is None, "read_time": iso(u[1]) if u else None}, "read_time": iso(now)}
        for k in VALUES + ("heartbeat_age_s",):
            b[k] = dict(nullv)
        if why:
            b["up"]["not_checked"] = why
        else:
            b["heartbeat_age_s"] = {"value": int(round(now - u[1])), "read_time": iso(u[1])}
            lo, cp = one(load, n), one(cpus, n)
            if lo and cp and cp[0] > 0 and lo[0] >= 0 and fresh(min(lo[1], cp[1]), now) and fresh(max(lo[1], cp[1]), now):
                b["load_per_core"] = {"value": round(lo[0] / cp[0], 4), "read_time": iso(min(lo[1], cp[1]))}
            av, tt = one(ma, n), one(mt, n)
            if av and tt and tt[0] > 0 and 0 <= av[0] <= tt[0] and fresh(min(av[1], tt[1]), now) and fresh(max(av[1], tt[1]), now):
                b["mem_free_pct"] = {"value": round(100.0 * av[0] / tt[0], 2), "read_time": iso(min(av[1], tt[1]))}
            sizes = sorted(((v[0], k) for (bx, k), v in ds.items() if bx == n), reverse=True)      # the largest root filesystem series
            if sizes and sizes[0][0] > 0 and (n, sizes[0][1]) in da:
                a, s = da[(n, sizes[0][1])], ds[(n, sizes[0][1])]
                if 0 <= a[0] <= s[0] and fresh(min(a[1], s[1]), now) and fresh(max(a[1], s[1]), now):
                    b["disk_free_pct"] = {"value": round(100.0 * a[0] / s[0], 2), "read_time": iso(min(a[1], s[1]))}
        boxes[n] = b
    return boxes


def write_atomic(path, text):
    """temp file in the same folder, read back as JSON, then os.replace; any failure leaves the old file and no temp file."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".box_state.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        with open(tmp, encoding="utf-8") as f:
            json.load(f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cron_lines(a):
    d = os.path.dirname(os.path.abspath(a.state))
    tool = os.path.abspath(__file__)
    cmd = "%s %s --prom %s --boxes %s --state %s --write" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.prom), shlex.quote(a.boxes), shlex.quote(a.state))
    return ["# box-state every 5 minutes: install by hand with crontab -e (this tool installs nothing); the state folder must exist: mkdir -p %s" % shlex.quote(d),
            "*/5 * * * * flock -n %s timeout -k 10 120 %s >> %s 2>&1 || echo \"NOT CHECKED: box-state did not run or did not finish (lock held, timeout or error)\" >> %s" % (shlex.quote(os.path.join(d, "box-state.cron.lock")), cmd, shlex.quote(os.path.join(d, "box-state.cron.log")), shlex.quote(os.path.join(d, "box-state.cron.log")))]


def main(argv=None, now=None, out=print):
    ap = argparse.ArgumentParser(description="row 2048: box health state file from Prometheus", allow_abbrev=False)
    ap.add_argument("--prom", required=True, metavar="URL")
    ap.add_argument("--boxes", required=True, metavar="FILE")
    ap.add_argument("--state", required=True, metavar="FILE")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        u = urllib.parse.urlsplit(a.prom)
        u.port      # noqa: B018  (a bad port raises here)
    except ValueError:
        u = None
    if u is not None and (u.username is not None or u.password is not None):
        out("REFUSED: --prom (the URL): no user or password in the URL")
        return 2
    if not (u and u.scheme in ("http", "https") and u.netloc and not u.query and not u.fragment):
        out("REFUSED: --prom %s: not an http or https URL" % (a.prom[:80],))
        return 2
    try:
        names = read_boxes(a.boxes)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        out("REFUSED: --boxes %s: %s" % (a.boxes, str(e)[:100] or type(e).__name__))
        return 2
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    now = float(now if now is not None else __import__("time").time())
    stamp = datetime.datetime.fromtimestamp(now, DUBAI).strftime("%Y-%m-%d %H:%M:%S")
    mode = "write" if a.write else "dry"
    try:
        boxes = read_state(a.prom, names, now)
        rc = 0
    except Down as e:
        boxes = {n: {"up": {"value": False, "read_time": None, "not_checked": str(e)}, "read_time": iso(now), **{k: {"value": None, "read_time": None} for k in VALUES + ("heartbeat_age_s",)}} for n in names}
        rc = 2
    bad = [n for n in names if not boxes[n]["up"]["value"]]
    for n in bad:
        out("NOT CHECKED: box %s: %s" % (n, boxes[n]["up"]["not_checked"]))
    state = {"read_time": iso(now), "source": a.prom, "boxes": boxes}
    text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    written = "-"
    if a.write and rc == 0:
        try:
            write_atomic(a.state, text)
            written = a.state
        except (OSError, ValueError) as e:
            out("NOT CHECKED: state file %s: %s" % (a.state, str(e)[:100] or type(e).__name__))
            rc = 2
    if not a.write:
        out(text.rstrip("\n"))
    out("box-state %s mode=%s boxes=%d up=%d not_checked=%d written=%s" % (stamp, mode, len(names), len(names) - len(bad), len(bad), written))
    return rc


if __name__ == "__main__":
    sys.exit(main())
