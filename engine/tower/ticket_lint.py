#!/usr/bin/env python3
"""ticket_lint.py: report-only Stage 0 lint of a clark-plan ticket (rules L1..L8, plus L9..L11 DoD rules).

Usage: ticket_lint.py <issue> [--repo insyncalan/clark-plan] [--file body.md]
                      [--words NEW-WORDS.md] [--no-comments]
       ticket_lint.py --all-open [--repo ...]      (open issues labelled v1.3)
Reads the Dum-E store (op issue.get), no gh call (D7 22-11); a missing read = NOT_CHECKED, exit 3. Never edits GitHub. Exit 0 only if every rule passes.
Spec: comms/analysis/20-11/playbook/stage0-ticket-template-and-lint-rules.md (B)
"""
import argparse, hashlib, json, os, re, subprocess, sys

DEFAULT_REPO = "insyncalan/clark-plan"
WORDS_CANDIDATES = [
    "/Users/alanmahon/dev.env/clark/comms/NEW-WORDS.md",
    "/home/creaite/dev.env/clark/comms/NEW-WORDS.md",
    "NEW-WORDS.md",
]
RULES = ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "L9", "L10", "L11"]
# template point numbers (stage0 spec A): 2 points, 3 words, 5 source, 6 guarded, 7 questions, 8 review
RULE_POINT = {"L1": 2, "L2": 2, "L3": 2, "L4": 3, "L5": 5, "L6": 6, "L7": 7, "L8": 8, "L9": 2, "L10": 2, "L11": 2}

# section keys and the words that identify their heading
SECTION_KEYS = [
    ("points", ("numbered points", "acceptance points")),
    ("dod", ("definition of done",)),
    ("words", ("words",)),
    ("scope", ("scope",)),
    ("source", ("source of truth",)),
    ("guarded", ("guarded",)),
    ("questions", ("open questions",)),
    ("review", ("review",)),
    ("ready", ("ready",)),
    ("ask", ("ask",)),
]
BANNED = re.compile(r"(?i)(\btbd\b|\babout\b|\bsimilar\b|~|\bto be named\b|proposal)")


# D7 (22-11, Alan: only Dum-E reads GitHub): the issue text comes from the ISSUEBODY store (Dum-E op issue.get); no gh call in this file.
sys.path.insert(0, os.path.expanduser("~/wo")); import d7_reads as D7
BY = os.environ.get("TICKET_LINT_BY", "ticket_lint")
_memo = {}


def gh_lines(args):
    """tripwire (D7 22-11): the direct GitHub read is gone; a caller or test that still reaches for it gets an error, never a silent read"""
    raise RuntimeError("NOT_CHECKED: direct GitHub reads were removed (D7); use the Dum-E store (op issue.get)")


def _doc(repo, num):
    k = (repo, int(num))
    if k not in _memo: _memo[k] = D7.issue_text(repo, int(num), BY)
    return _memo[k]


def fetch_issue(repo, num):
    t, b, _ = _doc(repo, num)
    return t, b


def fetch_comments(repo, num):
    return list(_doc(repo, num)[2])


def fetch_open_v13(repo):
    """D7b 22-11: open issues labelled v1.3 = Dum-E op issue.list (labels v1.3, state open), each one's text from the stored issue.get document. Every pending read is queued in one pass, then ONE NotChecked (exit 3)."""
    import d7b_reads as R
    rows = R.issue_list(repo, ["v1.3"], "open", BY)
    def one(i):
        t, b, _ = _doc(repo, i["number"])
        return {"number": i["number"], "title": t or i.get("title") or "", "body": b}
    return R.gather(rows, one)


def heading_key(line):
    """Return section key if the line is a heading of a known section, else None."""
    s = line.strip()
    m = re.match(r"^(#{1,6}\s*|\*\*|__)?\s*(\d+[.)]\s*)?\**_*([A-Za-z][A-Za-z /-]{1,40}?)\**_*\s*[:?]?\**\s*(?:[:(].*)?$", s)
    if not m:
        return None
    if not (m.group(1) or m.group(2)):
        # a bare line only counts if it is upper-case (e.g. "WORDS") or numbered
        if not re.match(r"^[A-Z /-]{3,40}[:?]?$", s):
            return None
    title = m.group(3).strip().lower()
    for key, names in SECTION_KEYS:
        for n in names:
            if title.startswith(n):
                return key
    return None


def split_sections(body):
    """Return (dict key->text incl. heading, ordered list of (key, text))."""
    lines = body.replace("\r\n", "\n").split("\n")
    order, cur, buf = [], None, []
    for ln in lines:
        # inline form: "**Source of truth:** text"
        k = heading_key(ln)
        if k is None:
            m = re.match(r"^\s*\**\s*(source of truth|guarded[^:]*|scope in|scope out)\s*\**\s*:\s*\**\s*(.*)$", ln, re.I)
            if m:
                name = m.group(1).lower()
                k = "source" if name.startswith("source") else "guarded" if name.startswith("guarded") else "scope"
        if k is not None:
            if cur is not None:
                order.append((cur, "\n".join(buf)))
            cur, buf = k, [ln]
        else:
            buf.append(ln)
    if cur is not None:
        order.append((cur, "\n".join(buf)))
    secs = {}
    for k, t in order:
        secs[k] = secs.get(k, "") + ("\n" if k in secs else "") + t
    return secs, order


def parse_points(text):
    """Return list of (n, cells, raw line, header cells or None)."""
    pts, header = [], None
    for ln in text.split("\n"):
        s = ln.strip()
        if s.startswith("|") and re.search(r"(?i)\bAP\b", s) and not re.search(r"AP\s*\**\s*\d", s):
            header = [c.strip().lower() for c in s.strip("|").split("|")]
            continue
        m = re.match(r"^\|?\s*[*`_]*AP\s*(\d+)[*`_]*\s*[|:]", s)
        if m:
            cells = [c.strip() for c in s.strip().strip("|").split("|")]
            pts.append((int(m.group(1)), cells, s, header))
    return pts


def norm(text):
    return "\n".join(l.rstrip() for l in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip("\n")


def points_hash(secs):
    """sha1 of sections 2 + 3 (points then words) + the DoD section when present, LF, trailing spaces stripped."""
    txt = norm(secs.get("points", "")) + "\n" + norm(secs.get("words", ""))
    if secs.get("dod") is not None:  # change 1: DoD lines are points; any edit voids REVIEW APPROVE (old tickets without DoD hash as before)
        txt += "\n" + norm(secs["dod"])
    return hashlib.sha1(txt.encode("utf-8")).hexdigest()


def load_words(path):
    cands = [path] if path else WORDS_CANDIDATES
    for p in cands:
        if p and os.path.isfile(p):
            return open(p, encoding="utf-8", errors="replace").read()
    return None


def value_cell(cells, header):
    if header:
        for i, h in enumerate(header):
            if "value" in h:
                return i
    return 2 if len(cells) > 2 else len(cells) - 1


# ---- DoD rules L9..L11 (change 1; report-only) ----
DOD_LINE = re.compile(r"^\|?\s*[*`_]*DoD[- ]?(\d+)[*`_]*\s*\|(.*)$", re.I)
NOT_CHECKABLE = re.compile(r"(?i)\bNOT CHECKABLE HERE\b")
TEST_REF = re.compile(r"[\w./-]+\.\w+::\w+")
BY_EYE = re.compile(r"(?i)\bBY EYE\b")
EYE_REF = re.compile(r"(?i)mockups/\S+|\.(png|jpe?g|gif|html)\b|https?://\S+|\bscreenshot\b")
VAGUE = re.compile(r"(?i)\b(looks? (right|good|ok|fine)|works?|working|fine|ok|okay|correct|good|tests? pass(es)?|as expected|done)\b")


def parse_dod(text):
    """Return list of (n, fact, check) from DoD-n | fact | check lines."""
    out = []
    for ln in text.split("\n"):
        m = DOD_LINE.match(ln.strip())
        if m:
            cells = [c.strip() for c in m.group(2).strip().strip("|").split("|")]
            out.append((int(m.group(1)), cells[0] if cells else "", cells[1] if len(cells) > 1 else ""))
    return out


def check_problem(check):
    """None if the check is named, else the reason it fails."""
    c = check.strip(" -`")
    if not c:
        return "no check"
    if NOT_CHECKABLE.search(c):
        return None
    if TEST_REF.search(c):
        return None
    if BY_EYE.search(c):
        return None if EYE_REF.search(c) else "BY EYE without a mock-up or screenshot ref"
    if VAGUE.search(c):
        return "vague check (%s)" % VAGUE.search(c).group(0)
    return "check is not a test file::def, BY EYE + ref, or NOT CHECKABLE HERE"


def is_light(body):
    return re.search(r"(?i)\blight form\b", body) is not None


def lint_dod(body, secs, pts):
    res = []
    dsec = secs.get("dod")
    dod = parse_dod(dsec) if dsec is not None else []
    # L9: every point has a DoD line
    if dsec is None:
        res.append(("L9", False, "no DEFINITION OF DONE section"))
    else:
        have = [d[0] for d in dod]
        want = [p[0] for p in pts]
        miss = [n for n in want if n not in have]
        extra = [n for n in have if n not in want]
        dup = sorted(set(n for n in have if have.count(n) > 1))
        msgs = []
        if not want:
            msgs.append("no AP points to map")
        if miss:
            msgs.append("no DoD line for " + ",".join("AP%d" % n for n in miss))
        if extra:
            msgs.append("DoD without point " + ",".join("DoD-%d" % n for n in extra))
        if dup:
            msgs.append("duplicate " + ",".join("DoD-%d" % n for n in dup))
        res.append(("L9", not msgs, "; ".join(msgs) if msgs else "every AP has one DoD line"))
    # L10: every DoD line has a named, non-vague check
    if not dod:
        res.append(("L10", False, "no DoD lines to check"))
    else:
        bad = []
        for n, fact, chk in dod:
            pr = check_problem(chk)
            if not fact.strip(" -`"):
                pr = pr or "empty fact"
            if pr:
                bad.append("DoD-%d %s" % (n, pr))
        res.append(("L10", not bad, "; ".join(bad) if bad else "all %d checks named" % len(dod)))
    # L11: light form, only when declared
    if not is_light(body):
        res.append(("L11", True, "full form (no light-form claim)"))
    else:
        probs = []
        if len(pts) > 3:
            probs.append("%d points (max 3)" % len(pts))
        scope = secs.get("scope", "")
        files = set(re.findall(r"[\w./-]+\.(?:css|jsx?|tsx?|py|html|md|json|yml|sh)\b", scope))
        if len(files) != 1:
            probs.append("%d files in SCOPE (need exactly 1)" % len(files))
        wsec = secs.get("words")
        if wsec is not None and re.search(r"\"[^\"\n]+\"|\u201c[^\u201d\n]+\u201d", wsec):
            probs.append("WORDS has strings (light form is no wording change)")
        res.append(("L11", not probs, "; ".join(probs) if probs else "light form valid: <=3 points, one file, no wording"))
    return res


def lint(body, comments=(), words_text=None, ticket=None):
    """Return list of (rule, ok, message)."""
    secs, _ = split_sections(body)
    res = []
    pts = parse_points(secs.get("points", ""))

    # L1
    if "points" not in secs:
        res.append(("L1", False, "no NUMBERED POINTS section"))
    else:
        nums = [p[0] for p in pts]
        exp = list(range(1, len(nums) + 1))
        if not nums:
            res.append(("L1", False, "section exists but no AP1..APn lines"))
        elif nums != exp:
            res.append(("L1", False, "points are %s, expected %s (gap, duplicate or order)" %
                        (",".join("AP%d" % n for n in nums), "AP1..AP%d" % len(nums))))
        else:
            res.append(("L1", True, "AP1..AP%d, no gaps" % len(nums)))

    # L2
    bad = []
    for n, cells, raw, header in pts:
        vi = value_cell(cells, header)
        v = cells[vi] if vi < len(cells) else ""
        empties = [i for i, c in enumerate(cells[1:], 1) if not c.strip(" -`")]
        issue = None
        if not v.strip(" -`"):
            issue = "empty value"
        elif BANNED.search(v):
            issue = "vague value (%s)" % BANNED.search(v).group(0)
        elif empties and not re.search(r"(?i)no layout", raw):
            issue = "empty cell %d" % (empties[0] + 1)
        elif not re.search(r"(?i)no layout", raw) and not re.search(
                r"\d|#[0-9a-f]{3,8}\b|var\(--|[\"“”']|--[a-z]", v, re.I):
            issue = "no unit, token or quoted word in the value"
        if issue:
            bad.append("AP%d %s" % (n, issue))
    res.append(("L2", not bad and bool(pts), "; ".join(bad) if bad else
                ("every point has a concrete value" if pts else "no points to check")))

    # L3
    bad = []
    for n, cells, raw, header in pts:
        if re.search(r"(?i)no layout", raw):
            continue
        miss = [w for w in ("1400", "900") if not re.search(r"\b%s\b" % w, raw)]
        if miss:
            bad.append("AP%d lacks %s" % (n, "+".join(miss)))
    res.append(("L3", not bad and bool(pts), "; ".join(bad) if bad else
                ("every point names 1400 and 900 or no layout" if pts else "no points to check")))

    # L4
    wsec = secs.get("words")
    if wsec is None:
        res.append(("L4", False, "no WORDS section"))
    else:
        quoted = []
        for m in re.finditer(r"\"([^\"\n]+)\"|\u201c([^\u201d\n]+)\u201d", wsec):
            q = m.group(1) or m.group(2)
            if not q.strip() or q.strip().upper() == "NEEDS JARVIS":
                continue
            # a string is marked only by NEEDS JARVIS right after it (before ; , newline or the next quote)
            tail = re.split(r"[;\n\"\u201c]", wsec[m.end():], maxsplit=1)[0]
            quoted.append((q, "NEEDS JARVIS" in tail.upper()))
        if words_text is None:
            res.append(("L4", False, "NEW-WORDS.md not found, cannot check %d strings" % len(quoted)))
        else:
            wl = words_text.lower()
            bad = ['"%s"' % q[:40] for q, marked in quoted if not marked and q.lower() not in wl]
            res.append(("L4", not bad, ("not in NEW-WORDS.md and not NEEDS JARVIS: " + ", ".join(bad)) if bad
                        else "%d quoted strings ok" % len(quoted)))

    # L5
    ssec = secs.get("source")
    if ssec is None:
        res.append(("L5", False, "no SOURCE OF TRUTH section"))
    else:
        has_ref = re.search(r"[\w./-]+\.\w+:\d+", ssec) or re.search(r"issuecomment-\d+|comment[ #]+\d{5,}", ssec, re.I)
        probs = []
        if not has_ref:
            probs.append("no file:line or comment id")
        if re.search(r"mockups-wip", ssec):
            probs.append("cites design/mockups-wip (never counts)")
        if re.search(r"\bFINAL\b", ssec) and not re.search(r"https?://\S*(issuecomment|#issue)\S*|issuecomment-\d+", ssec):
            probs.append("FINAL without an acceptance comment link")
        res.append(("L5", not probs, "; ".join(probs) if probs else "source cites file:line or comment id"))

    # L6
    gsec = secs.get("guarded")
    if gsec is None:
        res.append(("L6", False, "no GUARDED/ASK flag"))
    else:
        m = re.search(r"(?i)\b(yes|no)\b", re.sub(r"(?i)guarded[^:?]*[:?]?", "", gsec, count=1))
        if not m:
            res.append(("L6", False, "flag present but no yes/no"))
        elif m.group(1).lower() == "yes":
            ok = re.search(r"(?i)\bmutation\b", gsec) and re.search(r"(?i)\b(one|1|two|2)\b.*\bread|\bread.*\b(one|1|two|2)\b", gsec)
            res.append(("L6", bool(ok), "yes: reads owed (one or two) + mutation listed as owed" if ok
                        else "yes but number of reads owed (one or two) and mutation not listed"))
        else:
            res.append(("L6", True, "no"))

    # L7
    qsec = secs.get("questions")
    if qsec is None:
        res.append(("L7", False, "no OPEN QUESTIONS section (write none)"))
    else:
        items = []
        for ln in qsec.split("\n")[1:]:
            t = ln.strip()
            if not t or re.match(r"^[(\[]?\s*(none|n/a|-)\s*[)\]]?\.?$", t, re.I) or t.startswith("<!--"):
                continue
            items.append(t)
        bad = []
        for t in items:
            if re.search(r"(?i)\bowner\b\s*[:=]\s*\S|@\w+", t) is None:
                bad.append("no owner: " + t[:50])
            elif not re.search(r"(?i)https?://\S+|ruling|answered", t):
                bad.append("open (no ruling link): " + t[:50])
        res.append(("L7", not bad, "; ".join(bad) if bad else
                    ("no open questions" if not items else "all %d answered with owner and ruling" % len(items))))

    # L8
    h = points_hash(secs)
    texts = [body] + list(comments)
    found = []
    for t in texts:
        found += re.findall(r"REVIEW APPROVE\s+\S+\s+v([0-9a-fA-F]{6,40})", t)
    if not found:
        res.append(("L8", False, "no REVIEW APPROVE line (hash now v%s)" % h[:8]))
    else:
        last = found[-1].lower()
        ok = h.startswith(last)
        res.append(("L8", ok, "approval v%s matches sections 2+3 and DoD" % last if ok else
                    "approval v%s but sections 2+3+DoD hash to v%s (edited since)" % (last, h[:8])))
    res += lint_dod(body, secs, pts)
    return res


LEGACY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "legacy-tickets.txt")


def load_legacy(path=None):
    """Old-ticket rule: issue numbers listed in legacy-tickets.txt (open at Stage 1-8 when the list was cut) are grandfathered."""
    try:
        return {int(l.split()[0]) for l in open(path or LEGACY_FILE, encoding="utf-8")
                if l.strip() and not l.startswith("#")}
    except OSError:
        return set()


def verdict(res, number=None, legacy=None):
    """PASS, FAIL or LEGACY (a failing grandfathered ticket never blocks; a passing one is just PASS)."""
    fails = [r for r, ok, _ in res if not ok]
    if not fails:
        return "PASS"
    legacy = load_legacy() if legacy is None else legacy
    return "LEGACY" if number in legacy else "FAIL"


def report(res, verbose=True):
    fails = 0
    for r, ok, msg in res:
        if not ok:
            fails += 1
        if verbose:
            print("%s point %d: %s  %s" % (r, RULE_POINT[r], "PASS" if ok else "FAIL", msg))
    print("READY-FOR-REVIEW" if not fails else "NOT READY: %d failures" % fails)
    return fails


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stage 0 ticket lint (report only)")
    ap.add_argument("issue", nargs="?", type=int)
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--file")
    ap.add_argument("--words", help="path to NEW-WORDS.md")
    ap.add_argument("--all-open", action="store_true")
    ap.add_argument("--no-comments", action="store_true", help="do not read issue comments for REVIEW APPROVE")
    a = ap.parse_args(argv)
    words = load_words(a.words)
    try:
        if a.all_open:
            bad_any = 0
            legacy = load_legacy()
            tickets = fetch_open_v13(a.repo)
            for t in tickets:
                comments = [] if a.no_comments else fetch_comments(a.repo, t["number"])
                res = lint(t["body"] or "", comments, words)
                f = [r for r, ok, _ in res if not ok]
                v = verdict(res, t["number"], legacy)
                bad_any += (v == "FAIL")
                print("#%d %s: %s %s" % (t["number"], (t["title"] or "")[:60], v, ",".join(f) if f else ""))
            print("%d tickets, %d would block (LEGACY ones never block)" % (len(tickets), bad_any))
            return 1 if bad_any else 0
        if a.file:
            body = open(a.file, encoding="utf-8").read()
            comments = []
        elif a.issue is not None:
            _, body = fetch_issue(a.repo, a.issue)
            comments = [] if a.no_comments else fetch_comments(a.repo, a.issue)
        else:
            ap.error("give an issue number, --file or --all-open")
    except D7.NotChecked as e:
        print(str(e))
        return 3
    except RuntimeError as e:
        print("ERROR: " + str(e))
        return 2
    return 1 if report(lint(body, comments, words)) else 0


if __name__ == "__main__":
    sys.exit(main())
