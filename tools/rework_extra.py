"""rework_extra (row 1982, part b): the PROOFS reader for the --extra file of tools/rework_prs.py. Pure parser plus one small function; no I/O of its own.

The fixer writes three lines in the fix PR body, one per name: `honesty: <40-hex>`, `named_tests: <40-hex>`, `affected_tests: <40-hex>` (leading spaces and a `- ` bullet are allowed, the names are case-sensitive, the sha is lowercase).
parse_proofs takes the sha as written; engine/bifrost/rework.py (PROOFS) judges whether it is the fixed head. Here a sha that is not the fixed head is NOT CHECKED, as is a missing line, a malformed sha or a name written twice with two shas: never an empty or partial dict.
proofs_entry reads the stored PR body through an INJECTED reader (the dume stored layout {body, head_sha, ...}), so this module makes no call to GitHub and starts no process. The default reader is a stub: dume refuses the bifrost repo on this box.
NOT here (part a): the files (pr_files, fix_files), the atomic write of the out file and the summary line. LIMIT: not run against a live dume (NOT CHECKED)."""
import re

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
    for n in NAMES:
        if found[n] != fixed_head:
            raise NotChecked("%s: the sha is not the fixed head" % n)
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
        if stored.get("head_sha") != fixed_head:
            raise NotChecked("stale body: the stored head is not the fixed head")
        return {"ticket": ticket, "proofs": parse_proofs(stored["body"], fixed_head)}
    except NotChecked as e:
        return {"ticket": ticket, "not_checked": [str(e)]}
    except Exception as e:
        return {"ticket": ticket, "not_checked": ["the PR body could not be read: %s" % type(e).__name__]}
