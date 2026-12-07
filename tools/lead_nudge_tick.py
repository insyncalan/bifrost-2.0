#!/usr/bin/env python3
"""lead_nudge_tick (Row 2203): every 30 minutes, per builder lead (cap, stark, parker, banner), read the lead's tmux pane (screen first) and the KV, and WAKE a lead that owes rows.

    python3 tools/lead_nudge_tick.py [--live] [--log FILE] [--state FILE] [--lead NAME=SESSION ...] [--tmux PATH] [--wo PATH]

Leads: LEADS maps builder (the KV `owner`) -> tmux target. Default cap=cap stark=stark parker=parker banner=banner; replace one with --lead cap=SESSION[:win.pane] (NAME must be one of the four).
The lead's own count line is the live count: `<N>/30 agents` in the pane (floor 15). Rows owed = KV rows at engine stage 1..4 (kv_ledger.engine_view) whose owner is the builder.
Nudge when rows are owed AND (count < 15 OR the pane is idle at an empty prompt). TYPE only when the pane shows an idle prompt with an EMPTY input line (shapes: `>`, `❯` or a boxed `│ > │` as the last prompt line,
no `esc to interrupt` on the screen). A busy pane or a half-typed input line is logged `busy` and never typed into. A pane with neither a prompt nor a busy mark, a missing count, a count outside 0..30,
a login prompt (/login, Not logged in: another login), an unreadable pane or KV is NOT CHECKED for that lead: no nudge, the others are still read.
The ONLY tmux calls (argv list, no shell): `capture-pane -p -t S` (before every send-keys), `send-keys -t S -l TEXT` (the one fixed text, ticket digits only), `send-keys -t S Enter` (after a second capture shows the text on the input line).
After 2 consecutive nudged ticks with the lead not recovered: ONE message to jarvis by wo.py (`send --from wanda --lead jarvis --no-gh`), then silence until recovery (no rows owed, or count >= 15 and the pane not idle).
Dry is the default: it prints what it would type or send and writes nothing (no pane write, no message, no log, no state). --live is explicit. --log is appended one line per lead per tick; --state is a JSON file written whole;
both must be regular files (a symlink or folder = NOT CHECKED, nothing written).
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
KV_USER = "lead-nudge"
WO = os.path.expanduser("~/wo/pipeline/wo.py")
COUNT_RE = re.compile(r"(?<![\w-])([0-9]{1,4})/30 agents")
PROMPT_RE = re.compile(r"^\s*[│|]?\s*(?:[>❯])\s*(.*?)\s*[│|]?\s*$")
BUSY_MARKS = ("esc to interrupt",)
LOGIN_MARKS = ("/login", "Not logged in", "Invalid API key")
TEXT = "Start parallel workflows now: one row per agent, at least 15 agents. Rows owed: %s."
SUMMARY = "lead-nudge leads=%s not_checked=%s"


def read_pane(tmux, sess):
    r = subprocess.run([tmux, "capture-pane", "-p", "-t", sess], capture_output=True, timeout=30)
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
    lines = [l for l in text.splitlines() if l.strip()][-8:]
    for l in reversed(lines):
        m = PROMPT_RE.match(l)
        if m:
            return count, ("idle" if m.group(1) == "" else "typing")
    raise ValueError("the pane shows no known prompt shape and no busy mark")


def rows_owed(rows, builder):
    """PURE. KV rows -> sorted ticket numbers (digit strings) at stage 1..4 owned by builder."""
    got = []
    for t, r in rows.items():
        if not (isinstance(t, str) and t.isascii() and t.isdigit() and len(t) <= 7 and isinstance(r, dict)):
            continue
        own = r.get("owner")
        if not (isinstance(own, str) and own.strip().lower() == builder):
            continue
        try:
            if kv_ledger.engine_view(r)[0] in STAGES:
                got.append(t)
        except kv_ledger.NotChecked:
            continue
    return sorted(got, key=int)[:MAX_ROWS]


def nudge_text(tickets):
    if not tickets or not all(t.isascii() and t.isdigit() for t in tickets):
        raise ValueError("a nudge names ticket digits only")
    return TEXT % ", ".join(tickets)


def type_nudge(tmux, sess, text):
    """screen first: capture, type only on an idle empty prompt; capture again, Enter only when the text sits on the input line. Returns '' or a reason it did not."""
    if judge_pane(read_pane(tmux, sess))[1] != "idle":
        return "pane no longer idle, nothing typed"
    subprocess.run([tmux, "send-keys", "-t", sess, "-l", text], check=True, timeout=30)
    after = read_pane(tmux, sess)
    if text[:30] not in after:
        return "typed text not seen on the input line, Enter not sent"
    subprocess.run([tmux, "send-keys", "-t", sess, "Enter"], check=True, timeout=30)
    return ""


def send_jarvis(wo, text):
    if not os.path.exists(wo):
        raise RuntimeError("wo.py missing")
    r = subprocess.run(["python3", wo, "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", text[:900]], cwd=os.path.dirname(wo), capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("send returned %s" % r.returncode)


def load_state(path):
    """{} for no path or a missing file; ValueError/OSError (symlink, folder, bad json, wrong shape) = NOT CHECKED."""
    if not path:
        return {}
    try:
        got = exit_tick._load(path)
    except FileNotFoundError:
        return {}
    if not isinstance(got, dict):
        raise ValueError("state file is not a json object")
    return got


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
        if name not in LEADS or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", sess):
            out("REFUSED: --lead %r: NAME must be one of %s and SESSION a plain tmux target" % (item[:80], "/".join(LEADS)))
            return 2
        leads[name] = sess
    live = a.live
    nc = 0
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
    stamp = time.strftime("%m-%d %H:%M", time.localtime(clock()))
    lines, new_state = [], dict(state)
    for lead, sess in leads.items():
        try:
            count, pane = judge_pane(read_pane(a.tmux, sess))
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            nc += 1
            lines.append("%s lead=%s agents=? owed=? nudged=no NOT CHECKED: %s" % (stamp, lead, str(e)[:120] if isinstance(e, ValueError) else "pane unreadable (%s)" % type(e).__name__))
            continue
        owed = rows_owed(rows, lead)
        want = bool(owed) and (count < FLOOR or pane == "idle")
        why, nudged = "", False
        if not want:
            new_state[lead] = {"nudged": 0, "escalated": False}
            why = "no rows owed" if not owed else "count %d at or above %d and pane %s" % (count, FLOOR, pane)
        elif pane != "idle":
            why = "busy: pane %s, nothing typed" % pane
        else:
            text = nudge_text(owed)
            if not live:
                why = "would type: " + text
            else:
                bad = type_nudge(a.tmux, sess, text)
                nudged, why = (not bad), (bad or "typed")
        if nudged:
            st = state.get(lead) if isinstance(state.get(lead), dict) else {}
            n = int(st.get("nudged", 0) or 0) + 1
            esc = bool(st.get("escalated"))
            if n >= ESCALATE_AFTER and not esc:
                msg = "Lead %s still under the floor or idle after %d nudged ticks: agents %d, rows owed %s. Not woken." % (lead, n, count, ", ".join(owed))
                try:
                    send_jarvis(a.wo, msg)
                    esc, why = True, why + "; escalated to jarvis"
                except Exception as e:      # noqa: BLE001
                    nc += 1
                    why += "; NOT CHECKED: escalation not sent (%s)" % type(e).__name__
            new_state[lead] = {"nudged": n, "escalated": esc}
        elif want and not live:
            st = state.get(lead) if isinstance(state.get(lead), dict) else {}
            if int(st.get("nudged", 0) or 0) + 1 >= ESCALATE_AFTER and not st.get("escalated"):
                why += "; would send jarvis one message"
        lines.append("%s lead=%s agents=%d owed=%s nudged=%s %s" % (stamp, lead, count, ",".join(owed) or "-", "yes" if nudged else "no", why))
    for l in lines:
        out(l)
    if live:
        try:
            if a.log:
                write_whole(a.log, ("\n".join(safe_line(l) for l in lines) + "\n").encode(), os.O_APPEND)
            if a.state:
                write_whole(a.state, json.dumps(new_state).encode(), os.O_TRUNC)
        except (OSError, ValueError) as e:
            nc += 1
            out("NOT CHECKED: log or state not written (%s)" % type(e).__name__)
    out(SUMMARY % (len(leads), nc))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
