"""What every module shares and the engine used to hold: the refusal, the stage names, the gate order and the fallback numbers.
The engine itself is the XState machine (xstate/), generated from the nine ruleset files; the old Python engine.py is in archive/engine-py-24-11/ (kept, not deleted).
The numbers below are only the fallback for a name a gate file does not carry (the gate files win: scheduler.file_timers, xstate/generate.mjs)."""
import os
import urllib.parse

from .roles import ROLES  # noqa: F401  (re-exported: the roles are Wanda's roles.py)


def ro_uri(path):
    """The sqlite `file:` URI of a path, without a query: the caller adds `?mode=ro` (and `&immutable=1`). The absolute path is percent-escaped ('/' kept), so a ?, # or % in
    a folder or file name is part of the path and not the start of the query or fragment. Lives here because common.py imports only roles.py: ledger_check, cutover, seed and
    tools/cutover_day.py can all import it with no cycle."""
    return "file:" + urllib.parse.quote(os.path.abspath(path))

# Folded 24-11 (Alan, Wanda M17922): old 5 "Reads passed" and old 6 "Merge ready" are ONE stage, id 5 "Ready to merge". Id 6 is retired, never reused;
# Renumbered 24-11 (Human, via Wanda M18014): 0 Backlog, 1 Ready to build, 2 Building, 3 PR open, 4 In reads, 5 Ready to merge, 6 Merged, 7 Released: eight stages, no hole.
# The old ledger's ids (0 to 8, with 5 and 6 apart, 7 Merged, 8 Released) are kept on the IMPORT side only (importer.py, the MIGRATED event): see OLD_STAGE_NAMES.
STAGE_NAMES = {0: "Backlog", 1: "Ready to build", 2: "Building", 3: "PR open", 4: "In reads", 5: "Ready to merge", 6: "Merged", 7: "Released"}
OLD_STAGE_NAMES = {0: "Ticket review", 1: "Not started", 2: "Building", 3: "PR open", 4: "In reads", 5: "Reads passed", 6: "Merge ready", 7: "Merged", 8: "Released"}
RETIRED_STAGES = ()      # the id 6 retired by the fold is reused (Merged) since the renumber
GATE_ORDER = ("LINT", "BUILDER", "CI_SCAN", "PT_MAP_CI", "READ", "MERGE_ARGOS", "DONE", "TAG")
CONFIG = {
    "required_checks": ["Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards"],
    "required_at_merge": ["Scan"],
    "size_band": {"normal_under": 400, "split_over": 800},
    "timers": {"stage0_assign_after_h": 4, "check_every_h": 4, "alert_after_h": 8, "super_alert_after_h": 12, "balance_every_h": 4,
               "deep_dive_every_h": 6, "release_builder_after_idle_h": 2, "cut_alert_after_h": 6, "stage1_escalate_after_h": 4},
}


def view(state):
    """The ticket context inside a stored state (an XState persisted snapshot has it under `context`; the older engine's state IS the context)."""
    return state["context"] if state and "context" in state and "status" in state else state


def work_state_of(state):
    """A stored state's work_state; a state stored before the field existed reads as hold when it is held, else queued."""
    return state.get("work_state") or ("hold" if state.get("held") else "queued")


def work_text(state):
    """8.6 (design 10.2): "Stage · work-state" with the reason, as every report and the read API show it, e.g. "2 Building · hold (Head, waits for the push, waits #1602 push)".
    A hold names who and why (and the wait beside it), a wait names its target: a held or waiting row is never "no output". A stage no table names is shown as its number."""
    ws, held, wait = work_state_of(state), state.get("held") or {}, state.get("waiting_on") or {}
    why = ""
    if ws == "hold":
        why = f" ({held.get('by') or 'no role recorded'}, {held.get('why') or held.get('reason') or 'no reason recorded'}" + (f", waits {wait.get('target')}" if wait else "") + ")"
    elif ws == "waiting_on":
        why = f" {wait.get('target')}"
    st = state.get("stage")
    return f"{st} {STAGE_NAMES.get(st, 'no such stage') if isinstance(st, int) else 'no stage recorded'} · {ws}{why}"


def pin_text(state, now=None):
    """4.4: what a report says of a pin, "" when there is none. `now` (seconds, from the caller: nothing here reads a clock) lets it say EXPIRED. A pin that is past its
    expiry is still a pin until it is removed by an event: it is shown, never dropped."""
    import datetime
    p = state.get("pinned")
    if not p:
        return ""
    e = p.get("expires")
    try:
        until = "no expiry" if e is None else "until " + datetime.datetime.fromtimestamp(e, datetime.timezone(datetime.timedelta(hours=4))).strftime("%d-%m-%Y %H:%M Dubai")
    except (ValueError, OverflowError, OSError):                            # a year no calendar has: the report still comes out
        until = f"until {e} s"
    return f" [PINNED by {p.get('owner') or 'no role recorded'}: {p.get('reason') or 'no reason recorded'}; {until}{', EXPIRED' if e is not None and now is not None and now >= e else ''}]"


def done_void(state):
    """2.10 (Jarvis 26-11 08:38): the flag 'done-check void: <BODY_EDITED|SCOPE_CHANGE> at <time>' of a merged or released row, None when there is none."""
    return ((state.get("flags") or {}).get("done_void") or {}).get("text")


def void_text(state):
    """2.10: what every report line says of the flag, "" when there is none (as pin_text)."""
    v = done_void(state)
    return f" · {v}" if v else ""


JS_SPACE = "\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"      # what the machine's trim() takes off (str.strip() differs)


def kept_text(text):
    """A reason as the machine keeps it (core.mjs: trim, then the first 500 characters)."""
    return str(text).strip(JS_SPACE)[:500]


def frozen_at(state):
    """R2 (ALAN 25-11 12:47, FINAL): where the ticket is stopped (the mark of ledger.rebuild: its log does not fold), None when it is not. `state`: the context."""
    return next((x["text"] for x in state.get("rule_changed") or [] if x.get("what") == "frozen"), None)


class Rejected(Exception):
    """An event the machine refused: nothing was changed. `reason` is the plain sentence."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
