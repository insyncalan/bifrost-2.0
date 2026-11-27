"""P1-07 and P1-08: what the hourly run does for the ledger itself, after the drift job.
P1-07: once per hour (state["selfcheck"]["hour"]) ledger_check.selfcheck recomputes every ticket from its events and compares (read only). Code 0: one stdout line "self-check OK: ..." (nothing in the shadow file), no alert.
Code 1: one ALERT per problem set (state["selfcheck"]["told"] is its hash; told again when the set changes or after a clean hour). Code 2: a SELFCHECK line "NOT CHECKED: ...", never OK, no alert.
P1-08: Gateway.watch(now) each hour; its own watch_state tells an old queue once, and an alert that failed to send is raised there, rolled back, and comes again at the next hour.
LIMIT: the only alert path of the hourly run is emit (the shadow file); the watch text says 'for the head'. Delivery of that file to Wanda is not built here and not traced."""
import hashlib
import json

from . import ledger_check

HOUR = 3600


def run(gw, ledger_path, state, now, emit, say=print):
    """-> the NOT CHECKED text of a step that failed (a list, empty when every step ran). Writes only to state and emit."""
    hour, st, failed = int(now) // HOUR, state.setdefault("selfcheck", {}), []
    if not ledger_path:      # not configured: the check cannot start; stderr only (the returned text), never OK, nothing in the shadow file
        failed.append("NOT CHECKED: ledger self-check not configured (no ledger path given)")
    elif st.get("hour") != hour:
        st["hour"] = hour
        r = ledger_check.selfcheck(ledger_path)
        if r["code"] == 2:
            emit({"kind": "SELFCHECK", "hour": hour, "line": "NOT CHECKED: " + "; ".join(r["lines"])})
        elif r["code"] == 0:
            st.pop("told", None)
            say("self-check OK: " + r["lines"][0])      # a clean hour is a stdout line, not a shadow record: the shadow file holds only what needs a reader
        else:
            told = hashlib.sha256(json.dumps(r["lines"]).encode()).hexdigest()
            if st.get("told") != told:
                st["told"] = told
                emit({"kind": "ALERT", "key": f"selfcheck:{told[:12]}", "hour": hour, "line": "Dum-E ledger self-check found a problem: " + "; ".join(r["lines"])})
    try:
        gw.watch(now)
    except Exception as e:      # an alert that could not be sent: watch rolled back, so it comes again next hour
        failed.append(f"NOT CHECKED: queue watch failed ({e}); it is tried again next hour")
    return failed
