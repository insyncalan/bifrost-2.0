"""Row 2143: the live head source for row branches. PURE apart from the injected reader: reads the head sha of each branch `row-<ticket>` (the convention the pickup orders it under) and
hands it to the entry check. Read only: the one op is the Dum-E READ commit.get (Dum-E is the only GitHub caller; no gh call, no write op, no file or ledger write here).
reader(repo, branch) -> the Dum-E reply {status, detail}. A branch that does not exist, a reply that is not done, a raise, an empty reply or a sha that is not 40 lowercase hex is
"NOT CHECKED: ..." for THAT row only: never a guessed sha, never "no change". A ticket name that is not digits only is refused and nothing is sent for it."""
import re

READ_OPS = frozenset({"commit.get"})
NC = "NOT CHECKED: "
SHA = re.compile(r"[0-9a-f]{40}\Z")
TICKET = re.compile(r"[0-9]{1,9}\Z", re.ASCII)


def branch_of(ticket):
    return "row-%s" % ticket


def _row(ticket, sha, note):
    return {"ticket": str(ticket), "branch": branch_of(ticket), "sha": sha, "note": note}


NOT_FOUND = re.compile(r"HTTP (404\b|422 No commit found for SHA)")      # live read-only commit.get of a missing branch, 10-12: status 'failed', error 'HTTP 422 No commit found for SHA: row-1423'


def _error(res):
    d = res.get("detail") if isinstance(res, dict) else None
    e = d.get("error") if isinstance(d, dict) else None
    return e if isinstance(e, str) and e.strip() else None


def not_found_code(res):
    """'422' or '404' when the failed answer says the branch is not found, else None (rate limit, transport, any other text)."""
    e = _error(res)
    m = NOT_FOUND.match(e.strip()) if e and isinstance(res, dict) and res.get("status") == "failed" else None
    return m.group(1)[:3] if m else None


def _why(res):
    """the real reason of a failed read: the answer's own error text cut to 200 characters, or the plain words that it gave none."""
    e = _error(res)
    return " ".join(e.split())[:200] if e else "no reason in the answer"


def read_head(ticket, reader, repo):
    """-> {ticket, branch, sha, note}: sha is 40 hex and note None, or sha None and note the one NOT CHECKED line."""
    if not (isinstance(ticket, str) and TICKET.match(ticket)):
        return {"ticket": str(ticket)[:40], "branch": None, "sha": None, "note": NC + "ticket %r is not digits only, nothing was read" % str(ticket)[:40]}
    try:
        res = reader(repo, branch_of(ticket))
    except Exception as e:
        return _row(ticket, None, NC + "the read of %s raised %s" % (branch_of(ticket), type(e).__name__))
    if not isinstance(res, dict) or res.get("status") != "done":
        st = res.get("status") if isinstance(res, dict) else None
        code = not_found_code(res)
        if code:      # row 2311: Dum-E said the branch is not there (a live 422 'No commit found for SHA: row-N' or a 404), not a read that broke
            r = _row(ticket, None, NC + "no branch %s in %s (Dum-E answered %s)" % (branch_of(ticket), repo, code))
            r["missing"] = code
            return r
        return _row(ticket, None, NC + "Dum-E did not read %s (answer %r): %s" % (branch_of(ticket), st, _why(res)))
    d = res.get("detail")
    for k in ("ref", "branch"):      # Row 2156: a reply that names another branch than the one asked is not this row's head (a key the reply does not carry is not checked)
        if isinstance(d, dict) and k in d and d[k] != branch_of(ticket):
            return _row(ticket, None, NC + "Dum-E answered for %s %s, not %s" % (k, repr(d[k])[:40], branch_of(ticket)))
    sha = d.get("sha") if isinstance(d, dict) else None
    if not (isinstance(sha, str) and SHA.match(sha)):
        return _row(ticket, None, NC + "Dum-E answered for %s without a 40-hex sha" % branch_of(ticket))
    return _row(ticket, sha, None)


def read_heads(tickets, reader, repo):
    """-> {ticket: read_head row}, one read per row; a failing row never touches the others."""
    out = {}
    for t in tickets:
        r = read_head(t, reader, repo)
        out[r["ticket"] if r["branch"] is None else str(t)] = r
    return out


def entry_for_stage2(ticket, reader, repo, facts_of, check):
    """The hand-off: the head from the source goes to the entry check as the `head` of the facts. facts_of(ticket, head) -> the facts dict; check = entry_check.entry_check.
    -> the entry result (with the head), or {"result": "not checked", "note": ...} when the head was not read: the check is not run on an invented head."""
    h = read_head(str(ticket), reader, repo)
    if h["sha"] is None:
        return {"result": "not checked", "ticket": str(ticket), "note": h["note"]}
    return check(facts_of(str(ticket), h["sha"]))


def dume_reader(client, requester="head_source", key_of=None):
    """reader over a Dum-E client with dume_client.send's signature: commit.get of the branch, a fresh key each call (a read must not come from an old answer)."""
    import time
    n = [0]

    def read(repo, branch):
        n[0] += 1
        key = key_of(branch) if key_of else "%s:rd:%s:%d:%d" % (requester, branch, time.time_ns() // 1000, n[0])
        return client("commit.get", repo, branch, {"ref": branch}, requester, key, wait=90)
    return read


def as_head_reader(runner, repo):
    """adapter for the injected head_reader(ticket, row) of build_results (row 2128, branch_head): runner = reader(repo, branch) (e.g. dume_reader(client)).
    -> head_reader returning the 40-hex head of row-<ticket>, or None = NOT CHECKED there (build_results turns None, a raise or a non-40-hex into Cannot). Row 2156: a row whose `branch` fact is not exactly row-<ticket> is NOT CHECKED (None) and the reader is NOT called."""
    def head_reader(ticket, row=None):
        if isinstance(row, dict) and row.get("branch") is not None and row["branch"] != branch_of(ticket):
            return None
        return read_head(str(ticket), runner, repo)["sha"]
    return head_reader
