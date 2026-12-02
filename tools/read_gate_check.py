#!/usr/bin/env python3
"""read_gate_check --repo OWNER/NAME --pr N: exit 0 only when live_gates finds a READ APPROVE by a non-author on the EXACT head of the PR (row 1978, V1 gap P-read-gate-ci).
READ ONLY: two GET calls to the GitHub REST API with the token in GITHUB_TOKEN (the PR, then its issue comments, page by page); it writes nothing and prints no token.
The facts go to live_gates.open_gates unchanged: the PR author is the 'Built by:' line of the PR body (gh_facts, as the live-gates writer reads it), the same name is the row owner (the KV row is not read here: a READ by the row's lead who is not the builder counts, NOT CHECKED here),
and only the `read` gate is looked at; a gate that has no evidence is never a pass.
Exit 0 = READ gate pass (one line, 'READ GATE PASS: head <sha>: ...'). Exit 1 = no counted READ APPROVE on the head (one line, 'READ GATE FAIL: head <sha>: ...'): no READ, a stale head, the author's own READ, a relay login without a named reader, a CHANGES after the APPROVE, a retraction.
Exit 2 = the facts could not be read (HTTP or rate-limit error, bad JSON, missing head or token, no 'Built by' line, bad arguments): one line 'NOT CHECKED: ...'; never a pass."""
import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import gh_facts, live_gates  # noqa: E402

API = "https://api.github.com"
PER_PAGE, MAX_PAGES, TIMEOUT = 100, 30, 30
_REPO = re.compile(r"\A(?!\.{1,2}/)[A-Za-z0-9_.-]+/(?!\.{1,2}\Z)[A-Za-z0-9_.-]+\Z")      # OWNER/NAME, no segment is "." or ".." (the value goes into an API path)
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")


class ReadError(Exception):
    """The facts could not be read: the caller prints NOT CHECKED and exits 2."""


def http_fetcher(token, opener=urllib.request.urlopen):
    """-> fetch(path): the parsed JSON of GET API+path with the bearer token; any failure raises ReadError (the text never holds the token)."""
    def fetch(path):
        req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bifrost-read-gate-check"})
        try:
            with opener(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                e.close()
            finally:
                raise ReadError("GitHub answered HTTP %s for %s" % (e.code, path.split("?")[0])) from None
        except (urllib.error.URLError, OSError, ValueError, RuntimeError, MemoryError, http.client.HTTPException) as e:      # URLError, timeouts, bad JSON or bad bytes, anything else the opener or the parser raises
            raise ReadError("%s for %s" % (type(e).__name__, path.split("?")[0])) from None
    return fetch


def comments_of(fetch, repo, pr):
    items = []
    for page in range(1, MAX_PAGES + 1):
        got = fetch("/repos/%s/issues/%d/comments?per_page=%d&page=%d" % (repo, pr, PER_PAGE, page))
        if not isinstance(got, list):
            raise ReadError("the comments of PR %d are not a list" % pr)
        if any(not isinstance(c, dict) for c in got):
            raise ReadError("a comment of PR %d is not an object" % pr)
        items.extend(got)
        if len(got) < PER_PAGE:
            return items
    raise ReadError("PR %d has more than %d comments: not all read" % (pr, PER_PAGE * MAX_PAGES))


def check(repo, pr, fetch, now):
    """-> (exit code, one line)."""
    try:
        p = fetch("/repos/%s/pulls/%d" % (repo, pr))
        if not isinstance(p, dict):
            raise ReadError("the PR is not an object")
        head = (p.get("head") or {}).get("sha") if isinstance(p.get("head"), dict) else None
        if not isinstance(head, str) or not _SHA40.match(head):
            raise ReadError("the PR head sha is not 40 lowercase hex characters")
        body = p.get("body")
        if not isinstance(body, str):
            raise ReadError("the PR body is not text: no Built by line to read")
        author, why = gh_facts._built_by_author({"body_head": body, "body_len": len(body)})
        if author is None:
            raise ReadError(why)
        reads = comments_of(fetch, repo, pr)
    except ReadError as e:
        return 2, "NOT CHECKED: %s" % e
    except (urllib.error.URLError, OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, MemoryError, http.client.HTTPException) as e:      # a fetch that raised its own error: only the kind is printed, never its text
        return 2, "NOT CHECKED: the PR facts could not be read (%s)" % type(e).__name__
    row = {"pr": pr, "owner": author, "stage": 3}
    facts = {"pr": pr, "head_sha": head, "merge_state": "UNKNOWN", "checks": {"runs": [], "statuses": []}, "reads": reads, "pr_author": author, "repo": repo}
    g = live_gates.open_gates(row, facts, now)
    val, basis = g.get("gates", {}).get("read"), g.get("basis", {}).get("read", "")
    if val == "pass":
        return 0, "READ GATE PASS: head %s: %s (row owner not checked)" % (head, basis)
    return 1, "READ GATE FAIL: head %s: %s (row owner not checked)" % (head, basis if basis.startswith("not checked") or val != live_gates.NC else "not checked: " + basis)


def main(argv=None, env=None, fetch=None, out=print, now=None):
    env = os.environ if env is None else env

    class Bad(Exception):
        pass

    class P(argparse.ArgumentParser):
        def error(self, message):
            raise Bad(message)
    ap = P(description=__doc__.split("\n")[0], add_help=False)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True)
    try:
        a = ap.parse_args(argv)
        if not _REPO.match(a.repo) or a.repo.count("/") != 1:
            raise Bad("--repo must be OWNER/NAME")
        if not re.fullmatch(r"[0-9]{1,9}", a.pr) or int(a.pr) < 1:
            raise Bad("--pr must be a positive whole number")
    except Bad as e:
        out("NOT CHECKED: bad arguments: %s" % e)
        return 2
    if fetch is None:
        token = env.get("GITHUB_TOKEN")
        if not isinstance(token, str) or not token.strip():
            out("NOT CHECKED: GITHUB_TOKEN is not set: the PR cannot be read")
            return 2
        fetch = http_fetcher(token.strip())
    elif not str(env.get("GITHUB_TOKEN", "")).strip():
        out("NOT CHECKED: GITHUB_TOKEN is not set: the PR cannot be read")
        return 2
    rc, line = check(a.repo, int(a.pr), fetch, time.time() if now is None else now)
    out(line)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
