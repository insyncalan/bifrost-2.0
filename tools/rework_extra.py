"""rework_extra (row 1982, part b): the PROOFS reader for the --extra file of tools/rework_prs.py. Pure parser plus one small function; no I/O of its own.

The fixer writes three lines in the fix PR body, one per name: `honesty: <40-hex>`, `named_tests: <40-hex>`, `affected_tests: <40-hex>` (leading spaces and a `- ` bullet are allowed, the names are case-sensitive, the sha is lowercase).
parse_proofs takes the sha as written (ruling WO-M41657, Romanoff); engine/bifrost/rework.py (PROOFS, submit) judges whether each sha is the fixed head: a different sha is a failed proof, the ticket stays in 4R with the reason "<name> not passed on the fixed head". Here NOT CHECKED is only a missing line, a malformed sha (not 40 lowercase hex), a name written twice with two shas, a body that is not text or an unreadable source: never an empty or partial dict. The stored head_sha of the PR is not compared here either.
proofs_entry reads the stored PR body through an INJECTED reader (the dume stored layout {body, head_sha, ...}), so this module makes no call to GitHub and starts no process. The default reader is a stub: dume refuses the bifrost repo on this box.
Part (a), the FILES: pr_files(reader, pr) from the dume `pr diff N` file_list (truncated or a bad shape = NotChecked); fix_files(diff_names, failed, fixed) = `git diff --name-only <failed> <fixed>` through an INJECTED diff_names (both shas 40 lowercase hex; an empty list or any error = NotChecked). The default diff_names runs git --git-dir=<DUME_MIRROR or ~/wo/mirror>/insyncalan__bifrost-2.0.git (bare) and is the tower mirror's: on any other box it is NOT CHECKED (mirror dir not wired). extra_entry joins pr_files, fix_files and proofs; main writes the --extra file {ticket: {pr_files, fix_files, proofs}} atomically (a ticket with a NotChecked part is left out, so rework_prs lists it NOT CHECKED) and prints `rework-extra entries=<n> not_checked=<n> written=<abs path>`.
Jobs file (--jobs): {ticket: {"pr": N, "failed_head": sha, "fixed_head": sha}}; the failed PR and the fix PR are the same PR N. The pr diff is the PR's file list as dume stores it. LIMIT: not run against a live dume or the live mirror (NOT CHECKED)."""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

GIT_TIMEOUT = 30  # seconds for the one git diff call; subprocess.run kills the child on timeout
NAMES = ("honesty", "named_tests", "affected_tests")
SHA = re.compile(r"[0-9a-f]{40}\Z")
LINE = re.compile(r"\s*(?:-\s+)?(%s):(.*)\Z" % "|".join(NAMES))


class NotChecked(Exception):
    """The reason this ticket cannot be checked."""


def parse_proofs(body, fixed_head):
    """-> {"honesty", "named_tests", "affected_tests": sha} or raises NotChecked(reason)."""
    if not isinstance(body, str):
        raise NotChecked("the PR body is not text")
    if not isinstance(fixed_head, str) or not SHA.match(fixed_head):
        raise NotChecked("the fixed head is not a full sha")
    found = {}
    for line in body.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        name, sha = m.group(1), m.group(2).strip()
        if not SHA.match(sha):
            raise NotChecked("%s: the sha is not 40 lowercase hex" % name)
        if found.get(name, sha) != sha:
            raise NotChecked("%s: duplicate line with another sha" % name)
        found[name] = sha
    missing = [n for n in NAMES if n not in found]
    if missing:
        raise NotChecked("no proofs line in the PR body for: %s" % ", ".join(missing))
    return {n: found[n] for n in NAMES}


def default_reader(pr_number):
    """Stub: the dume reader is not wired."""
    raise NotChecked("dume reader not wired: the bifrost repo is not allowed on this box")


def proofs_entry(body_reader, ticket, pr_number, fixed_head):
    """-> {"ticket", "proofs"} or {"ticket", "not_checked": [reason]}. body_reader(pr_number) -> the dume stored layout {body, head_sha, ...}."""
    try:
        stored = body_reader(pr_number)
        if not isinstance(stored, dict):
            raise NotChecked("the stored PR is not readable")
        if not isinstance(stored.get("body"), str):
            raise NotChecked("the stored PR has no body text")
        return {"ticket": ticket, "proofs": parse_proofs(stored["body"], fixed_head)}
    except NotChecked as e:
        return {"ticket": ticket, "not_checked": [str(e)]}
    except Exception as e:
        return {"ticket": ticket, "not_checked": ["the PR body could not be read: %s" % type(e).__name__]}


MIRROR_REPO = "insyncalan__bifrost-2.0.git"


def _names(x):
    return isinstance(x, list) and bool(x) and all(isinstance(i, str) and i for i in x)


def pr_files(reader, pr):
    """-> the file names of the PR from the dume `pr diff` layout, or raises NotChecked."""
    try:
        got = reader(pr)
        d = got.get("detail") if isinstance(got, dict) else None
        if not isinstance(d, dict):
            raise NotChecked("the pr diff is not readable")
        if d.get("truncated") is not False:
            raise NotChecked("the pr diff is truncated or says nothing about it")
        lst = d.get("file_list")
        if not isinstance(lst, list) or not lst:
            raise NotChecked("the pr diff has no file list")
        names = [f.get("filename") if isinstance(f, dict) else None for f in lst]
        if not _names(names):
            raise NotChecked("the pr diff file list has a bad entry")
        return names
    except NotChecked:
        raise
    except Exception as e:
        raise NotChecked("the pr diff could not be read: %s" % type(e).__name__)


def default_diff_names(failed, fixed, git_dir=None):
    """-> `git diff --name-only failed fixed` in the tower mirror (bare). Missing dir = NotChecked('mirror dir not wired')."""
    for sha in (failed, fixed):
        if not isinstance(sha, str) or not SHA.match(sha):
            raise NotChecked("a sha is not 40 lowercase hex")
    gd = git_dir or os.path.join(os.environ.get("DUME_MIRROR") or os.path.expanduser("~/wo/mirror"), MIRROR_REPO)
    if not os.path.isdir(gd):
        raise NotChecked("mirror dir not wired")
    try:
        p = subprocess.run(["git", "--git-dir=" + gd, "diff", "--name-only", "-z", failed, fixed], capture_output=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise NotChecked("git diff could not run: %s" % type(e).__name__)
    if p.returncode != 0:
        raise NotChecked("git diff failed in the mirror")
    try:
        text = p.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise NotChecked("git diff names are not UTF-8")
    parts = text.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


def fix_files(diff_names, failed_sha, fixed_sha):
    """-> the names changed between the failed and the fixed head, or raises NotChecked (bad sha, error, empty result)."""
    for sha in (failed_sha, fixed_sha):
        if not isinstance(sha, str) or not SHA.match(sha):
            raise NotChecked("a sha is not 40 lowercase hex")
    try:
        names = diff_names(failed_sha, fixed_sha)
    except NotChecked:
        raise
    except Exception as e:
        raise NotChecked("the diff could not be read: %s" % type(e).__name__)
    if not _names(names):
        raise NotChecked("the diff gave no file names")
    return names


def extra_entry(body_reader, diff_reader, diff_names, ticket, job):
    """-> {"ticket", "extra": {pr_files, fix_files, proofs}} or {"ticket", "not_checked": [reason, ..]}."""
    if not isinstance(job, dict) or type(job.get("pr")) is not int:
        return {"ticket": ticket, "not_checked": ["the job has no PR number"]}
    why, extra = [], {}
    pr, failed, fixed = job["pr"], job.get("failed_head"), job.get("fixed_head")
    for key, fn in (("pr_files", lambda: pr_files(diff_reader, pr)), ("fix_files", lambda: fix_files(diff_names, failed, fixed))):
        try:
            extra[key] = fn()
        except NotChecked as e:
            why.append("%s: %s" % (key, e))
    p = proofs_entry(body_reader, ticket, pr, fixed)
    if "proofs" in p:
        extra["proofs"] = p["proofs"]
    else:
        why += ["proofs: %s" % w for w in p["not_checked"]]
    return {"ticket": ticket, "not_checked": why} if why else {"ticket": ticket, "extra": extra}


def _write_atomic(path, text):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".rework_extra.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None, reader=None, diff_names=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", required=True, metavar="FILE")
    ap.add_argument("--out", required=True, metavar="FILE")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        with open(a.jobs) as f:
            jobs = json.load(f)
        if not isinstance(jobs, dict):
            raise ValueError("the jobs file is not an object")
        rd = reader or (lambda kind, n: default_reader(n))
        dn = diff_names or default_diff_names
        entries = [extra_entry(lambda n: rd("pr", n), lambda n: rd("diff", n), dn, str(t), j) for t, j in sorted(jobs.items())]
        res = {e["ticket"]: e["extra"] for e in entries if "extra" in e}
        path = os.path.abspath(a.out)
        _write_atomic(path, json.dumps(res, indent=1, sort_keys=True, allow_nan=False) + "\n")
    except Exception as e:      # noqa: BLE001  one line, rc 2, never a traceback
        out("NOT CHECKED: rework_extra did not run (%s)" % type(e).__name__)
        return 2
    bad = len(entries) - len(res)
    out("rework-extra entries=%d not_checked=%d written=%s" % (len(entries), bad, path))
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
