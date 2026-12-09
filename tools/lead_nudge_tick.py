#!/usr/bin/env python3
"""lead_nudge_tick (Row 2203): every 30 minutes, per builder lead (cap, stark, parker, banner), read the lead's tmux pane (screen first) and the KV, and WAKE a lead that owes rows.

    python3 tools/lead_nudge_tick.py [--live] [--log FILE] [--state FILE] [--lead NAME=SESSION ...] [--tmux PATH] [--wo PATH]

Leads: LEADS maps builder (the KV `owner`) -> tmux target. Default cap=cap stark=stark parker=parker banner=banner; replace one with --lead cap=SESSION[:win.pane] (NAME must be one of the four).
The lead's own count line is the live count: `<N>/30 agents` in the pane (floor 15). Rows owed = KV rows at engine stage 1..4 (kv_ledger.engine_view) whose owner is the builder.
Nudge when rows are owed AND (count < 15 OR the pane is idle at an empty prompt). TYPE only when the pane shows an idle prompt with an EMPTY input line (shapes: `>`, `❯` or a boxed `│ > │` as the last prompt line,
no `esc to interrupt` on the screen). A busy pane or a half-typed input line is logged `busy` and never typed into. A pane with neither a prompt nor a busy mark, a missing count, a count outside 0..30,
a login prompt (/login, Not logged in: another login), an unreadable pane or KV is NOT CHECKED for that lead: no nudge, the others are still read.
The ONLY tmux calls (argv list, no shell): `capture-pane -p -t S` (before every send-keys), `send-keys -t S -l TEXT` (the one fixed text, ticket digits only), `send-keys -t S Enter` (after a second capture shows the text on the input line).
After 2 consecutive nudged ticks with the lead not recovered: ONE message to jarvis by wo.py (`send --from wanda --lead jarvis --no-gh`), then silence until recovery (no rows owed, or a pane that is not idle).
Dry is the default: it prints what it would type or send and writes nothing (no pane write, no message, no log, no state). --live is explicit. --log is appended one line per lead per tick; --state is a JSON file written whole;
both must be regular files (a symlink or folder = NOT CHECKED, nothing written).
Targets are sent in the exact form `=NAME:` (no tmux prefix match). Two leads on one session = REFUSED. A failed type or an Enter that finds the text not alone on the last input line is NOT CHECKED for that lead (text may be left typed: no clearing call is allowed); the others go on.
After the escalation nothing more is typed until recovery. A busy tick restarts the nudged count and re-arms the escalation; a failed tick restarts the nudged count; a gap over 90 minutes restarts it; a bad stored value resets that lead only; --live without a writable --state turns escalation off (NOT CHECKED).
LIMIT: a pane in copy mode, a count quoted in the scrollback and two overlapping runs are not detected (no other tmux call allowed; no lock): run it from one cron line under flock.
A KV row of the builder with no `stage_numbering` 2 (or a bad stage) is named in the lead's run line and counts as NOT CHECKED (rc 2); a state entry with no integer `at` is stale (reset). Status footer lines below the prompt (a `⏵` mode line, shells/agents/tasks counters, agent rows after the mode line, box borders) do not make the prompt stale.
Exit 0 = every lead checked, 2 = anything NOT CHECKED or a bad argument. LIMIT: not run against a real pane, the live KV or wo.py (NOT CHECKED)."""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402
from exit_tick import safe_line  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

LEADS = {"cap": "cap", "stark": "stark", "parker": "parker", "banner": "banner"}
FLOOR, MAX_AGENTS = 15, 30
STAGES = (1, 2, 3, 4)
MAX_ROWS = 20
ESCALATE_AFTER = 2
STALE_SECONDS = 5400            # a tick gap over 90 minutes breaks "consecutive": the nudged count restarts
KV_USER = "lead-nudge"
WO = os.path.expanduser("~/wo/pipeline/wo.py")
COUNT_RE = re.compile(r"(?<![\w-])([0-9]{1,4})/30 agents")
PROMPT_RE = re.compile(r"^\s*[│|]?\s*(?:[>❯])\s*(.*?)\s*[│|]?\s*$")
_KIND = r"\d+\s+(?:shells?|monitors?|agents?|tasks?)\b"
MODE_RE = re.compile(r"^\s*[⏵⏸⏹]+\s*.*\b(?:mode|to manage)\b")                  # mode line: `⏵⏵ auto mode on · 2 shells · ↓ to manage`
COUNTERS_RE = re.compile(r"^\s*%s(?:\s*[,·]\s*%s)*(?:\s*·\s*↓ to manage)?\s*$" % (_KIND, _KIND))      # `2 shells, 1 monitor`
FOOT_RE = re.compile(r"^\s*(?:\?\s+for shortcuts)?\s*(?:[0-9]{1,4}/30 agents)?\s*$")      # the whole line is the hint and/or the count
BORDER_RE = re.compile(r"^[\s\u2500-\u257f=_-]*$")           # box-drawing, dashes, spaces only
PANEL_ROW_RE = re.compile(r"^\s*[●◯○◉◌]\s")               # agent rows, only after a mode line
BUSY_MARKS = ("esc to interrupt",)
LOGIN_MARKS = ("/login", "Not logged in", "Invalid API key")
TEXT = "Start parallel workflows now: one row per agent, at least 15 agents. Rows owed: %s."
SESSION_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}(?::[A-Za-z0-9_.-]{1,32})?")
SUMMARY = "lead-nudge leads=%s not_checked=%s"


class NudgeFailed(Exception):
    pass


def target(sess):
    """tmux -t value in the EXACT-name form (`=cap:`), so tmux never prefix-matches cap-old for cap."""
    name, _, rest = sess.partition(":")
    return "=%s:%s" % (name, rest)


def read_pane(tmux, sess):
    r = subprocess.run([tmux, "capture-pane", "-p", "-t", target(sess)], capture_output=True, timeout=30)
    if r.returncode != 0:
        raise OSError("capture-pane returned %s" % r.returncode)
    return r.stdout.decode("utf-8", "replace")


def judge_pane(text):
    """PURE. pane text -> (count, state), state in idle|busy|typing. Raises ValueError (the caller says NOT CHECKED)."""
    if any(m in text for m in LOGIN_MARKS):
        raise ValueError("pane shows a login prompt (another login)")
    got = COUNT_RE.findall(text)
    if not got:
        raise ValueError("no `N/30 agents` count line in the pane")
    count = int(got[-1])
    if not 0 <= count <= MAX_AGENTS:
        raise ValueError("count %d is not 0..%d" % (count, MAX_AGENTS))
    if any(m in text for m in BUSY_MARKS):
        return count, "busy"
    got = input_line(text)
    if got is None:
        raise ValueError("the pane shows no known prompt shape and no busy mark")
    if stale_prompt(text):
        raise ValueError("the prompt is stale: output lines follow it")
    return count, ("idle" if got == "" else "typing")


def input_line(text):
    """PURE. The text on the last prompt line among the final 8 non-empty lines, or None."""
    lines = [l for l in text.splitlines() if l.strip()][-8:]
    for l in reversed(lines):
        m = PROMPT_RE.match(l)
        if m:
            return m.group(1)
    return None


def _counter_line(l):
    """A shells/monitors/tasks counter line: two or more kinds, or the `↓ to manage` tail. A bare `3 agents` is output."""
    return bool(COUNTERS_RE.match(l)) and ("," in l or "·" in l or "to manage" in l)


def stale_prompt(text):
    """PURE. True when a non-footer line follows the last prompt line (footer = the `N/30 agents` count line,
    `? for shortcuts`, box borders, a shells/agents/tasks counter line, a `⏵` mode line and the agent rows after it). Output after a prompt means the prompt is old."""
    lines = [l for l in text.splitlines() if l.strip()]
    last = None
    for i in range(len(lines) - 1, -1, -1):
        if PROMPT_RE.match(lines[i]):
            last = i
            break
    if last is None:
        return False
    in_panel = False
    for l in lines[last + 1:]:
        if FOOT_RE.match(l) or BORDER_RE.match(l) or _counter_line(l):
            continue
        if MODE_RE.match(l):
            in_panel = True         # the mode line opens the status panel: agent rows follow it
            continue
        if in_panel and PANEL_ROW_RE.match(l):
            continue
        return True
    return False


def _owned(rows, builder):
    for t, r in rows.items():
        if isinstance(t, str) and t.isascii() and t.isdigit() and len(t) <= 7 and t == str(int(t)) and int(t) >= 1 and isinstance(r, dict):
            own = r.get("owner")
            if isinstance(own, str) and own.strip().lower() == builder:
                yield t, r


def rows_unjudged(rows, builder):
    """PURE. Sorted ticket numbers owned by builder whose stage the KV cannot give (no stage_numbering 2, bad stage): NOT CHECKED, never skipped silently."""
    got = []
    for t, r in _owned(rows, builder):
        try:
            kv_ledger.engine_view(r)
        except kv_ledger.NotChecked:
            got.append(t)
    return sorted(got, key=int)


def rows_owed(rows, builder):
    """PURE. KV rows -> sorted ticket numbers (digit strings) at stage 1..4 owned by builder."""
    got = []
    for t, r in rows.items():
        if not (isinstance(t, str) and t.isascii() and t.isdigit() and len(t) <= 7 and t == str(int(t)) and int(t) >= 1 and isinstance(r, dict)):
            continue
        own = r.get("owner")
        if not (isinstance(own, str) and own.strip().lower() == builder):
            continue
        try:
            if kv_ledger.engine_view(r)[0] in STAGES:
                got.append(t)
        except kv_ledger.NotChecked:
            continue
    return sorted(got, key=int)


def nudge_text(tickets):
    if not tickets or not all(t.isascii() and t.isdigit() for t in tickets):
        raise ValueError("a nudge names ticket digits only")
    shown = ", ".join(tickets[:MAX_ROWS])
    if len(tickets) > MAX_ROWS:
        shown += " (+%d more)" % (len(tickets) - MAX_ROWS)
    return TEXT % shown


def type_nudge(tmux, sess, text):
    """screen first: capture, type only on an idle empty prompt; capture again, Enter only when the text sits on the input line. Returns '' or a reason it did not."""
    if judge_pane(read_pane(tmux, sess))[1] != "idle":
        return "pane no longer idle, nothing typed"
    subprocess.run([tmux, "send-keys", "-t", target(sess), "-l", text], check=True, timeout=30)
    got = input_line(read_pane(tmux, sess))
    # the LAST prompt line must start with the nudge and hold nothing before it (an old echo in the scrollback or a human's half-typed words do not pass; a wrapped line is a prefix of the text)
    if got is None or len(got) < 30 or not text.startswith(got):
        raise NudgeFailed("typed text not seen alone on the input line, Enter not sent, text may be left typed")
    subprocess.run([tmux, "send-keys", "-t", target(sess), "Enter"], check=True, timeout=30)
    return ""


def send_jarvis(wo, text):
    if not os.path.exists(wo):
        raise RuntimeError("wo.py missing")
    r = subprocess.run(["python3", wo, "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", text[:900]], cwd=os.path.dirname(wo), capture_output=True, timeout=60)
    if r.returncode != 0 or b"NOT SENT" in (r.stdout or b""):
        raise RuntimeError("send returned %s" % r.returncode)


def load_state(path):
    """{} for no path or a missing file; ValueError/OSError (symlink, folder, bad json, wrong shape) = NOT CHECKED."""
    if not path:
        return {}
    try:
        got = exit_tick._load(path)
    except FileNotFoundError:
        return {}
    except ValueError:
        if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) == 0:
            return {}      # a kill mid-write leaves an empty file: no state, not a stuck run
        raise
    if not isinstance(got, dict):
        raise ValueError("state file is not a json object")
    return got


def clean_state(entry, now):
    """PURE. One lead's stored state -> (nudged int >= 0, escalated bool). Anything odd = 0, False for that lead only; a tick gap over STALE_SECONDS restarts it."""
    if not isinstance(entry, dict):
        return 0, False
    n = entry.get("nudged")
    n = n if type(n) is int and 0 <= n <= 1000 else 0
    esc = entry.get("escalated") is True
    at = entry.get("at")
    if type(at) is not int or abs(at) > 2 ** 53 or not 0 <= now - at <= STALE_SECONDS:      # no usable integer `at` = stale: reset
        return 0, False
    return n, esc


def write_whole(path, data, flags):
    fd = exit_tick.open_regular(path, os.O_WRONLY | os.O_CREAT | flags, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def live_reader():
    kvl = kv_ledger.open_live(by=KV_USER)
    try:
        return kvl.rows(), kvl.failed_lines()
    finally:
        kvl.close()


def main(argv=None, reader=None, out=print, clock=time.time):
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, reader, out, clock)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: lead_nudge_tick crashed (%s), nothing more done" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        return 2


def _main(argv, reader, out, clock):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true", help="type and send for real (default: dry)")
    ap.add_argument("--log")
    ap.add_argument("--state")
    ap.add_argument("--lead", action="append", default=[], metavar="NAME=SESSION")
    ap.add_argument("--tmux", default="tmux")
    ap.add_argument("--wo", default=WO)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    leads = dict(LEADS)
    for item in a.lead:
        name, _, sess = item.partition("=")
        if name not in LEADS or not SESSION_RE.fullmatch(sess):
            out("REFUSED: --lead %r: NAME must be one of %s and SESSION a plain tmux target" % (item[:80], "/".join(LEADS)))
            return 2
        leads[name] = sess
    if len(set(leads.values())) != len(leads):
        out("REFUSED: two leads on one tmux session, one nudge per pane per tick")
        return 2
    live = a.live
    nc = 0
    can_escalate = True
    if live and not a.state:
        nc += 1
        can_escalate = False
        out("NOT CHECKED: --live without --state, escalation to jarvis is off")
    elif live:
        try:
            os.close(exit_tick.open_regular(a.state, os.O_WRONLY | os.O_CREAT, 0o600))
        except (OSError, ValueError) as e:
            nc += 1
            can_escalate = False
            out("NOT CHECKED: state file not writable (%s), escalation to jarvis is off" % type(e).__name__)
    try:
        state = load_state(a.state)
    except (OSError, ValueError, RecursionError) as e:
        out("NOT CHECKED: state file not read (%s), no lead handled" % type(e).__name__)
        out(SUMMARY % (len(leads), len(leads)))
        return 2
    try:
        rows, failed = (reader or live_reader)()
        if not isinstance(rows, dict) or failed:
            raise ValueError("KV rows incomplete or a wrong shape")
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: KV not read (%s), no lead nudged" % type(e).__name__)
        out(SUMMARY % (len(leads), len(leads)))
        return 2
    now = clock()
    stamp = time.strftime("%m-%d %H:%M", time.localtime(now))
    lines, new_state = [], dict(state)
    for lead, sess in leads.items():
        try:
            count, pane = judge_pane(read_pane(a.tmux, sess))
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            nc += 1
            lines.append("%s lead=%s agents=? owed=? nudged=no NOT CHECKED: %s" % (stamp, lead, str(e)[:120] if isinstance(e, ValueError) else "pane unreadable (%s)" % type(e).__name__))
            continue
        owed = rows_owed(rows, lead)
        unj = rows_unjudged(rows, lead)
        if unj:
            nc += 1
        n0, esc0 = clean_state(state.get(lead), now)
        want = bool(owed) and (count < FLOOR or pane == "idle")
        why, nudged, entry = "", False, None
        if not want:
            entry = (0, False)
            why = "no rows owed" if not owed else "count %d at or above %d and pane %s" % (count, FLOOR, pane)
        elif pane != "idle":
            entry = (0, False)      # a busy tick is not a nudged tick ("consecutive" restarts) and is a recovery: escalation re-arms (AP7)
            why = "busy: pane %s, nothing typed" % pane
        elif esc0:
            entry = (n0, True)
            why = "escalated to jarvis already, nothing typed until recovery"
        else:
            text = nudge_text(owed)
            if not live:
                why = "would type: " + text
            else:
                try:
                    bad = type_nudge(a.tmux, sess, text)
                except (NudgeFailed, ValueError, OSError, subprocess.SubprocessError) as e:
                    nc += 1
                    bad = "NOT CHECKED: nudge failed (%s)%s" % (type(e).__name__, ": " + str(e)[:100] if isinstance(e, NudgeFailed) else ", text may be left on the input line")
                nudged, why = (not bad), (bad or "typed")
                if bad:
                    entry = (0, esc0)
        if nudged:
            n, esc = n0 + 1, esc0
            if n >= ESCALATE_AFTER and not esc and can_escalate:
                msg = ("lead_nudge_tick (Wanda tooling): Lead %s is still under the floor after %d nudged ticks: agents %d, rows owed %s. " % (lead, n, count, ", ".join(owed))
                       + "LIMIT: this tool types a fixed nudge only at an idle empty prompt; a pane it could not read is NOT CHECKED and gets no nudge.")
                try:
                    send_jarvis(a.wo, msg)
                    esc, why = True, why + "; escalated to jarvis"
                except Exception as e:      # noqa: BLE001
                    nc += 1
                    why += "; NOT CHECKED: escalation not sent (%s)" % type(e).__name__
            entry = (n, esc)
        elif want and not live and pane == "idle" and not esc0 and n0 + 1 >= ESCALATE_AFTER:
            why += "; would send jarvis one message"
        if entry is not None:
            new_state[lead] = {"nudged": entry[0], "escalated": entry[1], "at": int(now)}
            if live and a.state:        # per lead, right after its send: a later crash keeps this lead's state
                try:
                    write_whole(a.state, json.dumps(new_state).encode(), os.O_TRUNC)
                except (OSError, ValueError) as e:
                    nc += 1
                    out("NOT CHECKED: state not written (%s)" % type(e).__name__)
        if unj:
            why += "; NOT CHECKED: %d row(s) not judged (no stage_numbering 2 or bad stage): %s" % (len(unj), ",".join(unj[:MAX_ROWS]) + (" (+%d more)" % (len(unj) - MAX_ROWS) if len(unj) > MAX_ROWS else ""))
        lines.append("%s lead=%s agents=%d owed=%s nudged=%s %s" % (stamp, lead, count, ",".join(owed) or "-", "yes" if nudged else "no", why))
    for l in lines:
        out(l)
    if live:
        try:
            if a.log:
                write_whole(a.log, ("\n".join(safe_line(l) for l in lines) + "\n").encode(), os.O_APPEND)
            if a.state:
                write_whole(a.state, json.dumps(new_state).encode(), os.O_TRUNC)    # final write kept: also covers a lead with no entry change
        except (OSError, ValueError) as e:
            nc += 1
            out("NOT CHECKED: log or state not written (%s)" % type(e).__name__)
    out(SUMMARY % (len(leads), nc))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
