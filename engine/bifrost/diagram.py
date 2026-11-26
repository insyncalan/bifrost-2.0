"""Item 1.8 evidence: the stage diagram, generated from the ruleset files (never drawn by hand). Output: Mermaid state diagram text.
Run: python3 -m bifrost.diagram > diagrams/stages.mmd"""
import sys

from . import common as eng
from . import rulesets as rsmod


def mermaid(rs=None):
    rs = rs or rsmod.load_all()
    out = ["stateDiagram-v2"]
    for i, n in sorted(eng.STAGE_NAMES.items()):
        out.append(f'    S{i}: "{i} {n}"')
    for g in eng.GATE_ORDER:
        r = rs[g]
        a, b = r["stage_from"], r["stage_to"]
        if a != b:
            who = "/".join(r["signed_by_roles"]) or "derived"
            out.append(f"    S{a} --> S{b}: {g} ({who})")
    out.append("    %% voids: dashed in the picture, each line of a voided_by list")
    for g in eng.GATE_ORDER:
        r = rs[g]
        top = max(r["stage_from"], r["stage_to"])
        for v in r["voided_by"]:
            to = top if v["to_stage"] == "stays" else v["to_stage"]
            out.append(f"    S{top} --> S{to}: void by {v['event']} [{g}]")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(mermaid())
