#!/usr/bin/env python3
"""release_exec: the dry consumer of STATE/release-send.jsonl (G11, row NEW-N10a). It plans the release steps of each publish request and does only READ steps.

    python3 tools/release_exec.py --state-dir DIR [--repo-dir DIR]
    python3 tools/release_exec.py --print-cron --state-dir DIR [--repo-dir DIR] [--python PATH] [--logs-dir DIR]

DRY ONLY: no write flag (`--apply` is refused, exit 1, nothing read). Reads DIR/release-send.jsonl and DIR/cut.json; step 3 is one Dum-E READ `release.list`, step 4 one check_release_assets.py --draft TAG; the publish step is printed as held (row NEW-N10b).
One line per step, one json line per step that ran in DIR/release-exec-log.jsonl, a last line `release-exec run ... mode=dry`.
Exit 0 = every step ok or held (also a held lock or no send file), 1 = REFUSED, 2 = any fail or NOT CHECKED. The tower python, crontab and timezone are NOT CHECKED."""
import argparse
import fcntl
import json
import os
import shlex
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import release_exec as rx  # noqa: E402

CRON_MINUTE = 25      # after the release tick at minute 20
MAX_SEND_BYTES = 64 * 1024 * 1024
MAX_CUT_BYTES = 1024 * 1024
ASSETS_TIMEOUT = 300


class LogFailed(Exception):
    pass


def read_text(path, limit):
    """-> (text, None) or (None, why); why "missing" for a file that is not there. A symlink, a FIFO or a directory is never opened."""
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return None, "is a symlink"
        if not stat.S_ISREG(st.st_mode):
            return None, "is not a regular file"
        if st.st_size > limit:
            return None, "is larger than %d bytes" % limit
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
        return raw.decode("utf-8"), None
    except FileNotFoundError:
        return None, "missing"
    except UnicodeDecodeError:
        return None, "is not UTF-8"
    except OSError as e:
        return None, "cannot be read (%s)" % type(e).__name__


def lock(state_dir):
    path = os.path.join(state_dir, "release-exec.lock")
    if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):      # a FIFO would block the open for ever
        raise NotADirectoryError("%s is not a regular file" % path)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def append_log(path, rec):
    """Append one json line, fsync; a partial last line is cut off first. Raises OSError."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None:
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        if st.st_size > MAX_SEND_BYTES:
            raise OSError("log larger than %d bytes" % MAX_SEND_BYTES)
        with open(path, "rb") as f:
            raw = f.read()
        if raw and not raw.endswith(b"\n"):
            os.truncate(path, raw.rfind(b"\n") + 1)
    with open(path, "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def real_reader():
    """-> reader(op, target, payload): a Dum-E READ op as requester release_exec, fresh key; the reply's detail or None."""
    def reader(op, target, payload):
        sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
        import dume_client
        res = dume_client.send(op, "code", target, payload, "release_exec", "release_exec:rd:%s:%d" % (op, time.time_ns() // 1000), wait=90)
        d = (res or {}).get("detail")
        return d if dume_client.ok(res) and isinstance(d, dict) else None
    return reader


def real_assets(repo_dir):
    """-> assets(tag) = (exit code, text) of check_release_assets.py --draft TAG (argument list, no shell)."""
    def assets(tag):
        r = subprocess.run(["python3", os.path.join(repo_dir, "engine", "release", "check_release_assets.py"), "--draft", tag], capture_output=True, text=True, timeout=ASSETS_TIMEOUT)
        return r.returncode, r.stdout
    return assets


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    ck = a.repo_dir
    cmd = "%s %s --state-dir %s --repo-dir %s" % (shlex.quote(a.python), shlex.quote(os.path.join(ck, "tools", "release_exec.py")), shlex.quote(a.state_dir), shlex.quote(ck))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%d * * * * flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, shlex.quote(os.path.join(a.state_dir, "release-exec.cron.lock")), cmd, shlex.quote(os.path.join(logs, "release-exec.out")))]


def main(argv=None, reader=None, assets=None, out=print, now=None):
    raw_out = out

    def out(line):      # a lone surrogate prints as \\udXXX, never raises
        raw_out(line.encode("utf-8", "backslashreplace").decode("utf-8"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--repo-dir", default=os.path.dirname(HERE))
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    try:
        lk = lock(sd)
    except OSError as e:
        out("NOT CHECKED: %s (nothing done)" % (e if isinstance(e, NotADirectoryError) else "cannot take the lock in %s: %s" % (sd, type(e).__name__)))
        return 2
    if lk is None:
        out("release-exec busy: another run holds the lock, nothing done")
        return 0
    try:
        return _run(a, reader, assets, out, int(time.time()) if now is None else now)
    finally:
        lk.close()


def _run(a, reader, assets, out, ts):
    sd = a.state_dir
    text, why = read_text(os.path.join(sd, "release-send.jsonl"), MAX_SEND_BYTES)
    if why == "missing":
        out("release-exec: no send file, nothing to do")
        return 0
    if why:
        out("NOT CHECKED: release-send.jsonl %s" % why)
        return 2
    try:
        parsed = rx.parse_send(text)
    except rx.Unreadable as e:
        out("NOT CHECKED: release-send.jsonl %s" % e)
        return 2
    items = parsed["items"]
    tags = {i["tag"] for i in items if i["kind"] == "publish"}
    cut = None
    if tags:
        ctext, why = read_text(os.path.join(sd, "cut.json"), MAX_CUT_BYTES)
        if why:
            out("NOT CHECKED: cut.json %s" % why)
            return 2
        try:
            cut = rx.load_json(ctext)
        except rx.Unreadable as e:
            out("NOT CHECKED: cut.json %s" % e)
            return 2
        except ValueError:
            out("NOT CHECKED: cut.json is not json")
            return 2
        if not isinstance(cut, dict):
            out("NOT CHECKED: cut.json is not a json object")
            return 2
    for n, w in parsed["bad"]:
        out("NOT CHECKED: release-send.jsonl line %d is %s" % (n, w))
    for it in items:
        if it["kind"] == "alert":
            out(rx.alert_line(it))
    log = os.path.join(sd, "release-exec-log.jsonl")
    counts = {"ok": 0, "fail": 0, "not checked": 0, "held": 0}
    steps = [0]
    rdr = reader

    def release(tag):
        nonlocal rdr
        if rdr is None:
            rdr = real_reader()
        return rx.step_release(rdr, tag)
    ast = assets or real_assets(a.repo_dir)

    def on_step(rec):
        if rec["result"] != "skipped":
            try:
                append_log(log, {"ts": ts, "tag": rec["tag"], "step": rec["step"], "name": rec["name"], "result": rec["result"], "detail": rx.clean(rec["detail"])})
            except OSError as e:
                raise LogFailed(e.strerror or (e.args[0] if e.args and isinstance(e.args[0], str) else type(e).__name__))
        steps[0] += 1
        if rec["result"] in counts:
            counts[rec["result"]] += 1
        out(rx.step_line(rec))
    try:
        rx.plan(items, cut, release=release, assets=lambda t: rx.step_assets(ast, t), on_step=on_step)
    except LogFailed as e:
        out("NOT CHECKED: the step log cannot be written (%s)" % rx.clean(e, 120))
        return 2
    out("release-exec run requests=%d steps=%d ok=%d fail=%d not_checked=%d held=%d bad=%d mode=dry" % (
        len(tags), steps[0], counts["ok"], counts["fail"], counts["not checked"], counts["held"], len(parsed["bad"])))
    return 2 if counts["fail"] or counts["not checked"] or parsed["bad"] else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("release_exec", main, os.environ.get("BIFROST_HEARTBEATS")))
