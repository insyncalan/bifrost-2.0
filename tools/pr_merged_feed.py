#!/usr/bin/env python3
"""pr_merged_feed (row 2210): writes the MERGED PR list of the last 7 days for the merged-PR linker (row 2196), atomically, from ONE Dum-E pr.list read.

    python3 tools/pr_merged_feed.py --out FILE [--repo insyncalan/bifrost-2.0]     write the list
    python3 tools/pr_merged_feed.py --out FILE --check-fresh [--max-age 7200]      exit 0 only when written_at INSIDE FILE is at most --max-age seconds old
    python3 tools/pr_merged_feed.py --print-cron --state-dir DIR [--checkout DIR]  print the cron line, install nothing

Read: only Dum-E pr.list {"state": "closed", "since": window start, "max_pages": 10} (the path tools/daily_cut.py uses); no gh call, no token. The reply counts only when result_rows_cut is exactly False, complete is exactly True, `count` is a whole number equal to the entries read (a reply without them is NOT CHECKED), no more-pages marker is set, `pages` (when present) is exactly 1 and `rows_shown` (when present) equals the entries read. complete False (the REAL closed reply says complete false) is NOT CHECKED "the closed PR list is not complete (complete False)": there is no other route, so the real closed reply writes nothing until Dum-E returns complete true. An entry whose `state` (when present) is not exactly closed is dropped and named. fields_trimmed / truncated_bodies true is not refused (required keys are checked per entry, body is not written). A refusal says "closed PR list" in its own words (the shared open-list wording is not used). Anything else is `NOT CHECKED: ...` on stderr, exit 2, and NOTHING is written: the old file stays.
Shape (ruling WO-M51602): the Dum-E STATE form of pr.list (closed). Each entry holds number, title, merged_at, merge_commit_sha, head_sha, base_ref (must be main, else the entry is dropped and named) and, if present, body (text) and head_ref (display only, text). The webhook shape (head.ref, head.sha, merge_commit) is removed from the reader and the writer. This file never parses a row number and never reads anything from the branch name: the shared loader owns that.
File: one JSON object {"written_at": int seconds, "window_from": int seconds, "prs": [{"number", "title", "merged_at", "merge_commit_sha", "head_sha", "base_ref", ["body"], ["head_ref"]}]} sorted by number. written_at is the time of the write, inside the file; file mtime is never read.
Window: --window-days N (ticket 2303, 1 to 30) sets the window of one run; the default is WINDOW_DAYS = 7 since ticket 2297 (3 since ticket 2248: the closed list of 14 days held 1042 PRs, over the 1000-row cut of max_pages 10 x 100, so the read was cut every run and nothing was written; result_rows_cut must still be exactly False, a cut read is never accepted). A PR merged before window_from is not in the list: merged_to_5 and pr_link_merged say NOT CHECKED for it. A closed PR with no merged_at (closed, not merged: never an error), or merged before window_from, is not in the window. Every other entry of the reply counts in the window count (the source count); an entry that is not a whole PR (number a whole number from 1 to PR_MAX 99999999, the merged_to_5 limit, title text, head_sha 40 lowercase hex, merge_commit_sha 40 lowercase hex, base_ref main, body and head_ref text when present, merged_at an ISO time not in the future, number not repeated) is DROPPED and named in the run line with the dropped count, never guessed. A repeated number is dropped for every copy. written + dropped must equal the window count.
Write: a unique temp file in the target's folder (O_CREAT|O_EXCL|O_NOFOLLOW|O_NONBLOCK, mode 0600), fsync, os.replace onto FILE. A symlink, folder, FIFO or any non-regular file at FILE or at the temp path is NOT CHECKED exit 2 without being opened. A regular temp file older than 10 minutes (a killed run) never blocks: it is removed; a younger one at the temp path is NOT CHECKED. Stale temps of this target in the folder are swept before the write.
Shape note: this file is {written_at, window_from, prs:[...]}; tools/merged_to_5.py (row 2198) reads {"<pr number>": {state, head_sha, merged_at, merge_sha, repo, checks}}. Nothing here converts one to the other (open question, see the PR body).
Exit 0 = done, 2 = NOT CHECKED.
An all-dropped window (entries of the window existed but every one was dropped) is NOT CHECKED exit 2, the old file is kept; an empty file is written only when the source itself had no PR in the window.
LIMIT: the live Dum-E read (not run here) and the crontab are NOT CHECKED. No Dum-E allow rule is needed: pr.list is in OPEN_READS (~/wo/dume_queue.py:61), open to any requester, and a pr.list key in the allow file would refuse every other requester; this tool never edits the crontab."""
import argparse
import datetime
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
REQUESTER = "pr_merged_feed"
WINDOW_DAYS = 7                                          # ticket 2297: 7 days (2248 had 3: 14 days held 1042 closed PRs, over the cut); a live 7 day read on the tower was 1075 rows, 11 pages, complete
MAX_PAGES = 24                                           # 2258: the pages value of a complete read is a whole number from 1 to this (the read asks max_pages MAX_PAGES; 24 since 2297: about 2100 clark rows share one updated minute, 21 pages)
MAX_WINDOW_DAYS = 30                                     # ticket 2303: the largest --window-days; the page cap MAX_PAGES is NOT raised
MAX_AGE = 7200
PR_MAX = 99999999                                        # the same limit as engine/bifrost/merge_event.py PR_MAX (merged_to_5)
BASE_REF = "main"
OPTIONAL = ("body", "head_ref")                          # present only when the source had them, text
STALE_TMP = 600
NC = "NOT CHECKED: "
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")


class NotChecked(Exception):
    pass


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool) and 0 < n <= PR_MAX


def _secs(s):
    """ISO time text -> integer seconds, or None"""
    if not isinstance(s, str) or not ISO.match(s):
        return None
    try:
        return int(datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        return None


def live_reader(wo=None, dume=None, window_days=WINDOW_DAYS):
    """-> reader(repo) -> the pr.list detail dict, or None (not read). Dum-E only, a fresh key per call. A Dum-E answer that is not done raises NotChecked with its text."""
    wo = wo or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")

    def read(repo):
        mod = dume
        if mod is None:
            if not os.path.isfile(os.path.join(wo, "dume_cli.py")):
                return None
            sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
            try:
                import dume_client as mod
            except Exception:
                return None
        since = datetime.datetime.fromtimestamp(time.time() - window_days * 86400 - 3600, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # an hour of margin: since filters on updated_at, merged_at is checked here
        payload = {"state": "closed", "since": since, "max_pages": MAX_PAGES}
        if repo != REPO:      # ticket 2305: the clark read also asks for the merge-date lower bound (Dum-E keeps rows merged_at >= merged_since before its cut); the bifrost read is unchanged
            payload["merged_since"] = datetime.datetime.fromtimestamp(time.time() - window_days * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            res = mod.send("pr.list", repo, "", payload, REQUESTER, "%s:rd:pr.list:%d" % (REQUESTER, time.time_ns() // 1000), wait=90)
        except Exception:
            return None
        d = (res or {}).get("detail")
        if mod.ok(res) and isinstance(d, dict):
            return d
        if isinstance(res, dict) and res.get("status") not in (None, "done"):
            raise NotChecked("Dum-E refused or failed pr.list (%s): %s" % (res.get("status"), str(d if d is not None else res.get("error", ""))[:300]))
        return None
    return read


def entries_of(d, now, repo=None, window_days=WINDOW_DAYS):
    """-> (entries sorted by number, window_from, dropped [(name, reason)], window count); raises NotChecked when the read is not whole."""
    if not isinstance(d, dict):
        raise NotChecked("the closed PR list was not read")
    wf = int(now) - window_days * 86400
    prs, cnt, comp = d.get("prs"), d.get("count"), d.get("complete")
    if not isinstance(prs, list):
        raise NotChecked("the closed PR list is not a list")
    if "count" not in d:
        raise NotChecked("the closed PR list has no count key")
    if d.get("result_rows_cut") is not False:
        raise NotChecked("the closed PR list does not say result_rows_cut false (result_rows_cut=%r)" % (d.get("result_rows_cut"),))
    if comp is False:
        raise NotChecked("the closed PR list is not complete (complete False)")
    if comp is not True:
        raise NotChecked("the closed PR list has an unusable complete value (complete=%r)" % (comp,))
    if not isinstance(cnt, int) or isinstance(cnt, bool) or cnt != len(prs):
        raise NotChecked("the closed PR list was not read in full (count %s, entries %d)" % (cnt, len(prs)))
    if gh_facts.more_marker(d, d):
        raise NotChecked("the closed PR list shows more pages")
    if "pages" in d and (not isinstance(d["pages"], int) or isinstance(d["pages"], bool) or not 1 <= d["pages"] <= MAX_PAGES):      # 2258: Dum-E pages itself, pages=2 is a complete read; the checks above decide completeness
        raise NotChecked("the closed PR list pages is not a whole number from 1 to %d (pages=%r)" % (MAX_PAGES, d["pages"]))
    if "rows_shown" in d and (not isinstance(d["rows_shown"], int) or isinstance(d["rows_shown"], bool) or d["rows_shown"] != len(prs)):
        raise NotChecked("the closed PR list rows_shown is not the number of entries (rows_shown=%r, entries %d)" % (d["rows_shown"], len(prs)))
    cand, dropped, counted = [], [], 0
    for i, p in enumerate(prs):
        if not isinstance(p, dict):
            counted += 1
            dropped.append(("entry %d" % i, "not an object"))
            continue
        name = "#%s" % p["number"] if _whole(p.get("number")) else "entry %d (number %r)" % (i, p.get("number"))
        if "state" in p and p["state"] != "closed":
            counted += 1
            dropped.append((name, "state is %r, not closed" % (str(p["state"])[:40],)))
            continue
        ma = p.get("merged_at")
        if ma is None:
            continue                                            # closed, not merged
        secs = _secs(ma)
        if secs is not None and secs < wf:
            continue                                            # merged before the window
        counted += 1
        hs, mc, title, base = p.get("head_sha"), p.get("merge_commit_sha"), p.get("title"), p.get("base_ref")
        bad = None
        if not _whole(p.get("number")):
            bad = "number is not a whole number"
        elif secs is None:
            bad = "merged_at is not an ISO time"
        elif secs > now + 300:
            bad = "merged_at is in the future"
        elif not isinstance(title, str):
            bad = "title is missing"
        elif not isinstance(base, str):
            bad = "base_ref is missing or not text"
        elif base != BASE_REF:
            bad = "base_ref is %r, not %s" % (base[:40], BASE_REF)
        elif not isinstance(hs, str) or not HEX40.match(hs):
            bad = "head_sha is missing or not 40 lowercase hex"
        elif not isinstance(mc, str) or not HEX40.match(mc):
            bad = "merge_commit_sha is missing or not 40 lowercase hex"
        elif any(k in p and not isinstance(p[k], str) for k in OPTIONAL):
            bad = "body or head_ref is not text"
        if bad:
            dropped.append((name, bad))
        else:
            e = {"number": p["number"], "title": title[:300], "merged_at": ma, "merge_commit_sha": mc, "head_sha": hs, "base_ref": base}
            if repo:
                e["repo"] = repo      # ticket 2297: the repo this list was read from; the mover and the gh_state step read it (no repo = bifrost, as before)
            for k in OPTIONAL:
                if k in p:
                    e[k] = p[k]
            cand.append(e)
    seen = {}
    for e in cand:
        seen[e["number"]] = seen.get(e["number"], 0) + 1
    out = []
    for e in cand:
        if seen[e["number"]] > 1:
            dropped.append(("#%d" % e["number"], "number repeated"))
        else:
            out.append(e)
    if len(out) + len(dropped) != counted:
        raise NotChecked("window count mismatch (source %d, written %d, dropped %d)" % (counted, len(out), len(dropped)))
    if counted > 0 and not out:                                 # entries existed in the window but every one was dropped: not "no merged PRs"
        raise NotChecked("all %d entries of the window were dropped (%s)" % (counted, "; ".join("%s %s" % x for x in dropped)[:300]))
    return sorted(out, key=lambda x: x["number"]), wf, dropped, counted


def _dup_free(pairs):
    """object_pairs_hook: a repeated key at any depth is NOT CHECKED, never last-one-wins."""
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise NotChecked("the PR list repeats the key %r" % (k,))
        seen.add(k)
    return dict(pairs)


def read_list(path, now=None, max_age=MAX_AGE):
    """the reader: -> the file's object, or NotChecked. The age is written_at INSIDE the file (mtime is never used)."""
    now = time.time() if now is None else now
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            raise NotChecked("the PR list %s is not a regular file" % path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            doc = json.loads(fh.read(), object_pairs_hook=_dup_free)
    except NotChecked:
        raise
    except (OSError, ValueError, UnicodeError):
        raise NotChecked("the PR list %s cannot be read" % path)
    except RecursionError:
        raise NotChecked("the PR list %s is nested too deeply to read" % path)
    if not isinstance(doc, dict) or not isinstance(doc.get("prs"), list):
        raise NotChecked("the PR list %s is not an object with prs" % path)
    w, wf = doc.get("written_at"), doc.get("window_from")
    if not isinstance(w, int) or isinstance(w, bool):
        raise NotChecked("written_at is missing or not an integer")
    if not isinstance(wf, int) or isinstance(wf, bool):
        raise NotChecked("window_from is missing or not an integer")
    if w > now:
        raise NotChecked("written_at is in the future")
    if now - w > max_age:
        raise NotChecked("the PR list is %d s old (over %d s)" % (now - w, max_age))
    return doc


def _tmp_name(target):
    return os.path.join(os.path.dirname(target) or ".", ".%s.%d.%s.tmp" % (os.path.basename(target), os.getpid(), os.urandom(6).hex()))


def _stale_regular(path, now):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and now - st.st_mtime > STALE_TMP


def sweep(target, now=None):
    now = time.time() if now is None else now
    folder, base = os.path.dirname(target) or ".", os.path.basename(target)
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for n in names:
        if n.startswith("." + base + ".") and n.endswith(".tmp") and _stale_regular(os.path.join(folder, n), now):
            try:
                os.unlink(os.path.join(folder, n))
            except OSError:
                pass


def write_whole(target, text, tmp_name=_tmp_name):
    """temp file (O_EXCL, O_NOFOLLOW, O_NONBLOCK), fsync, rename. NotChecked on a symlink, folder, FIFO or other non-regular target or temp."""
    try:
        if not stat.S_ISREG(os.lstat(target).st_mode):
            raise NotChecked("%s is a symlink, a folder or not a regular file: nothing written" % target)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise NotChecked("%s cannot be checked (%s): nothing written" % (target, type(e).__name__))
    sweep(target)
    tmp = tmp_name(target)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        try:
            fd = os.open(tmp, flags, 0o600)
        except FileExistsError:
            if not _stale_regular(tmp, time.time()):
                raise
            os.unlink(tmp)                                   # a regular file older than 10 minutes: a killed run
            fd = os.open(tmp, flags, 0o600)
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


def cron_lines(a):
    ck = os.path.abspath(a.checkout or os.path.join(HERE, ".."))
    sd = os.path.abspath(a.state_dir)
    return ["# run once: mkdir -p %s" % shlex.quote(sd),
            "*/10 * * * * flock -n %s timeout -k 10 300 bash %s >> %s 2>&1" % (shlex.quote(sd + "/cron-merged.lock"), shlex.quote(ck + "/tools/pr_merged_cron.sh"), shlex.quote(sd + "/cron-merged.out"))]


def main(argv=None, reader=None, tmp_name=_tmp_name):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--check-fresh", action="store_true")
    ap.add_argument("--max-age", type=int, default=MAX_AGE)
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--state-dir")
    ap.add_argument("--checkout")
    ap.add_argument("--window-days", default=None, help="ticket 2303: the window of this ONE run in days, a whole number from 1 to 30 (default WINDOW_DAYS 7, the bifrost pass); the clark pass of pr_merged_cron.sh passes a smaller one")
    a = ap.parse_args(argv)
    days = WINDOW_DAYS
    if a.window_days is not None:      # ticket 2303: refused before any read
        if not (a.window_days.isascii() and a.window_days.isdigit() and 1 <= int(a.window_days) <= MAX_WINDOW_DAYS):
            print(NC + "--window-days must be a whole number from 1 to %d (got %r), nothing read, nothing written" % (MAX_WINDOW_DAYS, a.window_days), file=sys.stderr)
            return 2
        days = int(a.window_days)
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
        try:
            doc = read_list(a.out, max_age=a.max_age)
        except NotChecked as e:
            print(NC + str(e), file=sys.stderr)
            return 2
        print("fresh: written %d s ago" % (time.time() - doc["written_at"]))
        return 0
    try:
        now = int(time.time())
        d = (reader or live_reader(window_days=days))(a.repo)
        out, wf, dropped, counted = entries_of(d, now, a.repo, days)
        text = json.dumps({"written_at": now, "window_from": wf, "prs": out}, indent=1, sort_keys=True) + "\n"
        write_whole(a.out, text, tmp_name)
    except NotChecked as e:
        print(NC + str(e) + "; the old list is kept", file=sys.stderr)
        return 2
    print("wrote %d merged PRs (window %d, window_from %d, pages %s) to %s; dropped %d%s" % (
        len(out), counted, wf, d.get("pages", "-"), a.out, len(dropped), (": " + "; ".join("%s %s" % x for x in dropped)) if dropped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
