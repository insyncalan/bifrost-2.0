"""Row 1884: the board REVIEW stamp and the REVIEW GATE (PM ruling 01-12, Q5 of clark-plan #1884; Jarvis 18:24): the driver restamps after its own re-lint passes, no new human read, but a machine line `REVIEW APPROVE ready-fix v<points_hash>` only CARRIES OVER a PRIOR HUMAN approval that matched the points hash of the body BEFORE the fix. Never a first approval, never chained from the fixer's own stamp, never over a stale stamp.
The stamp the tower reads is the LAST `REVIEW APPROVE <name> v<hex>` across the body, then the ticket comments in order (ticket_lint.review_status, :613, regex :489): last_stamp() does the same.
The pre-fix facts (points hash, last stamp name and hex) are saved in the history store BEFORE the body edit (key stamppre.<ticket>.<old sha>, written in StampAdapters.keep) and found again on any later sweep through the wrote.<ticket>.<sha> chain: a failed stamp edit or a crash is finished by the next sweep from that copy.
decide(pre, body, comments) -> ("keep"|"write"|"escalate", new body | None, why):
  keep      the last stamp already matches the points hash now: 'stamp still valid, no write'
  write     the last stamp is IN THE BODY, by a name other than ready-fix, equal to the saved pre-fix stamp, and its hex matches the saved pre-fix points hash: the line becomes `REVIEW APPROVE ready-fix v<points hash now>`
  escalate  no stamp (a first approval), the fixer's own stamp not current (never chained), a stale stamp, no saved pre-fix facts, the last stamp changed since, or the last stamp is in a COMMENT (issue.body.edit cannot write a comment: the note carries the exact line for a person to post; no comment op is invented). One note per (ticket, body sha).
The write needs the board lint (every rule but L8, board_of -> {"pass": ...}) and the Ready lint to pass on the fixed body; a lint that did not run is no pass.
StampAdapters = ready_fix_live.Adapters whose restamp ALSO does the write, through the same guarded path as the body fix (history -> wrote marker -> Dum-E issue.body.edit with the compare-and-set on the body sha -> fresh read), then the KV ready_hash bookkeeping of the parent (NOT the board stamp). Nothing here changes ready_fix_live.py or ready_fix.py."""
import re

from . import points_hash as ph, ready, ready_fix_live as live

NAME = "ready-fix"
STAMP = re.compile(r"REVIEW APPROVE\s+(\S+)\s+v([0-9a-fA-F]{6,40})")      # the regex of ticket_lint.py:489, with the name captured
ESC_TEXT = "READY FIX NOT CHECKED: ticket %s: the board review stamp was not written (%s). Needs a human review."


def last_stamp(body, comments=()):
    """(name, hex lower, where, match) of the LAST stamp across body then comments (where = -1 for the body, else the comment index), or None. Same order as ticket_lint.review_status."""
    last = None
    for where, text in [(-1, body)] + list(enumerate(comments)):
        for m in STAMP.finditer(text if isinstance(text, str) else ""):
            last = (m.group(1), m.group(2).lower(), where, m)
    return last


def pre_record(ticket, body, sha, comments):
    """The facts saved before the body edit. comments None = not read (the stamp is then unknown and decide escalates)."""
    st = last_stamp(body, comments) if comments is not None else None
    return {"ticket": str(ticket), "old_sha": sha, "points_hash": ph.points_hash(body), "comments_read": comments is not None,
            "stamp_name": st[0] if st else None, "stamp_hex": st[1] if st else None, "stamp_line": st[3].group(0) if st else None}


def decide(pre, body, comments):
    st = last_stamp(body, comments)
    if st is None:
        return "escalate", None, "no REVIEW APPROVE line in the body or the comments: a first approval is a human act"
    name, hx, where, m = st
    hp = ph.points_hash(body)
    if hp.startswith(hx):
        return "keep", None, "stamp still valid, no write"
    if name == NAME:
        return "escalate", None, "the stamp is the fixer's own and not current: it is never chained"
    if not isinstance(pre, dict) or not pre.get("comments_read"):
        return "escalate", None, "the points hash and stamp before the fix are not saved: the approval cannot be tied to the body before the fix"
    if (pre.get("stamp_name"), pre.get("stamp_hex")) != (name, hx):
        return "escalate", None, "the last stamp is not the one that stood before the fix"
    if not str(pre.get("points_hash")).startswith(hx):
        return "escalate", None, "the human stamp was already stale on the points before the fix"
    line = "REVIEW APPROVE %s v%s" % (NAME, hp)
    if where != -1:
        return "escalate", None, "the last stamp is in a ticket comment and a body edit cannot write a comment: post this line as a comment: %s" % line
    return "write", body[:m.start()] + line + body[m.end():], None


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

    def keep(self, ticket, old_body, old_sha):
        """Before the body edit: the pre-fix points hash and stamp are saved (stamppre.<ticket>.<old sha>), then the parent keeps the body. False = nothing is written."""
        if not isinstance(old_body, str) or old_sha != live.body_sha(old_body):
            return False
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
                if not live.Adapters.keep(self, ticket, cur, sha) or not self.write_body(ticket, new, expected_sha=sha):
                    return False
                new_hash = ready.five_items_hash(new) or new_hash
            return super().restamp(ticket, new_hash)
        except Exception:
            return False
