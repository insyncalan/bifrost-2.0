"""P1 wiring: the decide function that connects Dum-E's gateway (bifrost/dume.py, P1) to the state engine (bifrost/decider.py, P2).
Give it to the gateway: Gateway(path, decide=engine_gate.decide). The P1 stand-in (dume.fold) stays the gateway's default until the switch is ordered.

An event whose kind is a row of rules/transitions.json is a MOVE: the engine decides it. Its no (no row for this state and event) is dume.Refused, so the
gateway lists the event in `rejected` and writes nothing else. An event of any other kind is a RECORD (a measure, an order, an escalation line): it is
written and the ticket's state stays as it was; for a ticket the ledger does not have it is refused. The stage an envelope names is never a move.
A Node that is not the pinned version raises decider.WrongNode: the gateway refuses the event and writes nothing.

The ticket's stored state keeps the engine's own state under "engine" ({state, work, done_check_failed}); the gateway's columns are made from it:
"4R" is stage 4 with sub_state "rework", "REV" is stage 7, a failed done check is sub_state "done_check_failed".
LIMITS: a ticket state without "engine" (written by the stand-in) is refused, not converted: rebuild the ledger with this function. The engine is given
the event body as it is; a fact the row needs (result, reason, route, actor) must be in the body. One Node call a move (and one for its version)."""
import json
from pathlib import Path

from . import decider, dume

RULES = Path(__file__).resolve().parents[2] / "rules" / "transitions.json"
_STAGE = {"4R": (4, "rework"), "REV": (7, None)}


def moves(path=None):
    """The event kinds the transition list decides."""
    return {row["event"] for row in json.loads(Path(path or RULES).read_text(encoding="utf-8"))["rows"]}


def columns(engine):
    """The engine's state -> (stage, sub_state, work_state) as the ledger keeps them."""
    name = str(engine["state"])
    stage, sub = _STAGE[name] if name in _STAGE else (int(name), None)
    return stage, sub or ("done_check_failed" if engine.get("done_check_failed") else None), engine.get("work") or "active"


def decide(state, env):
    """The gateway's decide(state, envelope): -> the state after the event, or dume.Refused."""
    body, eid = env["event"], dume.event_id(env)[:120]
    if state is not None and not isinstance(state.get("engine"), dict):
        raise dume.Refused(f"event {eid!r}: the stored state of ticket {str(env['ticket'])[:40]} was not written by the state engine: rebuild the ledger with it: refused, nothing was written")
    if body["kind"] not in moves():
        if state is None:
            raise dume.Refused(f"event {eid!r}: {body['kind'][:60]} is a record and the ledger has no ticket {str(env['ticket'])[:40]}: refused, nothing was written")
        return dict(dume.fold(state, dict(env, stage=None, event={"kind": body["kind"]})), engine=state["engine"])
    answer = decider.decide(state["engine"] if state else None, dict({k: v for k, v in body.items() if k != "kind"}, type=body["kind"]))
    if not answer.get("ok"):
        raise dume.Refused(f"event {eid!r}: {answer.get('refused')}: refused, nothing was written")
    after = dume.fold(state, dict(env, stage=None))                  # the head, the hold and who it is escalated to, as the stand-in keeps them
    stage, sub, work = columns(answer["state"])
    if state is None or stage != after["stage"]:
        after["since"] = env["ts"]
    after.update(stage=stage, sub_state=sub, work_state=work, engine=answer["state"])
    return after
