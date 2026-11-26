#!/usr/bin/env python3
"""done_check.py: report-only check of a PR body's Point map (PLAYBOOK 4.1).

Usage: done_check.py <PR> [--repo insyncalan/clark] [--ref origin/main] [--at-head] [--file body.md --sha SHA]
Per point prints ON MAIN / NOT ON MAIN / MISSING MAP / NOT CHECKED.
  ON MAIN      cited file:line exists at the PR head sha, the named test (def <test>) exists,
               and the same file+test are also present at --ref (default main). Use --at-head
               to skip the main comparison (pre-merge dry run: head counts as main).
  NOT ON MAIN  status is Partial/Not here, or cited text/test not found, or not on --ref yet.
  MISSING MAP  no map, or row without file:line or test, or a ticket point not in the map.
  NOT CHECKED  BY EYE points (never pass).
Final line: `Closes` allowed only with zero MISSING, NOT ON MAIN and NOT CHECKED, else `Part of only`.
PR state/body/head/files: read from the Dum-E ISSUEBODY store (prdiff.<N>, op pr.diff); missing or stale = a request is queued and the run ends with NOT_CHECKED "pr.diff pending" (exit 3).
The cited-file reads at the head sha and at main (file_at) come from the local bare mirror ~/wo/mirror (git show; filled by the Dum-E op git.fetch: refs/mirror/pull/<N>, refs/mirror/heads/main).
A ref not in the mirror = ONE git.fetch request queued and NOT_CHECKED (exit 3), never a guess. No GitHub call in this file. Never writes to GitHub.
"""
import argparse, json, os, re, sys
sys.path.insert(0, os.path.expanduser("~/wo")); import dume_reads as DR   # D3: mirror + Dum-E reads, no GitHub call

DEFAULT_REPO = "insyncalan/clark"
_cache = {}
_nc = {}


def gh(*a, **k):
    """tripwire (D3 22-11): the direct GitHub read is gone; a caller or test that still reaches for it gets an error, never a silent read"""
    raise RuntimeError("NOT_CHECKED: direct GitHub reads were removed (D3); use the Dum-E store or the mirror")


_ctx = {"pr": None, "by": "done_check", "wait": 0}   # set by main(): the PR number (for git.fetch pull/<n>/head) and the requester id


def file_at(repo, path, ref):
    """file text at `ref` (a 40-hex head sha, or a branch name such as main) from the local mirror ~/wo/mirror (filled by the Dum-E op git.fetch); None = the path is not in that commit.
    A ref that is not in the mirror yet: ONE git.fetch request is queued and dume_reads.NotChecked is raised (never a guess, never a GitHub call)."""
    key = (repo, path, ref)
    if (repo, ref) in _nc: raise DR.NotChecked(_nc[(repo, ref)])   # one request per ref and run, the later points repeat the message
    if key not in _cache:
        try:
            if re.fullmatch(r"[0-9a-f]{40}", ref or ""):
                if _ctx["pr"] is None:
                    if not DR.has_commit(repo, ref): raise DR.NotChecked("NOT_CHECKED: head %s is not in the mirror and no PR number is known to fetch it" % ref[:8])
                else: DR.ensure_pull(repo, _ctx["pr"], ref, _ctx["by"], _ctx["wait"])
                rev = ref
            else:
                DR.ensure_branch(repo, ref, _ctx["by"], 600, _ctx["wait"]); rev = DR.main_ref(ref)
        except DR.NotChecked as e: _nc[(repo, ref)] = str(e); raise
        _cache[key] = DR.show(repo, rev, path)
    return _cache[key]


def parse_map(body):
    """Return list of rows {ap,status,where,test} from the '## Point map' table, or None if no map."""
    m = re.search(r"(?im)^#{1,6}\s*Point map\s*$", body)
    if not m:
        return None
    rows = []
    for ln in body[m.end():].split("\n"):
        s = ln.strip()
        if s.startswith("#"):
            break
        mm = re.match(r"^\|\s*[*`]*AP\s*(\d+)[*`]*\s*\|(.*)$", s)
        if mm:
            cells = [c.strip() for c in mm.group(2).strip().rstrip("|").split("|")]
            cells += [""] * (3 - len(cells))
            rows.append({"ap": int(mm.group(1)), "status": cells[0], "where": cells[1], "test": cells[2]})
    return rows


def parse_where(cell):
    """Return list of (path, line_start, line_end)."""
    out = []
    for m in re.finditer(r"`?([\w./@+-]+\.\w+):(\d+)(?:-(\d+))?`?", cell):
        a = int(m.group(2))
        out.append((m.group(1), a, int(m.group(3) or a)))
    return out


def parse_tests(cell):
    """Return (names, by_eye). names may carry an optional file prefix (path::name)."""
    if re.search(r"(?i)\bby eye\b", cell):
        return [], True
    names = []
    for m in re.finditer(r"`?(?:([\w./-]+\.py)(?:::|:))?\b(test_\w+|\w*_test\w*|\w+_1\d{3})\b`?", cell):
        names.append((m.group(1), m.group(2)))
    return names, False


def check_point(repo, row, sha, ref, pr_files, at_head):
    st = row["status"].strip().lower()
    names, by_eye = parse_tests(row["test"])
    if by_eye:
        return "NOT CHECKED", "BY EYE point, needs a hand check"
    where = parse_where(row["where"])
    if st.startswith("not here") or st.startswith("partial"):
        if not where or not names:
            return "NOT ON MAIN", "status %s" % row["status"]
        return "NOT ON MAIN", "status %s (not complete)" % row["status"]
    if not where or not names:
        miss = "file:line" if not where else "test name"
        return "MISSING MAP", "no %s in the row" % miss
    try: return _check_files(repo, where, names, sha, ref, pr_files, at_head)
    except DR.NotChecked as e: return "NOT CHECKED", str(e)


def _check_files(repo, where, names, sha, ref, pr_files, at_head):
    refs = [("head " + sha[:8], sha)] + ([] if at_head else [("main", ref)])
    notes = []
    for label, r in refs:
        for path, a, b in where:
            txt = file_at(repo, path, r)
            if txt is None:
                return "NOT ON MAIN", "%s: %s not found at %s" % (label, path, label)
            n = len(txt.split("\n"))
            if b > n:
                return "NOT ON MAIN", "%s: %s has only %d lines, cited %d" % (label, path, n, b)
        for tfile, name in names:
            cands = [tfile] if tfile else [f for f in pr_files if "test" in f.lower()]
            if not tfile:
                cands += [p for p, _, _ in where if "test" in p.lower() and p not in cands]
            found = False
            for c in cands:
                t = file_at(repo, c, r)
                if t and re.search(r"def\s+%s\b" % re.escape(name), t):
                    found = True
                    break
            if not found:
                return "NOT ON MAIN", "%s: no 'def %s' found" % (label, name)
        notes.append(label + " ok")
    return "ON MAIN", ", ".join(notes)


def evaluate(body, repo, sha, ref, pr_files, at_head=False):
    """Return (list of (ap,verdict,note), closes_allowed)."""
    rows = parse_map(body)
    if not rows:
        return [(0, "MISSING MAP", "no '## Point map' table with AP rows")], False
    out = []
    seen = set()
    for r in rows:
        seen.add(r["ap"])
        v, note = check_point(repo, r, sha, ref, pr_files, at_head)
        out.append((r["ap"], v, note))
    nums = sorted(seen)
    for n in range(1, (nums[-1] if nums else 0) + 1):
        if n not in seen:
            out.append((n, "MISSING MAP", "AP%d has no row (gap in the map)" % n))
    out.sort()
    ok = all(v == "ON MAIN" for _, v, _ in out)
    return out, ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="done check of a PR point map (report only)")
    ap.add_argument("pr", type=int)
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--at-head", action="store_true", help="skip the main comparison (pre-merge)")
    ap.add_argument("--file", help="read the PR body from this file instead of GitHub")
    ap.add_argument("--sha", help="head sha to use with --file")
    ap.add_argument("--wait", type=int, default=0, help="seconds to wait for a queued git.fetch (default 0: queue and say NOT_CHECKED)")
    a = ap.parse_args(argv)
    ref = re.sub(r"^origin/", "", a.ref)
    if a.file:
        body, sha, pr_files = open(a.file, encoding="utf-8").read(), a.sha or ref, []
    else:
        sys.path.insert(0, os.path.expanduser("~/wo")); import prdiff_reader   # D3 (22-11): PR state, body, head sha and file names come from ISSUEBODY prdiff.<N> (Dum-E pr.diff)
        d, note = prdiff_reader.pr_doc(a.pr, os.environ.get("DONE_CHECK_BY", "done_check"), repo=a.repo)
        if d is None:
            print("%s (PR %d)" % (note, a.pr))
            return 3
        body, sha = d.get("pr_body") or "", d["head_sha"]
        pr_files = [f["filename"] for f in d.get("comments") or [] if f.get("filename")]
        print("PR %d head %s state %s%s" % (a.pr, sha[:8], d.get("pr_state"), " merged" if d.get("pr_merged") else ""))
    _ctx.update(pr=None if a.file else a.pr, by=os.environ.get("DONE_CHECK_BY", "done_check"), wait=a.wait)
    res, ok = evaluate(body, a.repo, sha, ref, pr_files, a.at_head)
    for n, v, note in res:
        print("%s: %s  %s" % ("AP%d" % n if n else "map", v, note))
    print("Closes allowed" if ok else "Part of only")
    if any(note.startswith("NOT_CHECKED:") for _, _, note in res): return 3   # a mirror read is pending: not a verdict
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
