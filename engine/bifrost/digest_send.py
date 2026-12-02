"""Row 1896: send the digest lines of entry_check.digest_lines and pickup.digest_lines to the digest recipient, one message per line, through notifier.notify.
The default is dry: it returns the messages it would send, calls no sender and writes no outbox row. The sender is injected as in notifier.py; a live sender is NOT CHECKED.
The deadline is a required argument and goes to notify unchanged (a blank one is the notifier's 'invalid'). Every message carries the ticket id 'digest' and the constant LEAD; no id is parsed from a line.
Expected inputs: entry = (ticket, dict from entry_check.entry_check) and plan = the dict from pickup.pickup_plan; other shapes raise from the digest_lines functions and are not handled here.
LIMIT: no caller exists yet; this module sends nothing by itself and writes nothing to GitHub."""
from . import entry_check, notifier, pickup

TICKET = "digest"
LEAD = notifier.ESCALATE_TO[0]


def lines_of(entry=None, plan=None):
    """entry = (ticket, entry_check result) or None; plan = a pickup plan or None. -> the digest lines, entry lines first, each flattened to one line (the approved words are single-spaced and stay as they are)."""
    out = []
    if entry is not None:
        out += entry_check.digest_lines(entry[0], entry[1])
    if plan is not None:
        out += pickup.digest_lines(plan)
    return [flat for flat in (" ".join(str(x).split()) for x in out) if flat]      # one line each: a line break, tab or run of spaces inside a name or reason is one space; a line that is only blanks is dropped


def send_digest(deadline, now, entry=None, plan=None, con=None, sender=None, dry=True):
    """Raises ValueError for a blank deadline (dry or live) and for a live call without con or sender, before anything is sent. -> {"dry": bool, "messages": [text ...], "sent": [{"line", "status"} ...]}; messages is the text each line goes out as (line, ticket id, deadline); sent stays empty when dry.
    With dry off each line is one notifier.notify; a failing line is the notifier's (escalated) and the other lines still go."""
    if notifier._blank(deadline):
        raise ValueError("deadline is required and must not be blank")
    if not dry and (con is None or sender is None):
        raise ValueError("a live send needs con and sender")
    lines = lines_of(entry, plan)
    messages = [notifier._text(TICKET, line, deadline) for line in lines]
    if dry:
        return {"dry": True, "messages": messages, "sent": []}
    sent = [{"line": line, "status": notifier.notify(con, {"ticket": TICKET, "reason": line, "lead": LEAD}, now, sender, deadline=deadline)["status"]} for line in lines]
    return {"dry": False, "messages": messages, "sent": sent}
