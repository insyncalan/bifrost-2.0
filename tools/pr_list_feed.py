#!/usr/bin/env python3
"""pr_list_feed (row 2199): writes the open PR list that tools/pr_link.py reads (--prs FILE), atomically, from ONE Dum-E pr.list read.

    python3 tools/pr_list_feed.py --out FILE [--repo insyncalan/bifrost-2.0]      write the list
    python3 tools/pr_list_feed.py --out FILE --check-fresh [--max-age 7200] [--emit-array ARR]   exit 0 only when the written_at INSIDE FILE is at most --max-age seconds old; --emit-array also writes the bare list of PRs (what pr_link reads) to ARR
    python3 tools/pr_list_feed.py --print-cron --state-dir DIR [--checkout DIR]   print the cron line, install nothing

Read: only Dum-E pr.list {"state": "open", "max_pages": 10} (the path tools/pickup_inputs.py uses); no gh call, no token. The reply counts only when BOTH keys are present and say complete True and result_rows_cut False (a missing key is not complete), `count` is a whole number equal to the entries read, and every entry is a PR with a whole number 1..99999999 (no repeats; 0, True, 7.0, '7', nan, 10**30 are refused and named) and a text head.ref. A reader that raises is NOT CHECKED too. Anything else is `NOT CHECKED: ...` on stderr, exit 2, and NOTHING is written: the old list stays.
The file is one object {"written_at": <integer epoch seconds>, "prs": [...]}; each entry of prs is {"number", "title", "head": {"ref"}} (what pr_link reads), sorted by number. pr_link itself reads a bare list, so --emit-array hands it the prs list.
Write: a unique temp file in the target's folder (opened O_CREAT|O_EXCL|O_NOFOLLOW, mode 0600), fsync, os.replace onto FILE. A symlink, a folder or any non-regular file at FILE, or a temp that cannot be created exclusively, is NOT CHECKED exit 2 (nothing is followed). A temp left by a killed run has another name and never blocks the next run.
--check-fresh reads the age from the top-level written_at in FILE only; the file mtime is never read. Older than --max-age (default 7200 s = 2 hours), in the future, missing, not a regular file, not an object, or a written_at that is missing, empty, None, a bool, not a whole number or in the future = NOT CHECKED exit 2.
Exit 0 = done, 2 = NOT CHECKED. Merged PRs are NOT in the list (see the PR body: pr_link links every entry it is given, so a merged PR in this file would be linked).
pr.list is in Dum-E's OPEN_READS (~/wo/dume_queue.py), so the requester pr_list_feed needs no allow key.
LIMIT: the live Dum-E read (not run) and the crontab are NOT CHECKED here; this tool never edits the crontab."""
import argparse
import json
import os
import re
import shlex
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import gh_facts  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
REQUESTER = "pr_list_feed"
MAX_AGE = 7200
NC = "NOT CHECKED: "
MAX_BYTES = 8 * 1024 * 1024
MAX_NUMBER = 99999999


class NotChecked(Exception):
    pass


def live_reader(wo=None):
    """-> reader(repo) -> the pr.list detail dict, or None (not read). Dum-E only, a fresh key per call."""
    wo = wo or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")

    def read(repo):
        if not os.path.isfile(os.path.join(wo, "dume_cli.py")):
            return None
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        try:
            import dume_client
            res = dume_client.send("pr.list", repo, "", {"state": "open", "max_pages": 10}, REQUESTER, "%s:rd:pr.list:%d" % (REQUESTER, time.time_ns() // 1000), wait=90)
        except Exception:
            return None
        d = (res or {}).get("detail")
        return d if dume_client.ok(res) and isinstance(d, dict) else None
    return read


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def _pr_number(n):
    return _whole(n) and n <= MAX_NUMBER


def entries_of(d):
    """-> the list to write; raises NotChecked when the read is not whole."""
    why = gh_facts.pr_list_why(d, d) if isinstance(d, dict) else "the open PR list was not read"
    if why:
        raise NotChecked(why)
    if d.get("complete") is not True:               # own strict check: a missing key is not complete (same rule as pr_merged_feed, row 2210)
        raise NotChecked("the open PR list does not say complete true (complete=%r)" % (d.get("complete"),))
    if d.get("result_rows_cut") is not False:
        raise NotChecked("the open PR list does not say result_rows_cut false (result_rows_cut=%r)" % (d.get("result_rows_cut"),))
    prs, cnt = d["prs"], d.get("count")
    if not (isinstance(cnt, int) and not isinstance(cnt, bool)) or cnt != len(prs):
        raise NotChecked("the open PR list was not read in full (count %s, entries %d)" % (cnt, len(prs)))
    out, seen = [], set()
    for i, p in enumerate(prs):
        hd = p.get("head") if isinstance(p, dict) else None
        ref = hd.get("ref") if isinstance(hd, dict) else (p.get("head_ref") if isinstance(p, dict) else None)      # row 2297: Dum-E's pr.list state form is flat (head_ref), the webhook form is head.ref; both are read
        if not (isinstance(p, dict) and _pr_number(p.get("number")) and isinstance(ref, str) and isinstance(p.get("title", ""), str)):
            raise NotChecked("entry %d of the open PR list is not a PR with a whole number 1..%d (number %s), a title and a head branch" % (i, MAX_NUMBER, repr(p.get("number") if isinstance(p, dict) else None)[:40]))
        if p["number"] in seen or p.get("state", "open") != "open":
            raise NotChecked("entry %d of the open PR list repeats a number or is not open" % i)
        seen.add(p["number"])
        sha = (hd.get("sha") if isinstance(hd, dict) else None) or p.get("head_sha")      # the head sha, kept when it is 40 lowercase hex (pr_link records it as gh_state.head_sha); absent or odd = not kept, never guessed
        head = {"ref": ref, "sha": sha} if isinstance(sha, str) and re.match(r"\A[0-9a-f]{40}\Z", sha) else {"ref": ref}
        item = {"number": p["number"], "title": p.get("title", "")[:300], "head": head}
        if isinstance(p.get("updated_at"), str) and re.match(r"\A\d{4}-\d\d-\d\dT[\d:]+Z\Z", p["updated_at"]):
            item["updated_at"] = p["updated_at"]      # PR 1397: carried so pr_link can tell a newer head from a stale list
        out.append(item)
    if not out:
        raise NotChecked("the open PR list read is empty: an empty window never replaces a list")
    return sorted(out, key=lambda x: x["number"])


def _tmp_name(target):
    return os.path.join(os.path.dirname(target) or ".", ".%s.%d.%s.tmp" % (os.path.basename(target), os.getpid(), os.urandom(6).hex()))


def write_whole(target, text, tmp_name=_tmp_name):
    """temp file (O_EXCL, O_NOFOLLOW), fsync, rename. Raises NotChecked on a symlink, folder or other non-regular target or temp."""
    try:
        st = os.lstat(target)
        if not stat.S_ISREG(st.st_mode):
            raise NotChecked("%s is a symlink, a folder or not a regular file: nothing written" % target)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise NotChecked("%s cannot be checked (%s): nothing written" % (target, type(e).__name__))
    tmp = tmp_name(target)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise NotChecked("the temp file %s cannot be created exclusively (%s): nothing written" % (tmp, type(e).__name__))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise NotChecked("the list cannot be written (%s): the old list is kept" % type(e).__name__)


def read_list(path):
    """-> (written_at, prs) from the list file, or raises NotChecked. The file is opened without following a symlink; nothing about the file's own time is read."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise NotChecked("the PR list %s is not a regular file" % path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise NotChecked("the PR list %s cannot be read" % path)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotChecked("the PR list %s is not a regular file" % path)
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        raise NotChecked("the PR list %s cannot be read" % path)
    finally:
        if fd is not None:
            os.close(fd)
    if len(raw) > MAX_BYTES:
        raise NotChecked("the PR list %s is over %d bytes" % (path, MAX_BYTES))
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, RecursionError):
        raise NotChecked("the PR list %s is not valid JSON" % path)
    if not isinstance(d, dict):
        raise NotChecked("the PR list %s has no written_at (not an object)" % path)
    w = d.get("written_at")
    if not _whole(w):
        raise NotChecked("the PR list %s has a missing or unusable written_at" % path)
    if not isinstance(d.get("prs"), list):
        raise NotChecked("the PR list %s has no prs list" % path)
    return w, d["prs"]


def fresh_why(path, max_age=MAX_AGE, now=None, arr_out=None):
    """-> (True, age seconds) or (False, reason). The age is the written_at inside the list; the file mtime is never used. With arr_out the bare prs list is written there."""
    try:
        w, prs = read_list(path)
        age = (time.time() if now is None else now) - w
        if age < 0:
            return False, "the PR list %s was written in the future" % path
        if age > max_age:
            return False, "the PR list %s is %d s old (over %d s)" % (path, age, max_age)
        if arr_out:
            write_whole(arr_out, json.dumps(prs, indent=1, sort_keys=True) + "\n")
    except NotChecked as e:
        return False, str(e)
    return True, int(age)


def cron_lines(a):
    ck = a.checkout or os.path.join(HERE, "..")
    ck = os.path.abspath(ck)
    sd = os.path.abspath(a.state_dir)
    return ["# run once: mkdir -p %s" % shlex.quote(sd),
            "*/10 * * * * flock -n %s timeout -k 10 300 bash %s >> %s 2>&1" % (shlex.quote(sd + "/cron.lock"), shlex.quote(ck + "/tools/pr_link_cron.sh"), shlex.quote(sd + "/cron.out"))]


def main(argv=None, reader=None, tmp_name=_tmp_name):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--check-fresh", action="store_true")
    ap.add_argument("--max-age", type=int, default=MAX_AGE)
    ap.add_argument("--emit-array")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--state-dir")
    ap.add_argument("--checkout")
    a = ap.parse_args(argv)
    if a.print_cron:
        if not a.state_dir:
            print(NC + "--print-cron needs --state-dir", file=sys.stderr)
            return 2
        for ln in cron_lines(a):
            print(ln)
        return 0
    if not a.out:
        print(NC + "--out is needed", file=sys.stderr)
        return 2
    if a.check_fresh:
        ok, v = fresh_why(a.out, a.max_age, arr_out=a.emit_array)
        print(("fresh: written %d s ago" % v) if ok else NC + v, file=None if ok else sys.stderr)
        return 0 if ok else 2
    try:
        try:
            d = (reader or live_reader())(a.repo)
        except Exception as e:                      # a TimeoutError or any other raise is NOT CHECKED, never a traceback
            raise NotChecked("the open PR list read failed (%s)" % type(e).__name__)
        prs = entries_of(d)
        text = json.dumps({"written_at": int(time.time()), "prs": prs}, indent=1, sort_keys=True) + "\n"
        write_whole(a.out, text, tmp_name)
    except NotChecked as e:
        print(NC + str(e) + "; the old list is kept", file=sys.stderr)
        return 2
    print("wrote %d open PRs to %s" % (len(prs), a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
