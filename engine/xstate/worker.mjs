// X.3: the worker the Python adapter talks to: one JSON object per line on stdin, one JSON answer per line on stdout. No state of its own:
// every request carries the stored snapshot, every answer carries the new one. Never a second ledger.
import readline from "node:readline";
import { buildMachine, step } from "./machine.mjs";
import { loadRulesets } from "./generate.mjs";
import { EVENT_SIGNERS, handlers, newContext } from "./core.mjs";

let rules = null, built = null;
const use = (r) => { built = buildMachine(r); rules = r; };                                      // gate files that do not build change nothing
if (!process.env.BIFROST_RESUME) use(loadRulesets(process.env.BIFROST_RULESETS || undefined));      // a worker that takes over gets the gate files of the one before it ("resume"), never those of now
// XState reports some errors of a snapshot it cannot restore from a timer, after the answer: that must not end the worker, every other ticket uses it. There is no state here to be left half done.
process.on("uncaughtException", () => {});
const rl = readline.createInterface({ input: process.stdin });
const out = (o) => process.stdout.write(JSON.stringify(o) + "\n");
rl.on("line", (line) => {
  let req;
  try { req = JSON.parse(line); } catch (e) { return out({ id: null, error: `bad json: ${e.message}` }); }
  try {
    if (req.op === "decide") out({ id: req.id, ...step(built, req.snapshot ?? null, req.signed_by, req.event, req.ts, req.fold === true) });
    else if (req.op === "derive") { const [stage, blocked] = built.derive(req.context); out({ id: req.id, stage, blocked_by: blocked }); }
    else if (req.op === "info") out({ id: req.id, versions: built.config.versions, kinds: built.kinds, generic: built.generic, config: built.config.cfg, signers: EVENT_SIGNERS, handlers: Object.keys(handlers), rulesets: rules, blank: newContext() });
    else if (req.op === "reload") { use(loadRulesets(req.dir || undefined)); out({ id: req.id, versions: built.config.versions, rulesets: rules }); }
    else if (req.op === "resume") { use(req.rulesets); out({ id: req.id, versions: built.config.versions }); }
    else out({ id: req.id, error: `unknown op ${req.op}` });
  } catch (e) { out({ id: req.id, error: String(e && e.stack || e) }); }
});
