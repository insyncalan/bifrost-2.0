// X.6: route test with xstate/graph. Walks the machine built from the ruleset files with a menu of events for each state, and reports which stages
// are reachable, the shortest route to each stage, and the states from which no event is accepted (dead ends). Prints one JSON object.
import { getShortestPaths } from "xstate/graph";
import { buildMachine } from "./machine.mjs";

const built = buildMachine();
const H = ["a".repeat(40), "b".repeat(40)];
const POINTS = ["AP1", "AP2"];
const REQ = built.config.cfg.required_checks;
let ts = 1_700_000_000;
const ev = (by, e) => ({ ...e, type: e.kind, _by: by, _ts: (ts += 60) });

function menu(snapshot) {
  const c = snapshot.context;
  if (!c.exists) return [ev("Head", { kind: "CREATED", hash: "v1", points: POINTS, author_actor: "pm" })];
  const head = c.pr ? c.pr.head : H[0];
  const out = [
    ev("FDE", { kind: "REVIEW_APPROVE", hash: c.body_hash, actor: "fde-2", lint_ok: true }),
    ev("Product Manager", { kind: "READY_SIGNED", hash: c.body_hash }),
    ev("Head", { kind: "BUILDER_ASSIGNED", builder: "b", points_hash: c.body_hash }),
    ev("Head", { kind: "PARTS_SET", x: 1, y: 2, follow_up_id: "T-2" }),
    ev("CI", { kind: "PR_OPENED", pr: 1, head: head, size: 100 }),
    ev("FDE", { kind: "MAP_DRAFTED", points: { AP1: "Covered", AP2: "Covered" } }),
    ev("CI", { kind: "CI_SCAN_GREEN", head }),
    ...REQ.map((n) => ev("CI", { kind: "CHECK_GREEN", name: n, head })),
    ev("CI", { kind: "CHECK_GREEN", name: "Scan", head }),
    ev("FDE", { kind: "READ_APPROVE", head, actor: "reader-1", points: POINTS }),
    ev("CI", { kind: "MERGE_STATE", state: "clean" }),
    ev("Head", { kind: "MERGED", head, merge_sha: "m".repeat(40) }),
    ev("Product Manager", { kind: "DONE_CHECK", head8: head.slice(0, 8), acceptance_verified_sha: "m".repeat(40) }),
    ev("CI", { kind: "TAG_OBSERVED", name: "v1.3.9" }),
    ev("Head", { kind: "TAG_CHECK", passed: true }),
    // the ways back
    ev("FDE", { kind: "BODY_EDITED", hash: "v2", points: POINTS }),
    ev("CI", { kind: "NEW_COMMIT", head: H[1] }),
    ev("CI", { kind: "PR_CLOSED_UNMERGED" }),
    ev("Head", { kind: "PR_REVERTED" }),
  ];
  return out;
}

const key = (s) => { const c = s.context; return JSON.stringify([c.stage, c.exists, !!c.lint, !!c.builder, !!c.pr, !!c.map, !!c.ci_scan, Object.keys(c.checks).length, !!c.pt_ok, !!c.read, c.merge_state, !!c.merged, !!c.done, !!c.tag, !!(c.tag && c.tag.verified === true), !!c.parts, c.body_hash, c.pr && c.pr.head, c.pr && c.pr.state]); };
const paths = getShortestPaths(built.machine, { events: menu, serializeState: key, serializeEvent: (e) => e.kind + (e.head ? e.head.slice(0, 1) : "") + (e.name || "") });
const stages = {}, dead = [];
for (const p of paths) {
  const c = p.state.context, st = c.stage;
  if (!(st in stages) || p.steps.length < stages[st].length) stages[st] = p.steps.map((x) => x.event.kind + (x.event.name ? `(${x.event.name})` : ""));
  const accepted = menu(p.state).some((e) => { try { return built.decide(p.state.context, e._by, e, e._ts).ctx !== undefined; } catch { return false; } });
  if (!accepted && !c.closed) dead.push({ stage: st, blocked_by: c.blocked_by });
}
console.log(JSON.stringify({ states: paths.length, stages_reached: Object.keys(stages).map(Number).sort((a, b) => a - b), shortest: stages, dead_ends: dead }));
