"""Row 1884: the board REVIEW stamp and the REVIEW GATE (PM ruling 01-12, Q5 of clark-plan #1884; Jarvis 18:24): the driver restamps after its own re-lint passes, with no new human read, but a machine line `REVIEW APPROVE ready-fix v<points_hash>` only CARRIES OVER a PRIOR HUMAN approval that matched the points hash of the body BEFORE the fix. Never a first approval (no stamp line), never chained from the fixer's own stamp, never over a stale stamp.
The tower points_hash (points_hash.py) hashes the numbered points, words and DoD sections; the five-item block is no section of its own there (ticket_lint.heading_key has no 'five items'), so its lines belong to the section above it and a fix of the five items can move the hash the board lint compares.
decide(pre, post) -> ("keep"|"write"|"escalate", new body | None, why):
  keep      the last stamp line of the body already matches the points hash now: no write, 'stamp still valid, no write'
  write     last stamp by a name other than ready-fix, its hash equals the pre-fix points hash, the stamp line is the same before and after: the line becomes `REVIEW APPROVE ready-fix v<points hash of the fixed body>` (the re-lint of the fixed body is checked by restamp before decide)
  escalate  no stamp line, a stamp by ready-fix that is not current, a stamp stale on the pre-fix points, the pre-fix body not known, or the stamp line changed by the fix: one note per (ticket, body sha)
StampAdapters = ready_fix_live.Adapters whose restamp ALSO does the write, through the same guarded path as the body fix (keep -> wrote marker -> Dum-E issue.body.edit with the compare-and-set on the body sha -> fresh read), then the KV ready_hash bookkeeping of the parent (NOT the board stamp). A REVIEW APPROVE that exists only in a ticket comment is not seen (NOT CHECKED).
Nothing here changes ready_fix_live.py or ready_fix.py."""
import re

from . import points_hash as ph, ready, ready_fix_live as live

NAME = "ready-fix"
STAMP = re.compile(r"REVIEW APPROVE\s+(\S+)\s+v([0-9a-fA-F]{6,40})")      # the regex of ticket_lint.py:489, with the name captured
ESC_TEXT = "READY FIX NOT CHECKED: ticket %s: the board review stamp was not written (%s). Needs a human review."


def last_stamp(body):
    found = list(STAMP.finditer(body))
    return found[-1] if found else None


def decide(pre, post):
    m = last_stamp(post)
    if m is None:
        return "escalate", None, "no REVIEW APPROVE line in the body: a first approval is a human act"
    hp = ph.points_hash(post)
    if hp.startswith(m.group(2).lower()):
        return "keep", None, "stamp still valid, no write"
    if m.group(1) == NAME:
        return "escalate", None, "the stamp is the fixer's own and not current: it is never chained"
    if not isinstance(pre, str):
        return "escalate", None, "the body before the fix is not known: the approval cannot be tied to it"
    mp = last_stamp(pre)
    if mp is None or (mp.group(1), mp.group(2).lower()) != (m.group(1), m.group(2).lower()):
        return "escalate", None, "the stamp line changed with the fix"
    if not ph.points_hash(pre).startswith(m.group(2).lower()):
        return "escalate", None, "the human stamp was already stale on the points before the fix"
    return "write", post[:m.start()] + "REVIEW APPROVE %s v%s" % (NAME, hp) + post[m.end():], None


class StampAdapters(live.Adapters):
    def __init__(self, *a, notify=None, **k):
        super().__init__(*a, **k)
        self.notify = notify
        self.stamp_note = ""
        self.pre = {}

    def keep(self, ticket, old_body, old_sha):
        """The body before the fix is remembered for decide(); the parent keeps it in the history."""
        r = super().keep(ticket, old_body, old_sha)
        if r is True and isinstance(old_body, str):
            self.pre[str(ticket)] = live.norm(old_body)
        return r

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
            cur = self.fresh_body(ticket) if callable(self.fresh_body) else None
            if not isinstance(cur, str):
                return False                                  # NOT CHECKED: nothing stamped, nothing said (the body was not read)
            sha = live.body_sha(cur)
            if not ready.ready_lint(cur)[0]:
                self._escalate_once(ticket, sha, "the body does not pass the Ready lint")
                return False
            how, new, why = decide(self.pre.get(str(ticket)), cur)
            if how == "escalate":
                self._escalate_once(ticket, sha, why)
                return False
            if how == "write":
                if not self.keep(ticket, cur, sha) or not self.write_body(ticket, new, expected_sha=sha):
                    return False
                new_hash = ready.five_items_hash(new) or new_hash
            return super().restamp(ticket, new_hash)
        except Exception:
            return False
