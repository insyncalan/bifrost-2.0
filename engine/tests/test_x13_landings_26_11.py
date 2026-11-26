"""X.13 (Wanda 26-11 06:22, WO-M22564 item 8): the machine's diagram (diagrams/stages-xstate.mmd, from xstate/diagram.mjs) draws every landing the machine makes, or names it as a stated LIMIT in its head.
The landings are the ones the probe of agents-25-11/r4-diag found undrawn (`node rd/fuzz.mjs 1 60 30`, re-run on c8a46f0 and b4a66b6 26-11): its shortest logged stream of each is in fixtures/x13_probe_landings_26_11.json and is
replayed here through the machine (xstate/machine.mjs step(), the notify of each void line read as the diagram and the probe read it). Each landing must be drawn by a fresh generation (the same from, to, event, the event sent and
the same gates) or be named on a `%% LIMIT not drawn:` line of its head.
READINGS: a landing is (from, to, the void event, the event sent, the gates whose line it fired, or "no line": a void event that moved the row by its own rule), as diagram.mjs:96-100 and the probe define it.
LIMIT: only the five landings the probe found; the probe is one short fuzz (seed 1, 60 streams of 30), not a proof that no other landing is undrawn. The plan box's copy of the LIMIT list is not read here."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = json.loads((Path(__file__).resolve().parent / "fixtures" / "x13_probe_landings_26_11.json").read_text(encoding="utf-8"))
EDGE = re.compile(r"    S(\d) --> S(\d): void by (\w+) \[([A-Z_/]+|no line)\](?: from ([A-Z_]+)(?: \([^()]+\))?)?(?: on a row (.+))?")
LIMIT = re.compile(r"    %% LIMIT not drawn: S(\d) --> S(\d) by (\w+) \[([A-Z_/]+|no line)\] from ([A-Z_]+): .+")

# the machine, stepped on each stream; what the last event fires is read from the notify of each void line (diagram.mjs:10-16)
REPLAY = r"""
import { buildMachine, step } from "./machine.mjs";
import { loadRulesets, RULESETS_DIR } from "./generate.mjs";
import { GATE_ORDER } from "./core.mjs";
import fs from "fs";
const built = buildMachine(loadRulesets(RULESETS_DIR)), { config } = built;
let fired = new Set(); const names = new Set();
for (const g of GATE_ORDER) for (const [ev, v] of Object.entries(config.gates[g].voids)) { names.add(ev); const n = v.notify; Object.defineProperty(v, "notify", { get() { fired.add(`${ev}|${g}`); return n; } }); }
const out = [];
for (const events of JSON.parse(fs.readFileSync(0, "utf8"))) {
  let snap = null, ts = 1700000000, got = null;
  for (const [i, [by, e]] of events.entries()) {
    fired = new Set(); const from = snap ? snap.context.stage : null;
    const r = step(built, snap, by, e, ts + 60);
    if (r.refusal) { if (i === events.length - 1) got = { refused: r.refusal }; continue; }
    const to = r.snapshot.context.stage, gates = {};
    for (const f of fired) { const [ev, g] = f.split("|"); (gates[ev] ||= []).push(g); }
    if (!fired.size && from !== null && to !== from && names.has(e.kind)) gates[e.kind] = ["no line"];
    if (i === events.length - 1) got = { from, to, sent: e.kind, gates: Object.fromEntries(Object.entries(gates).map(([k, v]) => [k, v.join("/")])) };
    snap = r.snapshot; ts += 60;
  }
  out.push(got);
}
process.stdout.write(JSON.stringify(out));
"""


def node(args, stdin=None):
    p = subprocess.run(["node", *args], cwd=ROOT / "xstate", input=stdin, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-800:]
    return p.stdout


class Landings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.landed = json.loads(node(["--input-type=module", "-e", REPLAY], json.dumps([x["events"] for x in PROBE["landings"]])))
        cls.text = node(["diagram.mjs"])
        cls.drawn, cls.limits = {}, {}
        for line in cls.text.splitlines():
            m = EDGE.fullmatch(line)
            if m:
                cls.drawn.setdefault((int(m[1]), int(m[2]), m[3], m[5] or m[3]), set()).add(m[4])
            m = LIMIT.fullmatch(line)
            if m:
                cls.limits[int(m[1]), int(m[2]), m[3], m[5], m[4]] = line

    def test_the_probe_streams_still_land_as_the_box_says(self):
        want = [(x["from"], x["to"], x["sent"], x["event"], x["gates"]) for x in PROBE["landings"]]
        got = [(g.get("from"), g.get("to"), g.get("sent"), x["event"], (g.get("gates") or {}).get(x["event"])) for x, g in zip(PROBE["landings"], self.landed)]
        self.assertEqual(got, want)
        self.assertEqual([w[:2] + w[3:] for w in want], [(2, 3, "NEW_COMMIT", "no line"), (2, 4, "NEW_COMMIT", "no line"), (3, 4, "NEW_COMMIT", "no line"), (5, 4, "NEW_COMMIT", "no line"), (5, 5, "DRIFT_DETECTED", "DONE")])

    def test_each_landing_is_drawn_or_named_as_a_limit(self):
        missing = []
        for x in PROBE["landings"]:
            key = (x["from"], x["to"], x["event"], x["sent"])
            if x["gates"] in self.drawn.get(key, set()) or (*key, x["gates"]) in self.limits:
                continue
            missing.append(f"S{x['from']} --> S{x['to']} by {x['event']} [{x['gates']}] from {x['sent']}")
        self.assertEqual(missing, [], "X.13: draw it (a row or an event of xstate/diagram.mjs that reaches it) or name it on a '%% LIMIT not drawn:' line, with the reason")

    def test_a_limit_is_named_in_the_head_and_is_not_also_drawn(self):
        lines = self.text.splitlines()
        first_void = next(i for i, x in enumerate(lines) if " void by " in x)
        for key, line in self.limits.items():
            self.assertLess(lines.index(line), first_void, line)
            self.assertNotIn(key[4], self.drawn.get(key[:4], set()), line)

    def test_the_committed_picture_is_this_generation(self):
        self.assertEqual(self.text, (ROOT / "diagrams" / "stages-xstate.mmd").read_text(encoding="utf-8"), "run: cd xstate && node diagram.mjs > ../diagrams/stages-xstate.mmd")


if __name__ == "__main__":
    unittest.main()
