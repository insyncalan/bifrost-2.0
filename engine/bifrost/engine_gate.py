"""P1 wiring: the decide function that connects Dum-E's gateway (bifrost/dume.py, P1) to the state engine (bifrost/decider.py, P2).
Give it to the gateway: Gateway(path, decide=engine_gate.decide). The P1 stand-in (dume.fold) stays the gateway's default until the switch is ordered.

An event whose kind is a row of rules/transitions.json is a MOVE: the engine decides it. Its no (no row for this state and event) is dume.Refused, so the
gateway lists the event in `rejected` and writes nothing else. An event of any other kind is a RECORD (a measure, an order, an escalation line): it is
written and the ticket's state stays as it was; for a ticket the ledger does not have it is refused. An outside-pipeline fact (envelope outside_pipeline true) for a ticket with no state is the one exception: decide returns None, the gateway writes the event row
with the flag and makes no ticket_state (P2-07). The stage an envelope names is never a move.
Who sent an event is the role of its envelope: the engine is given that as the event's actor, never a name typed in the body.
An engine that cannot answer (a Node that is not the pinned version, no answer in time, a transition list that cannot be read) raises dume.Unavailable:
nothing is written, nothing is listed in `rejected`, a queued item stays pending.

The ticket's stored state keeps the engine's own state under "engine" ({state, work, done_check_failed}) and the row and outside_pipeline of its last move;
the gateway's columns are made from the engine's state alone: "4R" is stage 4 with sub_state "rework", "REV" is stage 7, a failed done check is sub_state
"done_check_failed"; hold and escalated_to are kept only while the engine says hold or escalated.
LIMITS: a ticket state without "engine" (written by the stand-in) is refused, not converted: rebuild the ledger with this function. A fact a row needs
(result, reason, route, stop) must be in the event body; a result at the top of the envelope is not read. The engine's outside_pipeline is kept in the
stored state, not in the event row (the gateway writes that column from the envelope). Rebuild and the self-check raise dume.Unavailable when the engine
is not there, and raise when a rule change refuses an event the log holds. Two Node calls a move (the version, the decision): slow for a long rebuild.
What the transition list itself decides is not judged here (a body that says github_fact is recorded with no row; the done-check flag stays after a revert;
no row leads out of escalated)."""
import json
import os
import subprocess
from pathlib import Path

from . import decider, dume, epic_gate

RULES = Path(__file__).resolve().parents[2] / "rules" / "transitions.json"
_STAGE = {"4R": (4, "rework"), "REV": (7, None)}


def moves():
    """The event kinds the transition list decides (the same file the engine reads: BIFROST_TRANSITIONS, or rules/transitions.json)."""
    path = os.environ.get("BIFROST_TRANSITIONS") or RULES
    try:
        return {row["event"] for row in json.loads(Path(path).read_text(encoding="utf-8"))["rows"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise dume.Unavailable(f"the transition list {path} cannot be read ({type(e).__name__})") from e


def columns(engine):
    """The engine's state -> (stage, sub_state, work_state) as the ledger keeps them."""
    name = str(engine["state"])
    stage, sub = _STAGE[name] if name in _STAGE else (int(name), None)
    return stage, sub or ("done_check_failed" if engine.get("done_check_failed") else None), engine.get("work") or "active"


def decide_for(epics):
    """P7-14: decide with the epic gate on. epics: [{epic, parts:[{row}]}] (the --epics shape of P8-18). The gateway hands it its ledger lookup (needs_ledger); with none, the gate is off."""
    def d(state, env, stage_of=None):
        return decide(state, env, epics, stage_of)
    d.needs_ledger = True
    return d


def decide(state, env, epics=None, stage_of=None):
    """The gateway's decide(state, envelope): -> the state after the event, or dume.Refused (the event's fault) or dume.Unavailable (the engine's)."""
    body, eid, ts = env["event"], dume.event_id(env)[:120], env["ts"]
    if state is not None and not isinstance(state.get("engine"), dict):
        raise dume.Refused(f"event {eid!r}: the stored state of ticket {str(env['ticket'])[:40]} was not written by the state engine: rebuild the ledger with it: refused, nothing was written")
    if state is None and env.get("outside_pipeline") is True:
        return None       # P2-07 (design: outside activity is always recorded, never refused): the gateway writes the event row with its flag and makes no ticket state
    after = dict(state) if state else {"stage": 0, "sub_state": None, "work_state": "active", "head": None, "since": ts, "hold": None, "escalated_to": None}
    if env.get("head"):
        after["head"] = env["head"]
    if body["kind"] not in moves():
        if state is None:
            raise dume.Refused(f"event {eid!r}: {body['kind'][:60]} is a record and the ledger has no ticket {str(env['ticket'])[:40]}: refused, nothing was written")
        return after
    if stage_of is not None:
        no = epic_gate.refusal(env["ticket"], ((state or {}).get("seed") or {}).get("title"), body["kind"], body, state["engine"]["state"] if state else None, epics, stage_of)
        if no:
            raise dume.Refused(f"event {eid!r}: {no}: refused, nothing was written")
    try:
        answer = decider.decide(state["engine"] if state else None, dict({k: v for k, v in body.items() if k != "kind"}, type=body["kind"], actor=env["role"]))
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:      # decider.WrongNode is a RuntimeError
        raise dume.Unavailable(f"the state engine did not answer: {type(e).__name__}: {str(e)[:300]}") from e
    if not answer.get("ok"):
        raise dume.Refused(f"event {eid!r}: {answer.get('refused')}: refused, nothing was written")
    stage, sub, work = columns(answer["state"])
    if state is None or stage != after["stage"]:
        after["since"] = ts
    was = state["work_state"] if state else None
    hold = (after.get("hold") if was == "hold" else None) or {"actor": env["role"], "reason": body.get("reason"), "since": ts}
    to = (answer.get("effects") or {}).get("to") or (after.get("escalated_to") if was == "escalated" else None)
    after.update(stage=stage, sub_state=sub, work_state=work, hold=hold if work == "hold" else None, escalated_to=to if work == "escalated" else None,
                 engine=answer["state"], row=answer.get("row"), outside_pipeline=bool(answer.get("outside_pipeline")))
    return after
