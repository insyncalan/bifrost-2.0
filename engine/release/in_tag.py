"""W7-1: the release check (design Stage 5, step 4). Pure read of a git repo; returns only, writes no ledger and calls no GitHub.

check_tag(rows, tag, repo): rows = [{"ticket", "merge_sha"}] of rows in stage Merged.
A merge sha that is an ancestor of the tag (`git merge-base --is-ancestor`, exit 0) -> "released".
Exit 1 -> "not_in_tag" (the row stays Merged; ticket and sha are listed). Anything else, or a bad value -> "not_checked" with a reason.
done_check_failed: optional set of tickets whose merge done-check failed; one that is in the tag stays released and is listed in "notes".
The P0 fix ticket for such a row is opened by the engine, not by this check.
"events": one RELEASE_CHECK_PASSED event body per released ticket, in the same order as "released", carrying the tag as key 'tag'
({"type", "result": "pass", "tag"}); the caller sends it to the ledger with that ticket. The drift check and the shadow read the Released ticket's release from this key.
"""
import re
import subprocess

_SHA = re.compile(r"[0-9a-f]{40}")
_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]*")


def check_tag(rows, tag, repo, run=subprocess, done_check_failed=()):
    out = {"released": [], "not_in_tag": [], "not_checked": [], "notes": [], "events": []}
    tag_ok = isinstance(tag, str) and _TAG.fullmatch(tag) is not None
    for row in rows:
        ticket, sha = row.get("ticket"), row.get("merge_sha")
        if not tag_ok:
            out["not_checked"].append({"ticket": ticket, "reason": "tag name not valid"})
            continue
        if not (isinstance(sha, str) and _SHA.fullmatch(sha)):
            out["not_checked"].append({"ticket": ticket, "reason": "merge_sha is not 40 hex characters"})
            continue
        try:
            code = run.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, tag + "^{commit}"],
                           capture_output=True, text=True, timeout=60).returncode
        except (OSError, subprocess.SubprocessError) as e:
            out["not_checked"].append({"ticket": ticket, "reason": "git did not run: %s" % type(e).__name__})
            continue
        if code == 0:
            out["released"].append(ticket)
            out["events"].append({"type": "RELEASE_CHECK_PASSED", "result": "pass", "tag": tag})
            if ticket in done_check_failed:
                out["notes"].append({"ticket": ticket, "note": "merge done-check failed"})
        elif code == 1:
            out["not_in_tag"].append({"ticket": ticket, "merge_sha": sha})
        else:
            out["not_checked"].append({"ticket": ticket, "reason": "git exit %s: sha or tag not in the repo" % code})
    return out
