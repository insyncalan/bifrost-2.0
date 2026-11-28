"""P2: the Python side of the state engine. One `node decide.mjs` call per decision (or one per batch); no worker, no state kept.
The stored state is {state, work, done_check_failed} (None = no ticket yet). The pinned Node version is read from .nvmrc and checked before every run:
any other version raises WrongNode, nothing is run. A refusal is an answer (ok False), never an exception; the stored state stays as it was."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XDIR = ROOT / "engine" / "xstate"
WORKER_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "BIFROST_TRANSITIONS")


class WrongNode(RuntimeError):
    pass


def pinned_node():
    return (ROOT / ".nvmrc").read_text().strip()


def _env():
    import os
    return {k: v for k, v in os.environ.items() if k in WORKER_ENV}


def check_node(env=None):
    want = pinned_node()
    got = subprocess.run(["node", "--version"], capture_output=True, text=True, env=env or _env(), timeout=20).stdout.strip()
    if got != "v" + want:
        raise WrongNode("node %s is not the pinned v%s (.nvmrc)" % (got or "not found", want))


def _call(req):
    env = _env()
    check_node(env)
    p = subprocess.run(["node", "decide.mjs"], cwd=XDIR, input=json.dumps(req), capture_output=True, text=True, env=env, timeout=60)
    try:
        ans = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError("decide.mjs gave no answer: " + p.stderr[:500])
    if "error" in ans:
        raise RuntimeError("decide.mjs: " + ans["error"])
    return ans


def decide(state, event):
    """-> {'ok': True, 'state', 'row', 'effects', 'outside_pipeline'} or {'ok': False, 'refused', 'state'}."""
    return _call({"state": state, "event": event})


def decide_batch(state, events):
    """-> {'results': [one answer per event], 'state': the last stored state}; the same answers as one call per event."""
    return _call({"state": state, "events": events})


OWNER_ROLE = "owner"          # the one word the pickup rule is written in: the role that may pick up, and the word a relay quote must contain
DELEGATE_ROLE = "delegate"    # the role that may relay the owner's pickup


def pickup_event(actor, relay_by=None, quote=None):
    """PICKUP_REQUESTED only from the owner, or from a delegate relay (relay_by) whose non-empty quote contains the owner word. Anything else -> ValueError (nothing is sent)."""
    if actor == OWNER_ROLE:
        return {"type": "PICKUP_REQUESTED", "actor": OWNER_ROLE}
    if relay_by == DELEGATE_ROLE and quote and re.search(r"(?i)\b%s\b" % re.escape(OWNER_ROLE), quote):
        return {"type": "PICKUP_REQUESTED", "actor": OWNER_ROLE, "relay_by": DELEGATE_ROLE, "quote": quote.strip()}
    raise ValueError("pickup needs the %s, or a %s relay whose quote names the %s" % (OWNER_ROLE, DELEGATE_ROLE, OWNER_ROLE))


LEDGER_OF = {OWNER_ROLE: "Alan", DELEGATE_ROLE: "Jarvis"}      # the ledger role that signs for each pickup word (roles.py LEDGER_ROLES); the row T38 lists exactly these two


def ledger_pickup_event(actor, relay_by=None, quote=None):
    """pickup_event with the actor set to the ledger role the rows read (the owner word and the delegate word are not ledger roles)."""
    ev = pickup_event(actor, relay_by, quote)
    return dict(ev, actor=LEDGER_OF[relay_by if "relay_by" in ev else actor])
