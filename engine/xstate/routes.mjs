// P2 route test: walks the machine built from rules/transitions.json (xstate/graph) with every event variant the rows name.
// Prints one JSON object; exit 1 when a state is unreachable or a non-final state is a dead end. Final states come from the rules file.
import { getShortestPaths } from "xstate/graph";
import { build, loadRules } from "./transitions.mjs";

const rules = loadRules(), { machine } = build(rules);
const variants = [];
for (const row of rules.rows) {
  const lists = Object.entries(row.when).map(([k, v]) => (Array.isArray(v) ? v : [v]).map((x) => [k, x]));
  let combos = [[]];
  for (const l of lists) combos = combos.flatMap((c) => l.map((kv) => [...c, kv]));
  for (const c of combos) variants.push({ type: row.event, ...Object.fromEntries(c) });
}
const key = (s) => JSON.stringify([s.value, s.context.work, s.context.done_check_failed]);
const paths = getShortestPaths(machine, { events: variants, serializeState: key });
const reached = new Set(paths.map((p) => String(p.state.value).slice(2)));
const names = Object.keys(rules.states);
const unreachable = names.filter((s) => !reached.has(s));
const final = new Set(rules.final);
const dead = [...reached].filter((s) => !final.has(s) && !rules.rows.some((r) => r.from.includes(s) && r.to !== "=" && r.to !== s));
const out = { reachable: [...reached].sort(), unreachable, final: rules.final, dead_ends: dead, rows: rules.rows.length };
console.log(JSON.stringify(out));
process.exitCode = unreachable.length || dead.length ? 1 : 0;
