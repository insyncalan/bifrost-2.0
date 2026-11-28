"""The one door to the state engine: Python runs `node decide.mjs` once per decision (or once per batch, for a replay) and reads one JSON answer.
No daemon, no state kept here: every call carries the stored state and the answer replaces it. Standard library only."""
import json
import os
import subprocess
from pathlib import Path

XDIR = Path(__file__).resolve().parent.parent / "xstate"
ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TZ", "BIFROST_TRANSITIONS")        # what node is given of this process's environment: no secret reaches it
TIMEOUT = 30


class EngineError(RuntimeError):
    """node is missing, is not the pinned version, or gave no answer. Nothing was decided."""


def _run(req):
    env = {k: v for k, v in os.environ.items() if k in ENV_KEEP}
    try:
        p = subprocess.run(["node", "decide.mjs"], cwd=XDIR, input=json.dumps(req), capture_output=True, text=True, env=env, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EngineError(f"decide.mjs did not run: {e}") from e
    try:
        ans = json.loads(p.stdout)
    except ValueError:
        raise EngineError(f"decide.mjs gave no answer (exit {p.returncode}): {p.stderr.strip()[:300]}") from None
    if p.returncode or "error" in ans:
        raise EngineError(ans.get("error", f"decide.mjs exit {p.returncode}"))
    return ans


def decide(state, event):
    """-> {ok, state, row, effects, outside_pipeline} or {ok: False, refused, state}. `state` is None for a ticket that does not exist yet."""
    return _run({"state": state, "event": event})


def decide_batch(state, events):
    """A replay in one call. -> (the answer for each event, the final state). A refused event leaves the state as it was and the rest go on."""
    ans = _run({"state": state, "events": list(events)})
    return ans["results"], ans["state"]
