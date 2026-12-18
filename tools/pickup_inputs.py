#!/usr/bin/env python3
"""pickup_inputs (clark-plan #2116): writes the input files that tools/pickup_tick_run.py passes to tools/pickup_path.py, for the rows of the pickup queue.

    python3 tools/pickup_inputs.py --queue FILE --out DIR --claims-map FILE --checkout DIR [--clark-checkout DIR] [--sources MODULE:FUNC]

Writes to DIR, each whole (temp file, then rename): claims.json deps.json files.json bodies.json stamps.json adds.json repos.json heads.json on-main.json open-prs.json merged-prs.json.
  claims    {ticket: [lead]}      from --claims-map {ticket: lead} (wins), else the KV row `owner`, else [] (read, no owner; row 2131)
  deps      {ticket: [{ticket, merged}]}   from the body's `Depends on` lines; merged = the KV state of the dependency (entry_facts.kv_merged)
  files     {ticket: [paths]}     the files the body says it touches (entry_facts.touched_files: minus the paths on a line that starts `Not edited`), for the queue rows and for every row in stages 2-4
  bodies    {ticket: text}        the stored copy of the ticket (Dum-E store); a ticket with no stored copy has NO entry and one NOT CHECKED line
  stamps    {ticket: current|stale|none}   the last `REVIEW APPROVE <name> v<hex>` of the body then the comments: current when the hex is a prefix of points_hash(body)
  adds      {ticket: [paths]}     a (NEW) test case adds its file when the file is not on origin/main; a case whose function is already in the file on main lists the file here AND in on-main
  on-main   [paths]               the files of the rows above that hold their (NEW) case on origin/main already
  repos     {ticket: Dum-E repo name} for each queued ticket ("insyncalan/bifrost-2.0" for a Bifrost title or label, "code" = clark only for a body line `Repo: clark`; no rule, disagreeing rules, two Repo lines or an unknown value = NOT CHECKED, no entry; clark-plan #2117, #2169)
  heads     {repo: full 40-hex sha of origin/main in that repo's checkout} (the base of the branch order); a repo whose sha is not read is NOT CHECKED and has no entry
  merged-prs {ticket: {"prs": [{"pr", "repo", "state": merged|open|closed|not checked, "date"}], "done_check", "split"}} for each queued ticket (clark-plan #2125): the PRs the issue (body and comments) cites, read with Dum-E pr.get;
            cited = a pull URL https://github.com/<owner>/<repo>/pull/N only (insyncalan/clark = "code", insyncalan/bifrost-2.0; other repos ignored; no bare `PR N` / `#N` text: the repo would be a guess); counted = only a cited PR whose head branch is row-<ticket> or whose title says `Row <ticket>` / `clark-plan #<ticket>` (pr.get), else it is only mentioned. open_branch_pr = the number of an open PR whose head branch is row-<ticket> (from pr.list; key only when the whole open PR list was read), else null.
            done_check = a comment line `APPROVE-DONECHECK ...` that names the ticket id, or `DONE-CHECK <ticket> ... COMPLETE`; split = the Five items `Split:` line names parts (not `none`). A PR state not read: state "not checked" and one NOT CHECKED line.
  open-prs  {row: {"pr": N, "files": [paths]}}   open pull requests whose branch is exactly `row-N` or whose title starts `Row N` (N = 1-9 digits, ASCII, no leading zero; any other PR is filed under an `unknown:` key and counts as a clash for every ticket), with the files of each (Dum-E pr.list, then pr.diff per PR)
No call to gh. Reads: the KV (rows), the Dum-E store (bodies), Dum-E pr.list / pr.diff (open PRs), `git` on origin/main in the checkout of the ticket's repo (bifrost-2.0 for a title that says
"Bifrost 2.0, Pipeline" or starts "Bifrost Defect", else clark). A fact that cannot be read is left OUT of its file and printed as one `NOT CHECKED: ...` line, exit 2, never a guess. Exit 0 = every fact read.
--sources MODULE:FUNC: a factory that returns the readers (tests use it; the default is the live tower readers, tower python only).
LIMIT: the live readers (KV, Dum-E store, Dum-E pr.list/pr.diff/pr.get field names (the pr.get reply is read defensively: merged / state / merged_at; NOT CHECKED), a clark checkout on the tower) are NOT CHECKED here; tests use fixtures. The stamp check compares the hex with points_hash only
(the tower's legacy hash and migrations are not read): a stamp that only the legacy hash accepts shows stale, which skips the row, never picks it."""
import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import stat
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import entry_facts as ef, kv_ledger, kv_pickup_plan as kv_plan, points_hash as ph, ready, review_stamp as rs  # noqa: E402

BIFROST_REPO, CLARK_REPO = "insyncalan/bifrost-2.0", "code"      # the repo names Dum-E accepts (probed by Jarvis 06-12 18:46 as requester pickup_inputs: the short "bifrost-2.0" is refused "not allowed", the long form works for pr.list and pr.diff; "code" = clark)
ALLOWED_REPOS = (BIFROST_REPO, CLARK_REPO)      # row 2169: the only two names repos.json may hold
REQUESTER = "pickup_inputs"
SOURCES_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*")
NEWCASE = re.compile(r"\(NEW\)\s*\|\s*test\s*:\s*([\w.\-]+(?:/[\w.\-]+)+\.\w+)(?:::([\w:]+))?", re.I)
BIFROST_TITLE = re.compile(r"Bifrost 2\.0, Pipeline|^Bifrost Defect")
PR_ROW = re.compile(r"[ \t]*row[ \t]+([1-9][0-9]{0,8})(?![0-9.])", re.ASCII | re.IGNORECASE)      # row 2163: a title names a row only when it STARTS `Row N`; N is 1-9 ASCII digits with no leading zero and no digit or dot after it
BRANCH_ROW = re.compile(r"row-([1-9][0-9]{0,8})\Z", re.ASCII)      # the branch is exactly row-N (\Z: no trailing newline)
LEAD0_BRANCH = re.compile(r"row-(0[0-9]{1,8})\Z", re.ASCII)      # row 2187: row-02182 is a key with a leading zero: refused with a note that names it
LEAD0_TITLE = re.compile(r"[ \t]*row[ \t]+(0[0-9]{1,8})(?![0-9.])", re.ASCII | re.IGNORECASE)
MAX_NOTES = 10      # NOT CHECKED notes for untellable PRs; the rest is one count line
PR_URL = re.compile(r"https://github\.com/insyncalan/(clark|bifrost-2\.0)/pull/(\d+)")
DONE_CHECK_LINE = re.compile(r"^\s*DONE-CHECK\s+(\d+)(?=\s)(?!.*(?i:(?<![A-Za-z])(?:not|never|no|cannot|without)(?![A-Za-z])|n't))(?:.*\s)?COMPLETE\s*$")      # `DONE-CHECK <id> ... COMPLETE`; a `not` before COMPLETE never matches
SPLIT_PARTS = re.compile(r"(?i)^(?:[2-9]|[1-9]\d+|two|three|four|five|six|seven|eight|nine|ten)(?![\w.])")      # `Split: 3 parts ...`, `Split: two pieces`; `none`, `one piece`, `n/a` are not a split
MAX_CITED = 50      # distinct cited PRs read per ticket; the rest are NOT CHECKED


MAX_DOC_BYTES = 8388608      # the largest stdout of the Dum-E store read that Live.doc parses (same cap as tools/sweep_comments.py)


class NotChecked(Exception):
    """a source that cannot be read; the message is the one line printed"""


class Live:
    """The live readers (tower python): rows from the KV, bodies from the Dum-E store, PRs from Dum-E, files from git."""
    def __init__(self, wo=None):
        self.wo = wo or os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")

    def rows(self):
        try:
            kvl = kv_ledger.cli_open("pickup-inputs")
        except Exception as e:
            raise NotChecked("NOT CHECKED: the KV rows were not read (%s)" % (str(e)[:120] or type(e).__name__))
        try:
            return kvl.rows()
        finally:
            kvl.close()

    def doc(self, t):
        """-> the stored issue document of ticket t (dict with body, comments), or None."""
        store = os.path.join(self.wo, "dume_store.py")
        if not os.path.isfile(store):
            return None
        try:
            r = subprocess.run([sys.executable, store, "get", str(t)], capture_output=True, text=True, timeout=120)
            # NO PIPE LIMIT: capture_output buffers all output, so the cap bounds parsing, not memory; the streamed read (Popen, read(limit+1)) is a separate row (ruled in 2147)
            if r.returncode != 0 or not isinstance(r.stdout, str):      # #2158: a failed read or a non-text stdout is not a document
                return None
            if len(r.stdout.encode()) > MAX_DOC_BYTES:      # UTF-8 bytes of the text-mode stdout; over the cap is not parsed (NOT CHECKED for every caller)
                return None
            d = json.loads(r.stdout)
        except (OSError, subprocess.SubprocessError, ValueError, RecursionError, MemoryError):      # #2158: hostile input gives None for this ticket, never aborts the run
            return None
        return d if isinstance(d, dict) else None

    def dume(self, op, repo, target, payload):
        """-> the reply's detail dict, or None. A fresh key each call."""
        if not os.path.isfile(os.path.join(self.wo, "dume_cli.py")):
            return None
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        try:
            import dume_client
            res = dume_client.send(op, repo, target, payload, REQUESTER, "%s:rd:%s:%s:%d" % (REQUESTER, op, target or "-", time.time_ns() // 1000), wait=90)
        except Exception:
            return None
        d = (res or {}).get("detail")
        return d if dume_client.ok(res) and isinstance(d, dict) else None

    def pr_list(self, repo):
        return self.dume("pr.list", repo, "", {"state": "open", "max_pages": 10})

    def pr_diff(self, repo, n):
        return self.dume("pr.diff", repo, str(n), {})

    def pr_state(self, repo, n):
        """-> {"state": merged|open|closed, "merged_at": iso|None} or None (not read). The pr.get reply fields are NOT CHECKED: read defensively."""
        d = self.dume("pr.get", repo, str(n), {})
        if not isinstance(d, dict):
            return None
        pr = d.get("pr") if isinstance(d.get("pr"), dict) else d
        at = pr.get("merged_at") if isinstance(pr.get("merged_at"), str) else None
        hd = pr.get("head")
        head = (hd.get("ref") if isinstance(hd, dict) else hd) if isinstance(hd, (dict, str)) else None
        head = head if isinstance(head, str) else None
        title = pr.get("title") if isinstance(pr.get("title"), str) else None
        st = str(pr.get("state") or "").lower()
        if pr.get("merged") is True or st == "merged" or at:
            return {"state": "merged", "merged_at": at, "head": head, "title": title}
        return {"state": st, "merged_at": None, "head": head, "title": title} if st in ("open", "closed") else None

    def main_file(self, checkout, path):
        return git_main_file(checkout, path)

    def main_sha(self, checkout):
        return git_main_sha(checkout)


def git_main_file(checkout, path):
    """-> ("present", text) | ("absent", None) | ("error", reason) for `path` on origin/main in the checkout. Only git, no network."""
    def git(*a):
        try:
            return subprocess.run(["git", "-C", checkout, *a], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            return type(e).__name__
    r = git("rev-parse", "--verify", "origin/main^{commit}")
    if isinstance(r, str) or r.returncode:
        return "error", "origin/main not readable in %s" % checkout
    r = git("cat-file", "-e", "origin/main:" + path)
    if isinstance(r, str):
        return "error", r
    if r.returncode:
        return "absent", None
    r = git("show", "origin/main:" + path)
    if isinstance(r, str) or r.returncode:
        return "error", "git show failed for " + path
    return "present", r.stdout.decode("utf-8", "replace")


def stamp_of(body, comments):
    """current | stale | none (the last REVIEW APPROVE stamp of the body then the comments against points_hash(body))."""
    last = rs.last_stamp(body, comments)
    if last is None:
        return "none"
    return "current" if ph.points_hash(body).startswith(last[1].lower()) else "stale"


def merged_of(rows, dep):
    """True | False | "not checked: ..." (a KV row outside the stage rules is not checked, never false)."""
    try:
        return ef.kv_merged(rows, dep)
    except kv_ledger.NotChecked as e:
        return ef.NC + str(e)


def body_facts(t, body, deps, files, notes, rows, want_deps=True):
    """Row 2161: files[t] and deps[t] from the body in its real forms (entry_facts.files_status / depends_status). A Files or Depends on section that is there but unreadable leaves the row with NO entry and one NOT CHECKED note: the pick path then reads the fact as not checked, never as an empty list."""
    paths, why = ef.files_status(body)
    if why:
        notes.append("NOT CHECKED: ticket %s: files: %s; fix: %s" % (t, why.replace(ef.NC, "", 1), ready.FILES_FIX))
    else:
        files[t] = paths
    if want_deps:
        nums, why = ef.depends_status(body)
        if why:
            notes.append("NOT CHECKED: ticket %s: depends: %s; fix: %s" % (t, why.replace(ef.NC, "", 1), ready.DEPENDS_FIX))
        else:
            deps[t] = [{"ticket": x, "merged": merged_of(rows, x)} for x in nums]


def adds_for(body, checkout, src):
    """-> (adds, on_main, reason): reason is a string when a main file could not be read (then adds and on_main are None)."""
    adds, onm = set(), set()
    for ln in (ready.section_lines(body) or []):
        m = NEWCASE.search(ln)
        if not m:
            continue
        path, case = m.group(1), (m.group(2) or "").split("::")[-1]
        state, txt = src.main_file(checkout, path)
        if state == "error":
            return None, None, txt
        if state == "absent":
            adds.add(path)
        elif case and re.search(r"def\s+%s\b" % re.escape(case), txt):
            adds.add(path)
            onm.add(path)
    return sorted(adds), onm, None


def pr_row_of(p):
    """the row a PR belongs to (row 2163): its branch, exactly row-<digits>, FIRST; else a title that starts `Row N` (PR_ROW); None when neither tells (the PR is then a clash for every ticket, see open_prs)."""
    head = p.get("head")
    ref = head.get("ref") if isinstance(head, dict) else (p.get("head_ref") or p.get("branch"))
    m = BRANCH_ROW.match(ref) if isinstance(ref, str) else None
    if m:
        return m.group(1)
    m = PR_ROW.match(p.get("title") or "") if isinstance(p.get("title"), str) else None
    return m.group(1) if m else None


QUEUE_PREFIX = "mergify/merge-queue/"      # row 2310: the head branch of a Mergify merge-queue temp PR


def is_queue_pr(p):
    """row 2310: True only when the head branch STARTS exactly `mergify/merge-queue/` AND pr_row_of gives None (a row-N branch or a `Row N` title still wins). pr.list carries no PR author, so the branch rule stands alone."""
    head = p.get("head")
    ref = head.get("ref") if isinstance(head, dict) else (p.get("head_ref") or p.get("branch"))
    return isinstance(ref, str) and ref.startswith(QUEUE_PREFIX) and pr_row_of(p) is None


def lead_zero_key(p):
    """row 2187: the key (as written, e.g. 02182) when the branch is row-0N or the title starts `Row 0N`, else None."""
    head = p.get("head")
    ref = head.get("ref") if isinstance(head, dict) else (p.get("head_ref") or p.get("branch"))
    m = LEAD0_BRANCH.match(ref) if isinstance(ref, str) else None
    if not m and isinstance(p.get("title"), str):
        m = LEAD0_TITLE.match(p["title"])
    return m.group(1) if m else None


def open_prs(src, notes, branch_prs=None):
    """-> {row: {"pr", "files"}} for the open PRs of both repos, or None (one NOT CHECKED line in notes) when any read is partial.
    branch_prs (a dict, clark-plan #2125): filled with {row: PR number} for each open PR whose head branch is exactly row-<row> (the highest PR number when two)."""
    out, untold, queued = {}, 0, 0
    for repo in (CLARK_REPO, BIFROST_REPO):
        pl = src.pr_list(repo)
        if not isinstance(pl, dict) or not isinstance(pl.get("prs"), list) or pl.get("complete") is not True:
            notes.append("NOT CHECKED: open PRs of %s were not read completely (pr.list): open-prs.json not written" % repo)
            return None
        for p in pl["prs"]:
            if not isinstance(p, dict):
                continue
            if isinstance(branch_prs, dict):
                hd = p.get("head")
                ref = hd.get("ref") if isinstance(hd, dict) else (p.get("head_ref") or p.get("branch"))
                bm = BRANCH_ROW.match(ref) if isinstance(ref, str) else None
                if bm and isinstance(p.get("number"), int):
                    branch_prs[bm.group(1)] = max(branch_prs.get(bm.group(1)) or 0, p["number"])
            if is_queue_pr(p):
                queued += 1      # row 2310: skipped, counted in one note below; its files are those of the PRs it carries
                continue
            row = pr_row_of(p)
            if row is None:
                row = "unknown:%s#%s" % (repo, str(p.get("number"))[:12])      # row 2163: a PR whose row cannot be told touches its files for EVERY ticket (its key is no ticket; short)
                untold += 1
                if untold <= MAX_NOTES:
                    z = lead_zero_key(p)
                    if z:
                        notes.append("NOT CHECKED: PR #%s of %s names row %s with a leading zero: refused, counted as a clash for every ticket" % (str(p.get("number"))[:12], repo, z))
                    else:
                        notes.append("NOT CHECKED: PR #%s of %s names no row (branch not row-N, title not `Row N`): counted as a clash for every ticket" % (str(p.get("number"))[:12], repo))
            files = p.get("files")
            if not isinstance(files, list):
                d = src.pr_diff(repo, p.get("number"))
                if not isinstance(d, dict) or d.get("truncated") or not isinstance(d.get("file_list"), list):
                    notes.append("NOT CHECKED: files of PR #%s (%s) were not read (pr.diff): open-prs.json not written" % (p.get("number"), repo))
                    return None
                files = [f.get("filename") for f in d["file_list"] if isinstance(f, dict)]
            names = [f.get("filename") if isinstance(f, dict) else f for f in files]      # a list or dict entry is no name (row 2164); a set would raise on it
            num = p.get("number")
            num = num if isinstance(num, int) and not isinstance(num, bool) else (int(num) if isinstance(num, str) and re.fullmatch(r"[0-9]{1,12}", num) else 0)      # a text number is read, never a TypeError
            cur = out.setdefault(row, {"pr": num, "files": []})
            cur["pr"] = max(cur["pr"] or 0, num)
            cur["files"] = sorted(set(cur["files"]) | {n for n in names if isinstance(n, str)})
    if untold:      # row 2187 AP3: the count line is always printed (the per-PR notes stay capped at MAX_NOTES)
        notes.append("NOT CHECKED: %d open PR(s) name no row%s: each counted as a clash for every ticket" % (untold, (" (%d more than the %d named above)" % (untold - MAX_NOTES, MAX_NOTES)) if untold > MAX_NOTES else ""))
    if queued:      # row 2310: never silent; not a NOT CHECKED line
        notes.append("skipped %d Mergify merge-queue PR(s)" % queued)
    return out


REPO_LINE = re.compile(r"^Repo: ([^\r\n]*?)[ \t\r]*$", re.M)      # row 2169: one body line, anchored at the line start, ASCII; trailing spaces, tabs and CR are dropped; any other text before `Repo:` or a lookalike letter is not a Repo line
FENCE = re.compile(r"^[ \t]*(```|~~~)|^[^\n]*<", re.M)      # row 2169: a cut line: a fence-marker line (any length, any indent, any info string) or any line holding a `<` (html comment, pre, code, details): fail closed


def outside_fences(body):
    """row 2169: fail closed, no toggle state: only the body text BEFORE the first fence-marker line (``` or ~~~) or line holding `<`.
    Repo lines after the first fence marker are ignored, so the Repo line must come first."""
    m = FENCE.search(body)
    return body if m is None else body[:m.start()]


REPO_VALUES = {"clark": CLARK_REPO, "bifrost-2.0": BIFROST_REPO}


def repo_of(d):
    """row 2169: -> (repo, None) from a KNOWN rule, or (None, why). No default repo. Rule (Romanoff 07-12 07:04):
    (1) the title prefix `Bifrost Defect:` (BIFROST_TITLE) or the label `Bifrost 2.0` gives bifrost-2.0;
    (2) a body line exactly `Repo: clark` or `Repo: bifrost-2.0`, ONCE, is the only way to clark.
    Rules that disagree, two Repo lines, an unknown Repo value, a non-str body, or an empty title with no Repo line: (None, why).
    ASSUMPTION (not told): the Live.doc shape probed so far is body, comments, title; the key `labels` (list of str or {"name"}) is read if present."""
    body = d.get("body")
    if not isinstance(body, str):
        return None, "the body is not text"
    lines = REPO_LINE.findall(outside_fences(body))
    if len(lines) > 1:
        return None, "the body has %d Repo lines" % len(lines)
    told = None
    if lines:
        if lines[0] not in REPO_VALUES:
            return None, "the Repo line value %r is not clark or bifrost-2.0" % (lines[0][:60],)
        told = REPO_VALUES[lines[0]]
    title = d.get("title")
    title = title if isinstance(title, str) else ""
    labels = d.get("labels") if isinstance(d.get("labels"), list) else []
    names = {n for n in ((x.get("name") if isinstance(x, dict) else x) for x in labels) if isinstance(n, str)}
    bif = bool(BIFROST_TITLE.search(title)) or "Bifrost 2.0" in names
    if bif and told == CLARK_REPO:
        return None, "the title or label says bifrost-2.0 but the body says Repo: clark (the rules disagree)"
    if bif:
        return BIFROST_REPO, None
    if told:
        return told, None
    if not title.strip():
        return None, "the title is empty or missing and the body has no Repo line"
    return None, "the title has no Bifrost prefix, no Bifrost 2.0 label and the body has no Repo line"


def cited_prs(texts, repo):
    """-> [(repo, n)] in order: pull URLs (repo from the URL) and `PR #N` / `PR N` / `pull request #N` (the ticket's own repo). A bare #N is not a PR."""
    out = []
    for t in texts:
        found = [(m.start(), (CLARK_REPO if m.group(1) == "clark" else BIFROST_REPO), int(m.group(2))) for m in PR_URL.finditer(t)]
        for _pos, r, n in sorted(found):
            if (r, n) not in out:
                out.append((r, n))
    return out


def merged_entry(t, body, comments, repo, src, notes):
    """the merged-prs entry of ticket t (see the module doc)"""
    prs = []
    cited = cited_prs([body] + comments, repo)
    if len(cited) > MAX_CITED:
        notes.append("NOT CHECKED: %d cited PRs not read (more than %d for ticket %s)" % (len(cited) - MAX_CITED, MAX_CITED, t))
        prs.append({"pr": cited[MAX_CITED][1], "repo": cited[MAX_CITED][0], "state": "not checked", "date": None})
        cited = cited[:MAX_CITED]
    for r, n in cited:
        st = src.pr_state(r, n) if hasattr(src, "pr_state") else None
        if not isinstance(st, dict) or st.get("state") not in ("merged", "open", "closed"):
            notes.append("NOT CHECKED: PR state of #%s not read" % n)
            prs.append({"pr": n, "repo": r, "state": "not checked", "date": None})
            continue
        head, title = st.get("head"), st.get("title")
        if not isinstance(head, str) and not isinstance(title, str):      # the PR's own branch and title not read: cannot say it belongs to this row
            notes.append("NOT CHECKED: PR state of #%s not read" % n)
            prs.append({"pr": n, "repo": r, "state": "not checked", "date": None})
            continue
        if not (head == "row-%s" % t or (isinstance(title, str) and re.search(r"(?i)(?<![\w.#-])(?:row\s+%s|clark-plan\s+#%s)(?!\.?\w)" % (t, t), title) and not re.match(r"(?i)\s*revert\w*", title))):
            continue      # a PR that is not this row's (branch row-N, or a title naming the row) is only mentioned: it never counts
        at = st.get("merged_at")
        prs.append({"pr": n, "repo": r, "state": st["state"], "date": at[:10] if st["state"] == "merged" and isinstance(at, str) and at else None})
    lines = [ln for c in comments for ln in c.splitlines()]
    own = re.compile(r"^\s*APPROVE-DONECHECK\s+%s(?![\w.-])" % re.escape(str(t)))      # the ticket id is the first token after the verb
    done = any(own.match(ln) or (DONE_CHECK_LINE.match(ln) and DONE_CHECK_LINE.match(ln).group(1) == str(t)) for ln in lines)
    split = False
    for ln in (ready.section_lines(body) or []):
        m = ready.FIELD.match(ln)
        if m and m.group(1).lower() == "split" and SPLIT_PARTS.match(m.group(2).strip()):
            split = True
    return {"prs": prs, "done_check": done, "split": split}


def git_main_sha(checkout):
    """-> the full 40-hex sha of origin/main in the checkout, or None (git failed or the answer is not a full sha)."""
    try:
        r = subprocess.run(["git", "-C", checkout, "rev-parse", "origin/main"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", out) else None


def build(queue, cmap, src, checkouts):
    """-> (files {name: object}, notes [lines]). checkouts = {"bifrost": dir|None, "clark": dir|None}."""
    notes = []
    try:
        rows = src.rows()
    except NotChecked as e:
        return {}, [str(e)]
    queue = [str(x) for x in queue]
    busy = sorted({b for t in queue for b, _s in ef.kv_busy(rows, t) if b not in queue})
    bodies, stamps, claims, deps, files, adds, om = {}, {}, {}, {}, {}, {}, set()
    repos, heads, merged = {}, {}, {}      # #2117: the Dum-E repo of each queued ticket and the main sha of each repo (the branch order's base)
    for t in queue + busy:
        d = src.doc(t)
        if not isinstance(d, dict) or not isinstance(d.get("body"), str):
            notes.append("NOT CHECKED: no stored copy of ticket %s" % t)
            continue
        body = d["body"]
        bodies[t] = body
        body_facts(t, body, deps, files, notes, rows, want_deps=t in queue)
        if t not in queue:
            continue
        stamps[t] = stamp_of(body, [c.get("body") or "" for c in d.get("comments") or [] if isinstance(c, dict)])
        mo = cmap.get(t)
        if isinstance(mo, str) and not mo.strip() and t in cmap:      # row 2188: a blank value is refused with one note and is never a lead (it does not fall back to the KV owner)
            notes.append("NOT CHECKED: ticket %s: the claims map owner is blank, no claim lead" % t)
            claims[t] = [""]
        elif isinstance(mo, str) and mo.strip():
            kvo = (rows.get(t) or {}).get("owner") if isinstance(rows.get(t), dict) else None
            if isinstance(kvo, str) and kv_plan.owner_name(kvo):      # row 2396: a row that has an owner takes its claim lead from the KV owner; a stale map entry (the map is hand-made) never blocks it
                claims[t] = [kv_plan.roster_name(kvo.strip())]
            else:
                claims[t] = [kv_plan.roster_name(kv_plan.owner_name(mo))]      # row 2131: the map is read only when the row has no owner; text that is not one name is [None] (pickup_path says "not a single name")
        elif (isinstance(mo, (list, dict)) and mo) or (mo is not None and not isinstance(mo, (str, list, dict))):
            claims[t] = [None]      # a list, record, number or bool in the map is not a name and is not replaced by the KV owner
        else:      # a blank map owner: the KV row owner; a row with none is read as [] ("no owner" in the entry check), never left out (that reads "claim not read" and holds the queue)
            own = (rows.get(t) or {}).get("owner") if isinstance(rows.get(t), dict) else None
            claims[t] = [kv_plan.roster_name(own.strip())] if isinstance(own, str) and kv_plan.owner_name(own) else []
        repo, why = repo_of(d)
        if repo is None:      # row 2169: no default repo; nothing is read or ordered for this row
            notes.append("NOT CHECKED: ticket %s: no known rule tells the repo (%s): no repos entry, no ref, no order" % (t, why))
            continue
        kind = "bifrost" if repo == BIFROST_REPO else "clark"
        merged[t] = merged_entry(t, body, [c.get("body") or "" for c in d.get("comments") or [] if isinstance(c, dict)], repo, src, notes)
        if repo not in heads and checkouts.get(kind):
            sha = src.main_sha(checkouts[kind]) if hasattr(src, "main_sha") else None
            if sha:
                heads[repo] = sha
            else:
                notes.append("NOT CHECKED: main sha of %s (origin/main in the %s checkout) was not read" % (repo, kind))
        if repo not in ALLOWED_REPOS:      # row 2169 AP2: the write to repos holds only the two allowed names
            notes.append("NOT CHECKED: ticket %s: repo %r is not an allowed repo: no repos entry" % (t, repo))
        elif repo in heads:
            repos[t] = repo
        if not checkouts.get(kind):
            notes.append("NOT CHECKED: ticket %s: no %s checkout given, so adds and on-main are not read" % (t, kind))
            continue
        a, o, why = adds_for(body, checkouts[kind], src)
        if why:
            notes.append("NOT CHECKED: ticket %s: %s" % (t, why))
            continue
        adds[t] = a
        om |= o
    bprs = {}
    prs = open_prs(src, notes, bprs)
    if prs is not None:      # the open PR list was read whole: a ticket whose branch row-N is the head of an open PR says so (clark-plan #2125); not read: no key, the check is not run
        for t in merged:
            merged[t]["open_branch_pr"] = bprs.get(t)
    out = {"claims": claims, "deps": deps, "files": files, "bodies": bodies, "stamps": stamps, "adds": adds, "on-main": sorted(om), "repos": repos, "heads": heads, "merged-prs": merged}
    if prs is not None:
        out["open-prs"] = prs
    return out, notes


NAMES = ("claims", "deps", "files", "bodies", "stamps", "adds", "on-main", "open-prs", "repos", "heads", "merged-prs")


def write_all(outdir, files):
    """Each file whole (temp, rename). A file this run could not make is REMOVED, so the tick never reads an old one."""
    os.makedirs(outdir, exist_ok=True)
    for name in NAMES:
        if name not in files and os.path.lexists(os.path.join(outdir, name + ".json")):
            os.remove(os.path.join(outdir, name + ".json"))
    for name, obj in files.items():
        p = os.path.join(outdir, name + ".json")
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=1, sort_keys=True)
        os.replace(p + ".tmp", p)


def load_sources(spec):
    if not spec:
        return Live()
    if not SOURCES_RE.fullmatch(spec):
        raise SystemExit("NOT CHECKED: --sources must be MODULE:FUNC")
    mod, _, fn = spec.partition(":")
    return getattr(importlib.import_module(mod), fn)()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--queue", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--claims-map", required=True)
    ap.add_argument("--checkout", help="the bifrost-2.0 checkout (origin/main is read with git)")
    ap.add_argument("--clark-checkout", help="the clark checkout, for the rows built in clark")
    ap.add_argument("--sources", help="MODULE:FUNC returning the readers (tests)")
    a = ap.parse_args(argv)
    path = a.queue
    try:
        if not stat.S_ISREG(os.stat(a.queue).st_mode):      # a FIFO or device would block the read
            raise OSError("not a regular file")
        with open(a.queue, encoding="utf-8") as fh:
            queue = json.load(fh)
        path = a.claims_map
        if not stat.S_ISREG(os.stat(a.claims_map).st_mode):
            raise OSError("not a regular file")
        with open(a.claims_map, encoding="utf-8") as fh:
            cmap = {str(k): v for k, v in json.load(fh).items()}
        if not isinstance(queue, list):
            raise ValueError("queue is not a list")
    except (OSError, ValueError, AttributeError, RecursionError) as e:
        print("NOT CHECKED: queue or claims map not read (%s: %s)" % (path, type(e).__name__))
        return 2
    files, notes = build(queue, cmap, load_sources(a.sources), {"bifrost": a.checkout, "clark": a.clark_checkout})
    write_all(a.out, files)
    print("pickup-inputs queue=%d written=%s notes=%d" % (len(queue), ",".join(sorted(files)) or "-", len(notes)))
    for n in notes:
        print(n)
    return 2 if any(not n.startswith("skipped ") for n in notes) else 0      # row 2310: a skip note alone is no refusal


if __name__ == "__main__":
    sys.exit(main())
