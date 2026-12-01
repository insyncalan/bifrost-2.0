"""Row 1884: the board REVIEW stamp written by the fixer (PM ruling 01-12, Q5 of clark-plan #1884: the driver may restamp with `REVIEW APPROVE ready-fix v<points_hash>`, never a person's name, only where a REVIEW APPROVE line already exists in the body, else escalate).
StampAdapters = ready_fix_live.Adapters whose restamp ALSO rewrites that line, through the same guarded path as the body fix (keep -> wrote marker -> Dum-E issue.body.edit with the compare-and-set on the body sha -> fresh read), then does the KV ready_hash bookkeeping of the parent (that field is the engine's own record, NOT the board stamp).
No line / no lint-clean body / a body not read / the edit not confirmed = no stamp: ONE escalation per (ticket, body sha) through the bound notify, restamp answers False. A REVIEW APPROVE that exists only in a ticket comment is not seen here (NOT CHECKED): the board lint takes the LAST stamp of body then comments.
Nothing here changes ready_fix_live.py or ready_fix.py."""
import re

from . import points_hash as ph, ready, ready_fix_live as live

NAME = "ready-fix"
STAMP = re.compile(r"REVIEW APPROVE\s+\S+\s+v([0-9a-fA-F]{6,40})")      # the regex of ticket_lint.py:489
ESC_TEXT = "READY FIX NOT CHECKED: ticket %s: the board review stamp was not written (%s). Needs the owner to restamp."


def stamped(body):
    """-> (new body, None) with the LAST stamp line's name and hash replaced by `REVIEW APPROVE ready-fix v<points_hash>`; (None, why) when there is no stamp line or it is already that. Pure."""
    found = list(STAMP.finditer(body))
    if not found:
        return None, "no REVIEW APPROVE line in the body"
    h = ph.points_hash(body)
    m = found[-1]
    if h.startswith(m.group(1).lower()):
        return None, "current"
    return body[:m.start()] + "REVIEW APPROVE %s v%s" % (NAME, h) + body[m.end():], None


class StampAdapters(live.Adapters):
    def __init__(self, *a, notify=None, **k):
        super().__init__(*a, **k)
        self.notify = notify
        self.stamp_note = ""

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
            new, why = stamped(cur)
            if new is None and why != "current":
                self._escalate_once(ticket, sha, why)
                return False
            if new is not None:
                if not self.keep(ticket, cur, sha) or not self.write_body(ticket, new, expected_sha=sha):
                    return False
                new_hash = ready.five_items_hash(new) or new_hash
            return super().restamp(ticket, new_hash)
        except Exception:
            return False
