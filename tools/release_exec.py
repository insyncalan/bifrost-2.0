#!/usr/bin/env python3
"""release_exec: the dry consumer of STATE/release-send.jsonl (G11, row NEW-N10a); plans the release steps of each publish request, READ steps only.
Usage, files, exit codes and what is NOT CHECKED: docs/release-exec-install.md. Row NEW-N10b: `--apply --requester ID` and `--delete-draft TAG` write only when DIR/release-exec.apply exists and no kill switch is set (DIR/release-exec.off or BIFROST_RELEASE_EXEC_OFF=1); each write needs DIR/release-exec.<tag>.go; the publish step is always REFUSED."""
import argparse
import fcntl
import json
import os
import shlex
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import live_gate, release_exec as rx  # noqa: E402

CRON_MINUTE = 25      # after the release tick at minute 20
MAX_SEND_BYTES = 64 * 1024 * 1024
MAX_CUT_BYTES = 1024 * 1024
ASSETS_TIMEOUT = 300
MAX_TAGS = 10         # row 2185: the newest publish tags of the append-only send file planned per run; older ones are left out and said so (NOT CHECKED)
OVERALL_S = 900       # row 2185: one run's wall-clock budget for the reads and the assets check; after it every step still to run is NOT CHECKED
DRY_DIR = "release-exec-dry"      # <STATE>/release-exec-dry/<ts>.json: one record per clean-ending dry run; the apply file goes live only with 3 clean ones (engine/bifrost/live_gate.py)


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


def real_writer(requester):
    """-> writer(op, payload, key): ONE Dum-E write as the person-given requester; the reply dict. Dum-E's own switch decides if it is on."""
    def writer(op, payload, key):
        sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
        import dume_client
        return dume_client.send(op, "code", "", payload, requester, key, reason="release_exec", wait=90)
    return writer


def load_state(path):
    """-> (dict, None); a missing file is {}. (None, why) for a file that is not a small json object file."""
    text, why = read_text(path, rx.MAX_REC_BYTES)
    if why == "missing":
        return {}, None
    if why:
        return None, why
    try:
        v = rx.load_json(text)
    except (rx.Unreadable, ValueError):
        return None, "is not json"
    return (v, None) if isinstance(v, dict) else (None, "is not a json object")


def save_state(path, st):
    """Temp file, fsync, os.replace. -> True when saved."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "w") as f:
            json.dump(st, f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


class LogUnread(Exception):
    """the step log is there but cannot be read as lines of json"""


def log_events(path):
    """The write events (intent, result) of the log, in order; no log gives []; an unreadable one raises LogUnread (no write may run on a guess)."""
    text, why = read_text(path, MAX_SEND_BYTES)
    if why and why != "missing":
        raise LogUnread("release-exec-log.jsonl %s" % why)
    out = []
    for ln in (text or "").split("\n"):
        try:
            v = rx.load_json(ln)
        except (rx.Unreadable, RecursionError):
            raise LogUnread("release-exec-log.jsonl has a line that is too deeply nested")
        except ValueError:
            continue
        if isinstance(v, dict) and v.get("result") in ("intent", "result"):
            out.append(v)
    return out


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    ck = a.repo_dir
    cmd = "%s %s --state-dir %s --repo-dir %s" % (shlex.quote(a.python), shlex.quote(os.path.join(ck, "tools", "release_exec.py")), shlex.quote(a.state_dir), shlex.quote(ck))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%d * * * * flock -n %s timeout -k 10 900 %s >> %s 2>&1 || echo \"NOT CHECKED: release-exec did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTE, shlex.quote(os.path.join(a.state_dir, "release-exec.cron.lock")), cmd, shlex.quote(os.path.join(logs, "release-exec.out")), shlex.quote(os.path.join(logs, "release-exec.out")))]


def main(argv=None, reader=None, assets=None, out=print, now=None, writer=None):
    raw_out = out

    def out(line):      # a lone surrogate prints as \\udXXX, never raises
        raw_out(line.encode("utf-8", "backslashreplace").decode("utf-8"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--repo-dir", default=os.path.dirname(HERE))
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--requester")
    ap.add_argument("--delete-draft", dest="delete_draft")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    want = a.apply or a.delete_draft is not None
    if want and not a.requester:
        out("NOT CHECKED: --apply needs --requester")
        return 2
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    live = False
    if want:      # the kill switch is read first; every switch ships off
        if os.path.lexists(os.path.join(sd, "release-exec.off")) or os.environ.get("BIFROST_RELEASE_EXEC_OFF") == "1":
            out("release-exec: kill switch set, dry")
        elif not os.path.isfile(os.path.join(sd, "release-exec.apply")):
            out("release-exec: apply file absent, dry")
        else:
            kept = live_gate.NEED if a.delete_draft is not None else live_gate.count_clean_files(os.path.join(sd, DRY_DIR), int(time.time()) if now is None else now)      # the rollback is not behind the dry-run gate
            if kept < live_gate.NEED:
                out("NOT CHECKED: release-exec live refused, %d of 3 clean dry runs kept" % kept)
                return 2
            live = True
    try:
        lk = lock(sd)
    except OSError as e:
        out("NOT CHECKED: %s (nothing done)" % (e if isinstance(e, NotADirectoryError) else "cannot take the lock in %s: %s" % (sd, type(e).__name__)))
        return 2
    if lk is None:
        out("release-exec busy: another run holds the lock, nothing done")
        return 0
    try:
        return _run(a, reader, assets, out, int(time.time()) if now is None else now, writer, live)
    finally:
        lk.close()


def write_dry_record(sd, ts):
    """ONE record per dry run that reached its end clean (exit 0, fail=0 not_checked=0 bad=0), atomic (temp file, then rename); a failed write leaves no record, so the gate stays closed"""
    d = os.path.join(sd, DRY_DIR)
    path = os.path.join(d, "%010d.json" % ts)
    try:
        os.makedirs(d, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump({"when": ts, "exit": 0, "clean": True}, f, sort_keys=True)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _run(a, reader, assets, out, ts, writer=None, live=False):
    sd = a.state_dir
    if live and a.delete_draft is not None:
        return _delete(a, reader, assets, out, ts, writer)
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
    ordered = list(dict.fromkeys(i["tag"] for i in items if i["kind"] == "publish"))
    capped = ordered[:-MAX_TAGS] if len(ordered) > MAX_TAGS else []
    if capped:
        out("NOT CHECKED: %d older tags not planned (the cap is %d tags per run, the newest are planned)" % (len(capped), MAX_TAGS))
        items = [i for i in items if i["kind"] == "alert" or i["tag"] not in capped]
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
    spath = os.path.join(sd, "release-exec.json")
    st = None
    if live and tags:
        st, why = load_state(spath)
        if why:
            out("REFUSED: --state %s is not a json object file" % spath)
            return 1
    counts = {"ok": 0, "fail": 0, "not checked": 1 if capped else 0, "held": 0}
    t_end = time.monotonic() + OVERALL_S

    def in_budget():
        return time.monotonic() <= t_end
    steps = [0]
    rdr = reader

    def release(tag):
        nonlocal rdr
        if not in_budget():
            return "not checked", "overall time limit of %d s reached" % OVERALL_S, None
        if rdr is None:
            rdr = real_reader()
        return rx.step_release(rdr, tag)
    ast = assets or real_assets(a.repo_dir)

    def log_line(rec):
        try:
            append_log(log, dict(rec, ts=ts))
        except OSError as e:
            raise LogFailed(e.strerror or (e.args[0] if e.args and isinstance(e.args[0], str) else type(e).__name__))
    seen = {}

    def on_step(rec):
        if rec["result"] != "skipped" and rec["result"] != "info":
            log_line({"tag": rec["tag"], "step": rec["step"], "name": rec["name"], "result": rec["result"], "detail": rx.clean(rec["detail"])})
        if rec["result"] != "info":
            steps[0] += 1
        if rec["result"] in counts:
            counts[rec["result"]] += 1
        seen.setdefault(rec["tag"], {})[rec["step"]] = rec
        out(rx.step_line(rec))
    try:
        rx.plan(items, cut, release=release, assets=lambda t: rx.step_assets(ast, t) if in_budget() else ("not checked", "overall time limit of %d s reached" % OVERALL_S), on_step=on_step)
        if live:
            io = SimpleNamespace(writer=writer or real_writer(a.requester), assets=ast, log=log_line, now=ts, events=log_events(log),
                                 save=lambda s: save_state(spath, s))
            for tag in sorted(tags, key=[i["tag"] for i in items if i["kind"] == "publish"].index):
                got = seen.get(tag, {})
                if not all(got.get(n, {}).get("result") == "ok" for n in (1, 2, 3)):
                    continue
                sha = rx.cut_record(os.path.join(sd, "last_cut.json"), tag)
                go = rx.go_ok(os.path.join(sd, "release-exec.%s.go" % tag), tag, sha)
                a4 = got.get(4)
                prior = {"state": "draft" if got[3]["detail"] == "draft found" else "absent", "assets": a4 if a4 and a4["result"] != "skipped" else None}
                rx.write_steps(tag, prior, sha, go, st, io, on_step)
    except LogFailed as e:
        out("NOT CHECKED: the step log cannot be written (%s)" % rx.clean(e, 120))
        return 2
    except LogUnread as e:
        out("NOT CHECKED: %s, no write was sent" % e)
        return 2
    out("release-exec run requests=%d steps=%d ok=%d fail=%d not_checked=%d held=%d bad=%d mode=%s" % (
        len(tags), steps[0], counts["ok"], counts["fail"], counts["not checked"], counts["held"], len(parsed["bad"]), "apply" if live else "dry"))
    code = 2 if counts["fail"] or counts["not checked"] or parsed["bad"] else 0
    if not live and not (a.apply or a.delete_draft is not None) and code == 0 and steps[0] > 0:      # a send file that planned no step checked nothing: no record; a run asked to apply that stayed dry (kill switch, no apply file) writes none
        write_dry_record(sd, ts)
    return code


def _delete(a, reader, assets, out, ts, writer):
    """--delete-draft TAG (live only): one delete_draft of this tool's own draft, behind the go file."""
    sd, tag = a.state_dir, a.delete_draft
    if not rx.valid_tag(tag):
        out("NOT CHECKED: --delete-draft needs a tag like v1.2.3")
        return 2
    log = os.path.join(sd, "release-exec-log.jsonl")
    spath = os.path.join(sd, "release-exec.json")
    st, why = load_state(spath)
    if why:
        out("REFUSED: --state %s is not a json object file" % spath)
        return 1
    rdr = reader or real_reader()

    def log_line(rec):
        try:
            append_log(log, dict(rec, ts=ts))
        except OSError as e:
            raise LogFailed(e.strerror or type(e).__name__)
    got = []
    sha = rx.cut_record(os.path.join(sd, "last_cut.json"), tag)
    try:
        io = SimpleNamespace(writer=writer or real_writer(a.requester), log=log_line, now=ts, events=log_events(log), save=lambda s: save_state(spath, s),
                             release_state=lambda t: rx.step_release(rdr, t)[2])
        rx.delete_draft(tag, sha, rx.go_ok(os.path.join(sd, "release-exec.%s.go" % tag), tag, sha), st, io, got.append)
    except LogFailed as e:
        out("NOT CHECKED: the step log cannot be written (%s)" % rx.clean(e, 120))
        return 2
    except LogUnread as e:
        out("NOT CHECKED: %s, no write was sent" % e)
        return 2
    for rec in got:
        out(rx.step_line(rec))
    return 2 if any(r["result"] in ("fail", "not checked") for r in got) else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("release_exec", main, os.environ.get("BIFROST_HEARTBEATS")))
