// P2: the stage diagram, generated from rules/transitions.json (never drawn). Mermaid text on stdout; deterministic.
import { loadRules } from "./transitions.mjs";

const rules = loadRules(), id = (s) => "S" + s;
const lines = ["stateDiagram-v2"];
for (const [s, name] of Object.entries(rules.states)) if (s !== "none") lines.push(`    ${id(s)}: "${name}"`);
lines.push("    [*] --> S0: TICKET_CREATED");
for (const row of rules.rows) {
  if (row.event === "TICKET_CREATED") continue;
  const cond = Object.entries(row.when).map(([k, v]) => `${k}=${[].concat(v).join("|")}`).join(", ");
  for (const from of row.from) lines.push(`    ${id(from)} --> ${id(row.to === "=" ? from : row.to)}: ${row.event}${cond ? " [" + cond + "]" : ""}`);
}
for (const f of rules.final) lines.push(`    ${id(f)} --> [*]`);
console.log(lines.join("\n"));
