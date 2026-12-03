"""Row 1884: the board REVIEW stamp and the REVIEW GATE (PM ruling Q5 of clark-plan #1884, as ruled 01-12 18:24 and narrowed 01-12 18:44): the driver restamps after its own re-lint passes, no new human read, but a machine line `REVIEW APPROVE ready-fix v<points_hash>` only CARRIES OVER a PRIOR HUMAN approval that matched the points hash of the body BEFORE the fix. Never a first approval, never chained from the fixer's own stamp, never over a stale stamp.
The stamp the tower reads is the LAST `REVIEW APPROVE <name> v<hex>` across the body, then the ticket comments in order (ticket_lint.review_status, :613, regex :489): last_stamp() does the same.
The pre-fix facts (points hash, last stamp name and hex) are saved in the history store BEFORE the body edit (key stamppre.<ticket>.<old sha>, written in StampAdapters.keep) and found again on any later sweep through the wrote.<ticket>.<sha> chain: a failed stamp edit or a crash is finished by the next sweep from that copy.
decide(pre, body, comments) -> ("keep"|"write"|"escalate", new body | None, why):
  keep      the last stamp (any name) already matches the points hash now: 'stamp still valid, no write'
  write     the last HUMAN line (a name other than ready-fix, plain ASCII) in the body's Review section is the one saved before the fix, its hex matches the saved pre-fix points hash, and the fix changed hashed text inside ## Five items ONLY (the text outside that section is unchanged: Ruling 01-12 18:44, WO-M38973). The human line stays BYTE-IDENTICAL; ONE new line `REVIEW APPROVE ready-fix v<points hash now>` is appended directly below the last stamp line (Ruling 01-12 18:44, WO-M38974).
  escalate  no stamp (a first approval), the fixer's own stamp not current (never chained: the carry-over needs the saved last stamp to be the human line), a stale stamp, no saved pre-fix facts, a change outside ## Five items, a look-alike or non-ASCII name, a hash of fewer than 8 hex, or the last stamp in a COMMENT (no comment is written: the note carries the exact line to post). One note per (ticket, body sha).
The write needs the board lint (every rule but L8, board_of -> {"pass": ...}) and the Ready lint to pass on the fixed body; a lint that did not run is no pass.
StampAdapters = ready_fix_live.Adapters whose restamp ALSO does the write, through the same guarded path as the body fix (backup of the body, the try row history.<ticket>.<old sha>.<new sha> stored first, wrote marker -> Dum-E issue.body.edit with the compare-and-set on the body sha -> fresh read), then the KV ready_hash bookkeeping of the parent (NOT the board stamp). Nothing here changes ready_fix_live.py or ready_fix.py."""
import hashlib
import re
import unicodedata

from . import points_hash as ph, ready, ready_fix_live as live

NAME = "ready-fix"
STAMP = re.compile(r"^REVIEW APPROVE[ \t]+(\S+)[ \t]+v([0-9a-fA-F]+)(?=\s|$)")      # anchored at a LINE START (the tower regex, ticket_lint.py:489, matches anywhere; this one is stricter: a stamp it ignores is escalated, never written over)
ESC_TEXT = "READY FIX NOT CHECKED: ticket %s: the board review stamp was not written (%s). Needs a human review."
HEX_MIN, HEX_MAX = 8, 40      # the tower writes 8, a full 40 is also fine; shorter is refused
ASCII_NAME = re.compile(r"^[A-Za-z0-9_-]+\Z")


class _M:
    def __init__(self, start, end, text):
        self._s, self._e, self._t = start, end, text

    def start(self):
        return self._s

    def end(self):
        return self._e

    def group(self, n=0):
        return self._t


def fold(name):
    """NFKC, then casefold, then every format character (category Cf: zero width, joiners) and whitespace removed."""
    n = unicodedata.normalize("NFKC", name)
    n = "".join(c for c in n if unicodedata.category(c) != "Cf" and not c.isspace()).casefold()
    return re.sub("[\u2010-\u2015\u2212\ufe58\ufe63]", "-", n)      # dash look-alikes that NFKC keeps apart from the hyphen


def name_kind(name):
    """'own' (folds to ready-fix) | 'human' (pure ASCII letters, digits, hyphen, underscore after the fold, and not ready-fix) | 'bad' (anything else: a confusable or odd name is never accepted as a human approval)."""
    f = fold(name)
    if f == NAME:
        return "own"
    if ASCII_NAME.match(f) and ASCII_NAME.match(name):
        return "human"
    return "bad"


def _lines(text, review_only):
    """(offset, line) of the lines that may hold a stamp: not in a fenced block, not a blockquote, not indented code; for the body only inside a Review section (heading_key == review, the tower's section logic)."""
    pos, fence, sec = 0, False, False
    for ln in text.split("\n"):
        off, pos = pos, pos + len(ln) + 1
        t = ln.strip()
        if t.startswith("```") or t.startswith("~~~"):
            fence = not fence
            continue
        k = ph.heading_key(ln) if not fence else None
        if k is not None or (not fence and re.match(r"^#{1,6}\s", ln)):      # any markdown heading ends the section
            sec = k == "review"
            continue
        if fence or t.startswith(">") or ln[:1] in (" ", "\t") or (review_only and not sec):
            continue
        yield off, ln


def stamps_in(text, review_only):
    for off, ln in _lines(text if isinstance(text, str) else "", review_only):
        m = STAMP.match(ln)
        if m:
            yield m.group(1), m.group(2).lower(), _M(off, off + m.end(), m.group(0))


def last_stamp(body, comments=()):
    """(name, hex lower, where, match) of the LAST stamp across the body's Review section then the comments, or None. where = -1 for the body, else the comment index. Same order as ticket_lint.review_status."""
    last = None
    for name, hx, m in stamps_in(body, True):
        last = (name, hx, -1, m)
    for i, c in enumerate(comments):
        for name, hx, m in stamps_in(c, False):
            last = (name, hx, i, m)
    return last


MAX_LINE = 2000                                                                              # a heading line is never this long: a longer line is no heading (no match)
FIVE = re.compile(r"^\s*(?:(?:#{1,6}|\*\*|__)\s*)?five items\b", re.I)                      # any line that starts with the words
_FIVE_HEAD_START = re.compile(r"^\s*(?:#{1,6}\s*|\*\*\s*|__\s*)five items", re.I)       # the marker and the words (linear: one \s* per slot)


def _five_head(ln):
    r"""True when the line is a heading: a marker, the words `five items`, then only whitespace, `*` and `_` runs and at most one colon: the SAME language as the old one-regex form `...five items\s*[*_]*\s*:?\s*[*_]*\s*$`, decided in LINEAR time (that regex was cubic on trailing spaces: 240 chars 0.7 s, 1,990 chars ~400 s). With no colon the rest is whitespace around at most two `*_` runs; with one colon each side is whitespace around at most one run."""
    m = _FIVE_HEAD_START.match(ln)
    if not m:
        return False
    rest = ln[m.end():]
    if rest.count(":") > 1:
        return False
    sides = rest.split(":")
    if len(sides) == 2:
        return all(_one_run(s) for s in sides)
    s = rest.strip()
    i = next((k for k, c in enumerate(s) if c.isspace()), None)
    if i is None:
        return not s.strip("*_")
    return not s[:i].strip("*_") and not s[i:].lstrip().strip("*_")


def _one_run(s):
    """whitespace, one run of `*`/`_`, whitespace (each side of the colon)."""
    return not s.strip().strip("*_")
BLOCK = re.compile(r"^\s*(?:[-*]\s+)?[*_]*(?:size|split|risk|test cases)\b|^\s*[0-9]+[.)]\s", re.I)      # the lines of the block: Size, Split, Risk, Test cases, numbered cases


def outside_five_items(body):
    """sha256 of the body text with the Five items block removed, CRLF as LF and every other byte as it is (no trailing-space trimming). The block is the ONE heading line (`## ` or bold) plus the contiguous lines after it that are Size, Split, Risk, Test cases or numbered; the first other line, a blank one included, is OUTSIDE. None (= unknown, the caller escalates) when there is not exactly one Five items heading outside fenced blocks, or when a prose line also starts with those words."""
    lines = body.replace("\r\n", "\n").split("\n")
    heads, fence = [], False
    for i, ln in enumerate(lines):
        t = ln.strip()
        if t.startswith("```") or t.startswith("~~~"):
            fence = not fence
            continue
        if fence or len(ln) > MAX_LINE or not FIVE.match(ln):
            continue
        if not _five_head(ln):
            return None
        heads.append(i)
    if len(heads) != 1:
        return None
    i = heads[0]
    j = i + 1
    while j < len(lines) and BLOCK.match(lines[j]):
        j += 1
    return hashlib.sha256("\n".join(lines[:i] + lines[j:]).encode("utf-8")).hexdigest()


def pre_record(ticket, body, sha, comments):
    """The facts saved before the body edit. comments None = not read (the stamp is then unknown and decide escalates)."""
    st = last_stamp(body, comments) if comments is not None else None
    return {"ticket": str(ticket), "old_sha": sha, "points_hash": ph.points_hash(body), "outside": outside_five_items(body), "comments_read": comments is not None,
            "stamp_name": st[0] if st else None, "stamp_hex": st[1] if st else None, "stamp_line": st[3].group(0) if st else None}


def append_below(body, m, line):
    """The body with `line` as a new line directly below the line that ends the match m; every other byte unchanged."""
    i = body.find("\n", m.end())
    if i == -1:
        return body + ("\r\n" if body.endswith("\r") else "\n") + line
    eol = "\r\n" if body[i - 1:i] == "\r" else "\n"
    return body[:i + 1] + line + eol + body[i + 1:]


def decide(pre, body, comments):
    st = last_stamp(body, comments)
    if st is None:
        return "escalate", None, "no REVIEW APPROVE line in the body or the comments: a first approval is a human act"
    name, hx, where, m = st
    hp = ph.points_hash(body)
    line = "REVIEW APPROVE %s v%s" % (NAME, hp)
    if not HEX_MIN <= len(hx) <= HEX_MAX:
        return "escalate", None, "the last stamp hash v%s is not %d to %d hex digits" % (hx, HEX_MIN, HEX_MAX)
    kind = name_kind(name)
    if hp.startswith(hx):
        return "keep", None, "stamp still valid, no write"
    if where != -1:
        return "escalate", None, "the last stamp is in a ticket comment and no comment is written: post this line as a comment: %s" % line
    if kind == "bad":
        return "escalate", None, "the stamp name is not plain ASCII letters, digits, hyphen or underscore: not accepted as a human approval"
    human = None
    for n2, h2, m2 in stamps_in(body, True):
        if name_kind(n2) == "human":
            human = (n2, h2)
    if human is None:
        return "escalate", None, "the stamp is the fixer's own and not current, with no human line above it: it is never chained"
    if not isinstance(pre, dict) or not pre.get("comments_read") or "outside" not in pre:
        return "escalate", None, "the points hash and stamp before the fix are not saved: the approval cannot be tied to the body before the fix"
    if (pre.get("stamp_name"), pre.get("stamp_hex")) != human:
        return "escalate", None, "the last stamp before the fix was not the last human line (a stamp of the fixer is never chained)"
    if not str(pre.get("points_hash")).startswith(human[1]):
        return "escalate", None, "the human stamp was already stale on the points before the fix"
    if len(human[1]) < HEX_MIN:
        return "escalate", None, "the human stamp hash v%s is not %d to %d hex digits" % (human[1], HEX_MIN, HEX_MAX)
    now_out = outside_five_items(body)
    if pre["outside"] is None or now_out is None:
        return "escalate", None, "the ## Five items block cannot be told apart from the rest (not exactly one heading, or a prose line that starts with those words): the human line cannot carry over"
    if pre["outside"] != now_out:
        return "escalate", None, "the fix changed text outside ## Five items (points, words, DoD or other): the human line cannot carry over"
    return "write", append_below(body, m, line), None


class StampAdapters(live.Adapters):
    """doc_of(ticket) -> {"body", "comments": [{"body"}]} | None (the fresh read of the issue, the comments included); board_of(doc) -> {"pass": bool} | None (the board lint without L8)."""

    def __init__(self, *a, notify=None, doc_of=None, board_of=None, **k):
        super().__init__(*a, **k)
        self.notify, self.doc_of, self.board_of = notify, doc_of, board_of
        self.stamp_note = ""

    def _comments(self, ticket):
        try:
            d = self.doc_of(ticket) if callable(self.doc_of) else None
            if isinstance(d, dict) and isinstance(d.get("comments"), list):
                return d, [c.get("body") or "" for c in d["comments"] if isinstance(c, dict)]
        except Exception:
            pass
        return None, None

    def keep(self, ticket, old_body, old_sha, new_sha=None, try_no=None):
        """Before the body edit: the pre-fix points hash and stamp are saved (stamppre.<ticket>.<old sha>), then the parent keeps the body. False = nothing is written.
        The per-write call (new_sha and try_no given, one row history.<ticket>.<old sha>.<new sha>) goes straight to the parent: the pre-fix facts were saved by the first call."""
        if not isinstance(old_body, str) or old_sha != live.body_sha(old_body):
            return False
        if new_sha is not None or try_no is not None:
            return super().keep(ticket, old_body, old_sha, new_sha, try_no)
        rec = pre_record(ticket, old_body, old_sha, self._comments(ticket)[1])
        rec.update(at=self._at(), by=self.by)
        if not self._create("stamppre.%s.%s" % (ticket, old_sha), rec, lambda d: isinstance(d, dict) and d.get("points_hash") == rec["points_hash"], "ready_fix.stamppre", "ready fix: the points hash and the stamp before the fix"):
            return False
        return super().keep(ticket, old_body, old_sha)

    def pre_of(self, ticket, sha):
        """The saved pre-fix facts for a body sha, found through the wrote.<ticket>.<sha> chain (a stamp edit after a body fix is one more link). None when not found."""
        try:
            for _ in range(4):
                w = self.hist.get("wrote.%s.%s" % (ticket, sha))
                if w is None or not isinstance(w[0], dict) or not w[0].get("old_sha"):
                    return None
                sha = w[0]["old_sha"]
                got = self.hist.get("stamppre.%s.%s" % (ticket, sha))
                if got is not None and isinstance(got[0], dict):
                    return got[0]
        except Exception:
            pass
        return None

    def _try_no(self, ticket, sha):
        """The try number of the carry-over write: one more than the try number of the row that wrote the body now live (history.<ticket>.<its old sha>.<sha>, found through wrote.<ticket>.<sha>), else 1. The same body gives the same number on every sweep, so a repeat of a half-done write finds its own row again (the same pair with another number is refused by keep)."""
        try:
            w = self.hist.get("wrote.%s.%s" % (ticket, sha))
            if w is not None and isinstance(w[0], dict) and w[0].get("old_sha"):
                row = self.hist.get("history.%s.%s.%s" % (ticket, w[0]["old_sha"], sha))
                t = row[0].get("try") if row is not None and isinstance(row[0], dict) else None
                if isinstance(t, int) and not isinstance(t, bool) and t >= 1:
                    return t + 1
        except Exception:
            pass
        return 1

    def _escalate_once(self, ticket, sha, why):
        """One note per (ticket, body sha): the marker is created only after the note went out, so a failed note is tried again next sweep."""
        self.stamp_note = why
        key = "stampnote.%s.%s" % (ticket, sha)
        try:
            if self.hist.get(key) is not None or not callable(self.notify):
                return
            r = self.notify(ticket, ESC_TEXT % (ticket, why))
            if isinstance(r, dict) and r.get("status") in ("sent", "duplicate") and not r.get("pending"):
                self._create(key, {"ticket": str(ticket), "sha": sha, "at": self._at(), "by": self.by}, lambda d: isinstance(d, dict), "ready_fix.stampnote", "ready fix: stamp escalation sent")
        except Exception:
            pass

    def restamp(self, ticket, new_hash):
        try:
            doc, comments = self._comments(ticket)
            if doc is None or not isinstance(doc.get("body"), str):
                return False                                  # NOT CHECKED: nothing stamped (the issue was not read)
            cur = doc["body"]
            sha = live.body_sha(cur)
            how, new, why = decide(self.pre_of(ticket, sha), cur, comments)
            if how == "escalate":
                self._escalate_once(ticket, sha, why)
                return False
            if how == "write":
                v = None
                try:
                    v = self.board_of(doc) if callable(self.board_of) else None
                except Exception:
                    v = None
                if not ready.ready_lint(cur)[0]:
                    why = "the fixed body does not pass the Ready lint"
                elif not isinstance(v, dict) or not isinstance(v.get("pass"), bool):
                    why = "the board lint did not run on the fixed body (NOT CHECKED)"
                elif not v["pass"]:
                    why = "the fixed body fails the board lint (a rule other than L8)"
                else:
                    why = None
                if why:
                    self._escalate_once(ticket, sha, why)
                    return False
                if not live.Adapters.keep(self, ticket, cur, sha) or not self.keep(ticket, cur, sha, live.body_sha(new), self._try_no(ticket, sha)) or not self.write_body(ticket, new, expected_sha=sha):
                    return False      # the backup of the body, then the try row of THIS write (stored first); either failing = no write
                new_hash = ready.five_items_hash(new) or new_hash
            return super().restamp(ticket, new_hash)
        except Exception:
            return False
