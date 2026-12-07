#!/usr/bin/env python3
"""Row 2222: the one scheduled notifier entry. ONE pass over the KV rows and the flags, one message per cause, through notifier.notify.

    python3 tools/notifier_tick.py [--rows F] [--checks F] [--jobs F] [--events F] [--sweep F] [--transitions F] [--outbox F] [--send --requester ID]

Causes (each one message per ticket, recipient and Dubai day, so a second run the same day sends nothing new):
  entry check failed  --checks {ticket: entry check result}: result fail -> the row's lead (KV `owner`), text names the failed checks.
  make it compliant   --jobs [{ticket, codes}] (the stage-0 lint failures): -> the KV owner of the row, text names the codes; no readable owner = NOT CHECKED, no send.
  escalations         --events [{ticket, event}]: an event that the rule files make an escalation (sweep.json: a rung whose fail names this event and an escalate list, e.g. BUILD_STOPPED and QA_TIMEOUT; transitions.json: a row whose effect has a `to` list, e.g. T09 BUILD_ROUND_LIMIT_HIT) -> each name in that list. The flags are read from the two rule files, never listed here; an event in neither file is NOT CHECKED, no send.
  daily digest        live only: notifier.digest to Jarvis (the last day's escalations and no-lead flags; an empty day sends nothing).
--rows {ticket: KV row} (the live KV read is NOT CHECKED here: a tower job writes these files). A failed send leaves the note pending (tried again by the next run with the same input) and goes to Jarvis and Wanda through notifier.notify.
DRY is the default: one `would send to NAME: text` line per message, nothing is opened, written or sent. LIVE needs --send, --requester and --outbox; the sender is the wo.py sender of ready_fix_tick unless one is injected. No switch is turned on and no cron is installed by this file.
Hostile input: a KV owner that is not (ASCII lower case match, no strip) one of OWNERS (stored in lower case, sent under the capitalised name), a ticket that is not 1-9 ASCII digits, a file that is not the expected shape or not a regular file: NOT CHECKED, no send to it. Long texts are cut, control characters are blanked, and backtick, $, backslash and @ are removed from every text taken from the files (the text reaches a shell and a chat: no command, no mention).
LIMIT: a crash between the pending-row write and the send is retried by the next run (a double send is possible, a message is never lost). A sender result that is not positive (None, False, an error dict) counts as failed.
Exit 0 ran and nothing NOT CHECKED, 1 something NOT CHECKED or a send is pending (escalated), 2 usage / live refused / the outbox cannot be written / a send AND its escalation both failed."""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import notifier, sweep_flags  # noqa: E402
import exit_tick  # noqa: E402  (_load: the one safe file reader)

SWEEP = os.path.join(HERE, "..", "engine", "rules", "sweep.json")
TRANSITIONS = os.path.join(HERE, "..", "rules", "transitions.json")
DEADLINE = sweep_flags.DEADLINE
DIGEST_TO = "Jarvis"
_TICKET = re.compile(r"[0-9]{1,9}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,30}")
# The row owners (design-v2.0.md, the `owner` field: the sessions that start a row). A KV owner is a recipient only when it matches one of these in ASCII lower case (no strip); the message goes to the name written here.
OWNERS = ("cap", "banner", "stark", "hawkeye", "lang", "parker", "wanda", "jarvis", "romanoff", "friday", "thor", "vision")
DISPLAY = {n: n.capitalize() for n in OWNERS}      # the name the sender gets
MAX = 300
_SHELL = re.compile(r"[`$\\@]")      # backtick and $ run commands, backslash escapes, @ mentions everyone
MAKE_COMPLIANT_KEY = "make-it-compliant-%s"     # the same text as ready_fix_tick.py:242 (its tests pin it, so it is not shared from there): one dedupe key per ticket and day in both ticks


def _nc(why):
    return "NOT CHECKED: notifier tick: %s" % why


def _clean(x):
    return _SHELL.sub("", sweep_flags._clean(x)[:MAX]).strip()


def positive(send):
    """Wrap a sender: only a positive result counts as sent (True, 'sent', 'ok', or a dict with status sent/ok or ok True); None, False, an error dict or anything else raises, so the note stays pending."""
    def checked(to, text, key):
        r = send(to, text, key)
        if r is True or (isinstance(r, str) and r.lower() in ("sent", "ok")) or (isinstance(r, dict) and (r.get("ok") is True or str(r.get("status", "")).lower() in ("sent", "ok"))):
            return True
        raise RuntimeError("the sender gave no positive result")
    return checked


def _ticket(t):
    return t if isinstance(t, str) and t.isascii() and _TICKET.fullmatch(t) else None


def _name(n):
    return n if isinstance(n, str) and n.isascii() and _NAME.fullmatch(n) else None


def read(path, want, label, nc):
    """-> the json of a regular file when it has the type `want`, else None (and one NOT CHECKED line); no path = None, nothing said."""
    if path is None:
        return None
    try:
        v = exit_tick._load(path)
    except (OSError, ValueError, RecursionError):
        nc.append(_nc("the %s file is not readable" % label))
        return None
    if not isinstance(v, want):
        nc.append(_nc("the %s file is not a %s" % (label, "dict" if want is dict else "list")))
        return None
    return v


def flags_of(sweep, transitions, nc):
    """-> {event: [names]} read from the two rule files. sweep.json: rungs with action.fail {event, escalate [names]}; transitions.json: rows with effect.to [names]."""
    out = {}

    def add(ev, names):
        if isinstance(ev, str) and ev and isinstance(names, list):
            have = out.setdefault(ev, [])
            have.extend(n for n in names if _name(n) and n not in have)

    for r in (sweep or {}).get("rungs") or []:
        fail = ((r.get("action") or {}).get("fail") if isinstance(r, dict) and isinstance(r.get("action"), dict) else None)
        if isinstance(fail, dict):
            add(fail.get("event"), fail.get("escalate"))
    for r in (transitions or {}).get("rows") or []:
        eff = r.get("effect") if isinstance(r, dict) else None
        if isinstance(eff, dict):
            add(r.get("event"), eff.get("to"))
    return {k: v for k, v in out.items() if v}


def owner_of(rows, ticket):
    """-> (name, None) or (None, why)."""
    row = rows.get(ticket) if isinstance(rows, dict) else None
    if not isinstance(row, dict):
        return None, "no KV row"
    o = row.get("owner")
    if not isinstance(o, str) or not o.strip():
        return None, "the KV row has no owner"
    return (DISPLAY[o.lower()], None) if o.isascii() and o.lower() in DISPLAY else (None, "the KV owner is not a known row owner")


def messages(rows, checks, jobs, events, flags, nc):
    """PURE. -> [{ticket, to, reason, key}]; every skipped item adds one NOT CHECKED line to nc."""
    out = []
    for t, chk in sorted((checks or {}).items(), key=lambda kv: str(kv[0])):
        if not _ticket(t):
            nc.append(_nc("an entry check has a ticket that is not a number"))
            continue
        if not isinstance(chk, dict) or chk.get("result") != "fail":
            continue
        to, why = owner_of(rows, t)
        if to is None:
            nc.append(_nc("ticket %s: entry check failed and %s, no message" % (t, why)))
            continue
        failing = [x for x in chk.get("failing") or [] if isinstance(x, dict)] if isinstance(chk.get("failing"), list) else []
        text = lambda v: _clean(v) if isinstance(v, str) else ""      # a non-text check or why is left out, never printed as None
        names = "; ".join("%s: %s" % (text(x.get("check")), text(x.get("why"))) if text(x.get("check")) and text(x.get("why")) else (text(x.get("check")) or text(x.get("why"))) for x in failing)
        names = "; ".join(p for p in names.split("; ") if p) or text(chk.get("reason"))
        out.append({"ticket": t, "to": to, "reason": "entry check failed (%s)" % (names or "no check named"), "key": "entry-fail"})
    for j in jobs or []:
        t = j.get("ticket") if isinstance(j, dict) else None
        if not _ticket(t):
            nc.append(_nc("a make it compliant job has a ticket that is not a number"))
            continue
        to, why = owner_of(rows, t)
        codes = [_clean(c) for c in j.get("codes") or [] if isinstance(c, str) and _clean(c)] if isinstance(j.get("codes"), list) else []
        if to is None:
            nc.append(_nc("ticket %s: make it compliant has %s, no message" % (t, why)))
        elif not codes:
            nc.append(_nc("ticket %s: make it compliant has no lint codes, no message" % t))
        else:
            out.append({"ticket": t, "to": to, "reason": "make it compliant: %s" % ", ".join(codes), "key": MAKE_COMPLIANT_KEY % t})
    for e in events or []:
        t = e.get("ticket") if isinstance(e, dict) else None
        ev = e.get("event") if isinstance(e, dict) else None
        if not _ticket(t) or not isinstance(ev, str):
            nc.append(_nc("an event has no ticket number or no event name"))
        elif ev not in flags:
            nc.append(_nc("ticket %s: event %s is in neither sweep.json nor transitions.json, no message" % (t, _clean(ev))))
        else:
            for to in flags[ev]:
                out.append({"ticket": t, "to": to, "reason": "escalation %s" % ev, "key": "event-%s" % ev})
    return out


def main(argv=None, out=print, sender=None, now=None):
    ap = argparse.ArgumentParser(description="Row 2222: the one notifier entry (dry by default)")
    ap.add_argument("--rows")
    ap.add_argument("--checks")
    ap.add_argument("--jobs")
    ap.add_argument("--events")
    ap.add_argument("--sweep", default=SWEEP)
    ap.add_argument("--transitions", default=TRANSITIONS)
    ap.add_argument("--outbox")
    ap.add_argument("--send", action="store_true", help="live: send (needs --requester and --outbox)")
    ap.add_argument("--requester")
    a = ap.parse_args(argv)
    clock = now or (lambda: int(time.time()))
    if a.send and not ((a.requester or "").strip() and a.outbox):
        out("REFUSED: --send needs --requester and --outbox; nothing sent")
        return 2
    nc = []
    sweep = read(a.sweep, dict, "sweep rules", nc)
    trans = read(a.transitions, dict, "transitions rules", nc)
    rows = read(a.rows, dict, "rows", nc) or {}
    checks = read(a.checks, dict, "checks", nc)
    jobs = read(a.jobs, list, "jobs", nc)
    events = read(a.events, list, "events", nc)
    msgs = messages(rows, checks, jobs, events, flags_of(sweep, trans, nc), nc)
    c = {"sent": 0, "duplicate": 0, "failed": 0, "no_lead": 0, "invalid": 0}
    rc = 0
    if not a.send:
        for m in msgs:
            out("would send to %s: %s" % (m["to"], notifier._text(m["ticket"], m["reason"], DEADLINE)))
        out("would run the daily digest to %s from the outbox (not read in a dry run)" % DIGEST_TO)
    else:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(a.outbox)), exist_ok=True)
            if not os.access(os.path.dirname(os.path.abspath(a.outbox)), os.W_OK) or (os.path.exists(a.outbox) and not os.access(a.outbox, os.W_OK)):
                raise PermissionError("not writable")
            con = notifier.open_outbox(a.outbox)
        except Exception as e:      # noqa: BLE001  (an outbox that cannot be written: nothing sent, the old file stays)
            out("NOT CHECKED: notifier tick: the outbox cannot be opened for writing (%s), nothing sent" % type(e).__name__)
            return 2
        try:
            if sender is None:
                import ready_fix_tick
                real = ready_fix_tick.wo_sender(a.requester.strip())      # raises on failure, returns None on success

                def send(to, text, key):
                    real(to, text, key)
                    return True
            else:
                send = positive(sender)
            t = clock()
            for m in msgs:
                who = "ticket %s to %s" % (m["ticket"], m["to"])
                try:
                    r = notifier.notify(con, {"ticket": m["ticket"], "reason": m["reason"], "lead": m["to"]}, t, send, deadline=DEADLINE, key=m["key"])
                except Exception as e:      # noqa: BLE001  (one message that raises is listed, the rest go on)
                    r = {"status": "failed", "escalated": [], "escalation_failed": ["error " + type(e).__name__]}
                c[r["status"]] = c.get(r["status"], 0) + 1
                if r["status"] == "failed":
                    out("NOT CHECKED: %s not sent, note pending (tried again next run), escalated to %s" % (who, ", ".join(r.get("escalated") or []) or "nobody"))
                    if not r.get("escalated"):
                        out("escalation failed: %s reached neither Jarvis nor Wanda" % who)
                        rc = 2
                    elif rc == 0:
                        rc = 1
            try:
                d = notifier.digest(con, t, send)
            except Exception as e:      # noqa: BLE001
                d = {"status": "failed", "escalated": [], "escalation_failed": [type(e).__name__]}
            if d["status"] == "sent":
                out("digest sent to %s" % DIGEST_TO)
            elif d["status"] == "failed":
                out("NOT CHECKED: the digest to %s was not sent (pending, tried again next run)" % DIGEST_TO)
                if not d.get("escalated"):
                    out("escalation failed: the digest failure reached nobody")
                    rc = 2
                else:
                    rc = rc or 1
        finally:
            con.close()
    for x in nc:
        out(x)
    out("notifier_tick %s messages=%d sent=%d duplicate=%d failed=%d not_checked=%d" % ("applied" if a.send else "dry-run", len(msgs), c["sent"], c["duplicate"], c["failed"], len(nc)))
    return rc or (1 if nc else 0)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("notifier_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
