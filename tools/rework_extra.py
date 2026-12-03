"""rework_extra (row 1982, part b): the PROOFS reader for the --extra file of tools/rework_prs.py. Pure parser plus one small function; no I/O of its own.

The fixer writes three lines in the fix PR body, one per name: `honesty: <40-hex>`, `named_tests: <40-hex>`, `affected_tests: <40-hex>` (leading spaces and a `- ` bullet are allowed, the names are case-sensitive, the sha is lowercase).
parse_proofs takes the sha as written (ruling WO-M41657, Romanoff); engine/bifrost/rework.py (PROOFS, submit) judges whether each sha is the fixed head: a different sha is a failed proof, the ticket stays in 4R with the reason "<name> not passed on the fixed head". Here NOT CHECKED is only a missing line, a malformed sha (not 40 lowercase hex), a name written twice with two shas, a body that is not text or an unreadable source: never an empty or partial dict. The stored head_sha of the PR is not compared here either.
proofs_entry reads the stored PR body through an INJECTED reader (the dume stored layout {body, head_sha, ...}), so this module makes no call to GitHub and starts no process. The default reader is a stub: dume refuses the bifrost repo on this box.
Part (a), the FILES, both from the tower mirror by sha (rulings WO-M41859 B, WO-M41867): pr_files(diff_names, main_tip, failed) = `git diff --name-only --no-renames -z <main tip>...<failed head>` (three dots, git takes the merge base); fix_files(diff_names, failed, fixed) = `git diff --name-only --no-renames -z <failed> <fixed>` (two dots). Every sha is 40 lowercase hex; an empty list, a diff error, a timeout or a sha that is not in the mirror = NotChecked. The default main_tip reads refs/mirror/heads/main in the mirror; this tool fetches nothing (the tower consumer fetched the shas). The default diff_names runs git --git-dir=<DUME_MIRROR or ~/wo/mirror>/insyncalan__bifrost-2.0.git (bare) and is the tower mirror's: on any other box it is NOT CHECKED (mirror dir not wired). extra_entry joins pr_files, fix_files and proofs; main writes the --extra file {ticket: {pr_files, fix_files, proofs}} atomically (a ticket with a NotChecked part is left out, so rework_prs lists it NOT CHECKED) and prints `rework-extra entries=<n> not_checked=<n> written=<abs path>`.
fix_files is cut to the PR's own paths (row 1985): a path that is in neither PR list (failed head, fixed head) came only from a merge of main into the branch and is left out.
Jobs file (--jobs): {ticket: {"pr": N, "failed_head": sha, "fixed_head": sha}} (no base key: the base is main's tip in the mirror); the failed PR and the fix PR are the same PR N. `dume pr diff` is not used. LIMIT: not run against a live dume or the live mirror (NOT CHECKED)."""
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


def _open_regular(path):
    """open a text file only if it is a regular file (a FIFO would block the open forever; a symlink is refused): the repo helper exit_tick.open_regular. Raises OSError."""
    import exit_tick
    return open(exit_tick.open_regular(path, os.O_RDONLY))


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


def _sha(x, what):
    if not isinstance(x, str) or not SHA.match(x):
        raise NotChecked("%s is not 40 lowercase hex" % what)
    return x


def pr_files(diff_names, main_tip, failed_sha):
    """-> the names changed by the failed head against main: diff_names(<main tip>, <failed head>, dots=3) = `git diff --name-only --no-renames -z <main tip>...<failed head>`. Raises NotChecked."""
    _sha(failed_sha, "the failed head")
    try:
        tip = main_tip()
    except NotChecked:
        raise
    except Exception as e:
        raise NotChecked("the main tip could not be read: %s" % type(e).__name__)
    _sha(tip, "the main tip")
    try:
        names = diff_names(tip, failed_sha, dots=3)
    except NotChecked:
        raise
    except Exception as e:
        raise NotChecked("the pr diff could not be read: %s" % type(e).__name__)
    if not _names(names):
        raise NotChecked("the pr diff gave no file names")
    return names


def _mirror(git_dir):
    gd = git_dir or os.path.join(os.environ.get("DUME_MIRROR") or os.path.expanduser("~/wo/mirror"), MIRROR_REPO)
    if not os.path.isdir(gd):
        raise NotChecked("mirror dir not wired")
    return gd


def _git(gd, args):
    try:
        p = subprocess.run(["git", "--git-dir=" + gd] + args, capture_output=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise NotChecked("git could not run: %s" % type(e).__name__)
    if p.returncode != 0:
        raise NotChecked("git failed in the mirror")
    try:
        return p.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise NotChecked("git output is not UTF-8")


def default_main_tip(git_dir=None):
    """-> the 40-hex tip of main in the tower mirror (git rev-parse refs/mirror/heads/main). The tower consumer fetched it; this tool fetches nothing."""
    out = _git(_mirror(git_dir), ["rev-parse", "--verify", "-q", "refs/mirror/heads/main"]).strip()
    return _sha(out, "the mirror main tip")


def default_diff_names(failed, fixed, git_dir=None, dots=2):
    """-> `git diff --name-only --no-renames -z failed fixed` (dots=2) or `failed...fixed` (dots=3) in the tower mirror (bare). Missing dir = NotChecked('mirror dir not wired')."""
    for sha in (failed, fixed):
        _sha(sha, "a sha")
    gd = _mirror(git_dir)
    rng = [failed + "..." + fixed] if dots == 3 else [failed, fixed]
    parts = _git(gd, ["diff", "--name-only", "--no-renames", "-z"] + rng).split("\0")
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


def own_fix_files(diff_names, main_tip, failed_sha, fixed_sha):
    """-> fix_files cut to the PR's own paths (row 1985): the two-dot list leaves out a path that is in neither PR list, the failed-head list or the fixed-head list (three dots from the main tip), because it came only from a merge of main into the branch. Raises NotChecked (an unfetchable sha, or nothing left)."""
    raw = fix_files(diff_names, failed_sha, fixed_sha)
    own = set(pr_files(diff_names, main_tip, failed_sha)) | set(pr_files(diff_names, main_tip, fixed_sha))
    kept = [f for f in raw if f in own]
    if not kept:
        raise NotChecked("the fix changed no file of the PR")
    return kept


def extra_entry(body_reader, diff_names, main_tip, ticket, job):
    """-> {"ticket", "extra": {pr_files, fix_files, proofs}} or {"ticket", "not_checked": [reason, ..]}."""
    if not isinstance(job, dict) or type(job.get("pr")) is not int:
        return {"ticket": ticket, "not_checked": ["the job has no PR number"]}
    why, extra = [], {}
    pr, failed, fixed = job["pr"], job.get("failed_head"), job.get("fixed_head")
    for key, fn in (("pr_files", lambda: pr_files(diff_names, main_tip, failed)), ("fix_files", lambda: own_fix_files(diff_names, main_tip, failed, fixed))):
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


def main(argv=None, diff_names=None, main_tip=None, out=print, body_reader=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", required=True, metavar="FILE")
    ap.add_argument("--out", required=True, metavar="FILE")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        with _open_regular(a.jobs) as f:
            jobs = json.load(f)
        if not isinstance(jobs, dict):
            raise ValueError("the jobs file is not an object")
        entries = [extra_entry(body_reader or default_reader, diff_names or default_diff_names, main_tip or default_main_tip, str(t), j) for t, j in sorted(jobs.items())]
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
