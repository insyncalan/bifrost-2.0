"""qa_feed (row 1904, follow-up to rows 1891 and 1889): the facts of the QA tick for `need`, `read` and `by_eye`, made from the ledger row, the git diff of the head and the PR facts file of
tools/gh_facts_collect.py, instead of taken from the hand-made --facts file. PURE except the two injected readers (numstat, load): no clock, no network, no ledger, no write.

feed_all(rows, tickets, facts, gh_dir, numstat, load, merge_base) -> (facts', not_checked, refused, notes)
  rows: {ticket: KV row}; tickets: {ticket: {...}} at engine stage 3; facts: {ticket: {start, named, reads, order, apply}} (the --facts file, not changed);
  numstat(repo, base, head) -> the text of `git diff --numstat --no-renames <base>...<head>` in repo (raises on any failure); load(path) -> the parsed json file (raises on any failure).
  facts' = a copy; per ticket either `reads`, `order` and `apply` made as below or those three steps REMOVED (a need that cannot be made, a facts file that cannot be used: never a guess).
  not_checked: ["NOT CHECKED: ..."] (exit 2); refused: ["<ticket>: REFUSED: ..."] (exit 1); notes: [text] (reported, no exit code).
Per ticket:
  1. need: the declared Size and Risk of `named.body` (the `## Five items` section, exactly one of each, risk without case) go through qa.required with the size and paths of the git diff of <merge-base of origin/main and head>...head
     in start.repo (qa.computed); qa_results.need_with_extras widens it by the scope lines of the head; the facts file's own `need` can only RAISE read or by_eye, never lower one. test_honesty, scope and ci stay True.
  2. when read or by_eye is needed: only the file `<gh_dir>/<ticket>-<head8>.json` (head8 of the row's gh_state.head_sha), whose inner object has head_sha == the row head and pr == the row's pr as text.
  3. by_eye: byeye.oks_of(ticket, inner, owner=the row's owner); a REFUSED or NOT CHECKED note is reported; an owner that is not readable is NOT CHECKED (never a pass).
  4. reads step facts {head, need, reads: read_tick.qa_reads_of(row), oks, author: the PR author, None when 'not checked'}; qa_reads.drive_reads makes the lines; they REPLACE every read and by_eye line of the `order`
     and `apply` lines (a hand-made one is dropped with one note per check); every other line is kept as it is.
LIMIT: that a fresh reader looked at widths 1400 and 900 is the reader's word (byeye.py), not checked here."""
import os
import re

from . import byeye, qa, qa_reads, qa_results, read_tick, ready

SHA = re.compile(r"[0-9a-f]{40}\Z")
NC = "NOT CHECKED: ticket %s: "
RISK = {r.lower(): r for r in qa.RISKS}
CHECKS = ("read", "by_eye")


class Cannot(Exception):
    """The need or the facts of one ticket cannot be made: the text is the reason."""


def _hex40(x):
    return isinstance(x, str) and SHA.match(x) is not None


def parse_numstat(text):
    """PURE. -> (changed lines = added plus deleted, [paths]) of `git diff --numstat --no-renames`: a binary file ('-' '-') counts 0 lines and keeps its path. Both forms: NUL-separated (`-z`, what tools/qa_tick.py asks for: a path is never quoted) and one record per line; a path git has QUOTED (starts with a double quote: a non-ASCII name without -z, 'web/caf\\303\\251.html') is NOT readable, never a path that matches nothing."""
    lines, paths = 0, []
    nul = "\0" in text                                                         # -z never quotes: a leading double quote is then part of the real name
    for ln in (text.split("\0") if nul else text.splitlines()):
        if not ln.strip():
            continue
        p = ln.split("\t", 2)
        if len(p) != 3 or not p[2] or (p[2].startswith('"') and not nul):
            raise ValueError("a numstat line is not readable")
        if (p[0], p[1]) != ("-", "-"):
            if not (p[0].isascii() and p[0].isdigit() and p[1].isascii() and p[1].isdigit()):
                raise ValueError("a numstat line is not readable")
            lines += int(p[0]) + int(p[1])
        paths.append(p[2])
    return lines, paths


def declared_of(body):
    """PURE. -> {'size', 'risk'} from the `## Five items` section of the ticket body: exactly one Size from qa.SIZES and one Risk from qa.RISKS (risk matched without case). Raises Cannot."""
    if not isinstance(body, str):
        raise Cannot("no named.body")
    sec = ready.section_lines(body)
    f = {"size": [], "risk": []}
    for ln in sec or []:
        m = ready.FIELD.match(ln)
        if m and m.group(1).lower() in f:
            f[m.group(1).lower()].append(m.group(2).strip(" *_"))
    if len(f["size"]) != 1 or len(f["risk"]) != 1 or f["size"][0] not in qa.SIZES or f["risk"][0].lower() not in RISK:
        raise Cannot("the body does not declare exactly one Size and one Risk from the lists")
    return {"size": f["size"][0], "risk": RISK[f["risk"][0].lower()]}


def _step(f, name):
    s = f.get(name)
    return s if isinstance(s, dict) else None


def need_of(ticket, row, f, numstat, merge_base=None):
    """PURE but for numstat and merge_base. -> (need dict, head). Raises Cannot. The base of the diff is NEVER read from the facts file (row 1904, Romanoff 02-12 13:38): merge_base(repo, head) gives `git merge-base origin/main <head>` in start.repo, no answer = Cannot."""
    gs = row.get("gh_state") if isinstance(row, dict) else None
    head = gs.get("head_sha") if isinstance(gs, dict) else None
    if not _hex40(head):
        raise Cannot("the row's head is not a full sha")
    start, named = _step(f, "start"), _step(f, "named")
    declared = declared_of(named.get("body") if named else None)
    repo = (start or {}).get("repo")
    if not isinstance(repo, str) or not repo.strip():
        raise Cannot("no start.repo")
    if start.get("head") != head:
        raise Cannot("start.head is not the row's head")
    for s in ("order", "apply"):
        st = _step(f, s)
        if st is not None and st.get("head") != head:
            raise Cannot("%s names another head" % s)
    if not callable(merge_base):
        raise Cannot("no merge-base reader")
    try:
        base = merge_base(repo, head)
    except Exception as e:
        raise Cannot("no merge-base of origin/main and the head (%s)" % type(e).__name__)
    if not _hex40(base):
        raise Cannot("no merge-base of origin/main and the head")
    try:
        text = numstat(repo, base, head)
        lines, paths = parse_numstat(text)
        if not paths:
            raise Cannot("empty diff")
        made = qa.required(declared, qa.computed(lines, paths))
        if any(ln.startswith("-\t-\t") for ln in (text.split("\0") if "\0" in text else text.splitlines())):      # a binary file ('-' '-') counts 0 lines but is a change that needs the read
            made["read"] = True
    except Cannot:
        raise
    except Exception as e:
        raise Cannot("the git diff was not read (%s)" % type(e).__name__)
    scope = [x for s in ("order", "apply") if _step(f, s) for x in (f[s].get("lines") if isinstance(f[s].get("lines"), list) else []) if isinstance(x, dict) and x.get("head") == head]
    need = qa_results.need_with_extras(made, scope)
    for c in CHECKS:                                   # the facts file can raise a check and never lower one
        if any(isinstance(_step(f, s), dict) and isinstance(f[s].get("need"), dict) and f[s]["need"].get(c) is True for s in ("reads", "order", "apply")):
            need[c] = True
    return need, head


def inner_of(ticket, row, head, gh_dir, load):
    """-> the inner facts object of <gh_dir>/<ticket>-<head8>.json for the row's head and PR. Raises Cannot."""
    pr = row.get("pr") if isinstance(row, dict) else None
    why = "no readable facts file for PR %s head %s" % (pr, head[:8])
    if not (str(ticket).isascii() and str(ticket).isdigit()) or pr in (None, "") or isinstance(pr, bool):
        raise Cannot(why)
    try:
        d = load(os.path.join(gh_dir, "%s-%s.json" % (ticket, head[:8])))
    except Exception:
        raise Cannot(why)
    inner = d.get(str(ticket)) if isinstance(d, dict) else None
    if not isinstance(inner, dict) or inner.get("head_sha") != head or str(inner.get("pr")) != str(pr):
        raise Cannot(why)
    return inner


def _replace(lines, mine, dropped):
    """-> the lines with every read and by_eye line replaced by `mine`; `dropped` collects the checks of a hand-made line that was dropped."""
    out = []
    for x in lines:
        if isinstance(x, dict) and x.get("check") in CHECKS:
            dropped.add(x["check"])
        else:
            out.append(x)
    return out + [dict(m) for m in mine]


def feed_one(ticket, row, f, gh_dir, numstat, load, merge_base=None):
    """-> (facts of the ticket or None, not_checked, refused, notes)."""
    t = str(ticket)
    if not isinstance(f, dict):
        return f, [], [], []
    try:
        need, head = need_of(t, row, f, numstat, merge_base)
    except Cannot as e:
        return _without(f), [(NC % t) + "need not made: " + str(e)], [], []
    nc, refused, notes = [], [], []
    oks, author, inner = [], None, None
    if need["read"] or need["by_eye"]:
        try:
            inner = inner_of(t, row, head, gh_dir, load)
        except Cannot as e:
            return _without(f), [(NC % t) + str(e)], [], []
        a = inner.get("pr_author")
        author = a if isinstance(a, str) and a.strip() and a != "not checked" else None
    if need["by_eye"]:
        oks, ns = byeye.oks_of(t, inner, owner=row.get("owner"))
        for n in ns:
            if "REFUSED" in n:
                refused.append(n)
            elif "NOT CHECKED" in n:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, n.split("NOT CHECKED: ", 1)[1]))
            else:
                notes.append(n)
    reads = {"head": head, "need": dict(need), "reads": read_tick.qa_reads_of(row), "oks": oks, "author": author}
    mine = qa_reads.drive_reads([t], lambda _: reads)["items"][0]["lines"]
    new = dict(f, reads=reads)
    dropped = set()
    for s in ("order", "apply"):
        st = _step(f, s)
        if st is not None:
            new[s] = dict(st, need=dict(need), lines=_replace(st.get("lines") if isinstance(st.get("lines"), list) else [], mine, dropped))
    notes += ["ticket %s: %s line of the facts file dropped: made from the PR comment or the read record only" % (t, c) for c in CHECKS if c in dropped]
    return new, nc, refused, notes


def _without(f):
    return {k: v for k, v in f.items() if k not in ("reads", "order", "apply")}


def feed_all(rows, tickets, facts, gh_dir, numstat, load, merge_base=None):
    out, nc, refused, notes = dict(facts), [], [], []
    for t in sorted(tickets, key=lambda x: (len(str(x)), str(x))):
        if not isinstance(facts.get(t), dict):
            continue
        f, n, r, no = feed_one(t, rows[t], facts[t], gh_dir, numstat, load, merge_base)
        out[t] = f
        nc += n
        refused += r
        notes += no
    return out, nc, refused, notes
