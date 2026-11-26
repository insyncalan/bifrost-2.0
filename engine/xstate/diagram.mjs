// X.9: the stage diagram generated from the SAME machine config the engine runs on (never drawn by hand). Mermaid state diagram text on stdout.
// The voids are drawn where the machine really lands (Jarvis 25-11 13:02, M21055 (4), Cap's F2), found by running it: one row per stage, the rows that land otherwise, every event that voids.
// Run: node diagram.mjs [rulesets-dir]. LIMIT: a row on hold, a closed row and a row imported from the old ledger with no evidence of its own are not run.
import { buildMachine, step } from "./machine.mjs";
import { loadRulesets, RULESETS_DIR } from "./generate.mjs";
import { GATE_ORDER, STAGE_NAMES } from "./core.mjs";

const built = buildMachine(loadRulesets(process.argv[2] || RULESETS_DIR)), { config } = built;

// the machine reads `notify` of each void line it applies, and of no other: that tells which lines an event fired
let fired = new Set();
const lines = [];
for (const g of GATE_ORDER) for (const [event, v] of Object.entries(config.gates[g].voids)) {
  const { notify } = v, line = `${event} [${g}]`;
  lines.push(line);
  Object.defineProperty(v, "notify", { get() { fired.add(line); return notify; } });
}

// ---- the rows ---------------------------------------------------------------------------------------------------------------
const H = ["a", "b"].map((x) => x.repeat(40)), NEXT = "d".repeat(40), POINTS = ["AP1", "AP2"], REQ = config.cfg.required_checks, AT_MERGE = config.cfg.required_at_merge, OVER = config.cfg.size_band.split_over + 1;
const T0 = 1_700_000_000, HOUR = 3600;
const map = (ap2 = "Covered") => ["FDE", { kind: "MAP_DRAFTED", points: { AP1: "Covered", AP2: ap2 } }], scan = (head) => ["CI", { kind: "CI_SCAN_GREEN", head }];
const opened = (pr, head) => ["CI", { kind: "PR_OPENED", pr, head, size: 100 }], push = (head, over = {}) => ["CI", { kind: "NEW_COMMIT", head, ...over }];
const green = (names, head) => names.map((name) => ["CI", { kind: "CHECK_GREEN", name, head }]), red = (head, name = REQ[0], kind = "CHECK_RED") => ["CI", { kind, name, head }];
const read = (head) => ["FDE", { kind: "READ_APPROVE", head, actor: "reader-1", points: POINTS }], merged = (head, x) => ["Head", { kind: "MERGED", head, merge_sha: "m".repeat(40), ...(x ? { title: `Row 9 part ${x} of 2: part ${x}` } : {}) }];      // a part names its title (box 2.12; Q1, which will require it, is its own change: Wanda 26-11 08:48)
const state = (s, head) => ["CI", { kind: "MERGE_STATE", state: s, ...(head ? { head } : {}) }], of = (kind, by, over = {}) => [by, { kind, ...over }];
const parts = (x, y) => ["Head", { kind: "PARTS_SET", x, y, follow_up_id: "T-next" }], reverted = (pr) => of("PR_REVERTED", "Head", pr ? { pr } : {}), drift = (pr) => of("DRIFT_DETECTED", "CI", pr ? { pr } : {});
const edit = of("BODY_EDITED", "FDE", { hash: "v2" }), release = of("BUILDER_RELEASED", "Head"), other = map("Deferred"), log = (wait) => ["CI", { kind: "BUILD_LOG", branch_exists: false, commits_since_last: 0, lines_added: 0, lines_removed: 0, pr_number: null, tests_run: 0 }, wait];
const toOpen = (pr, head) => [opened(pr, head), map(), scan(head)], toRead = (pr, head) => [...toOpen(pr, head), ...green(REQ, head)];
const toReady = (pr, head) => [...toRead(pr, head), read(head), ...green(AT_MERGE, head), state("clean")];
// the straight row of each stage
const S = [[["Head", { kind: "CREATED", hash: "v1", points: POINTS, author_actor: "pm-1" }]]];
S.push([...S[0], ["FDE", { kind: "REVIEW_APPROVE", hash: "v1", actor: "fde-2", lint_ok: true }], ["Product Manager", { kind: "READY_SIGNED", hash: "v1" }]]);
S.push([...S[1], ["Head", { kind: "BUILDER_ASSIGNED", builder: "fde-9", points_hash: "v1" }]]);
S.push([...S[2], ...toOpen(1, H[0])], [...S[2], ...toRead(1, H[0])], [...S[2], ...toReady(1, H[0])]);
S.push([...S[5], merged(H[0])]);
// 2.8 door rule (Wanda 26-11 07:37): the done-check carries acceptance_verified_sha (the merged head), the live door refuses it missing
S.push([...S[6], ["Product Manager", { kind: "DONE_CHECK", head8: H[0].slice(0, 8), acceptance_verified_sha: H[0] }], ["CI", { kind: "TAG_OBSERVED", name: "v1.3.9" }], ["Head", { kind: "TAG_CHECK", passed: true }]]);
// the rows that land otherwise: [the row in words, its events]
const named = [...S[2], parts(1, 2), ...toReady(1, H[0])], PARTIAL = [...named, merged(H[0], 1)], whole = [...PARTIAL, ...toReady(2, H[1]), merged(H[1], 2)], late = of("REQUIRED_CHECK_RED", "CI");
const after = (n) => [["edited after the merge", edit], ["with its builder released after the merge", release], ["with its map changed after the merge", other], ["with a red told after the merge", late]].map(([row, e]) => [row, [...S[n], e]]);
const back = (...then) => ["with its merge reverted", [...S[6], ...then]];
const TOLD = [["a red", red(NEXT)], ["a skip", red(NEXT, REQ[0], "CHECK_SKIPPED")], ["a dirty state", state("dirty", NEXT)]];
const ROWS = [
  ...S.map((events) => [null, events]),
  ["with a PR open", [...S[2], opened(1, H[0]), map()]],
  ["with two build logs of no activity", [...S[2], log(2 * HOUR), log(3 * HOUR)]],
  ["that waits for the scan and the checks of a new head", [...S[4], push(H[1])]],
  ...[3, 4, 5].flatMap((n) => TOLD.slice(0, n === 5 ? 3 : 2).map(([w, e]) => [`with ${w} told of the next head`, [...S[n], e]])),      // a dirty state fires nothing below 5
  ...AT_MERGE.slice(0, 1).flatMap((name) => [["red", "CHECK_RED"], ["skipped", "CHECK_SKIPPED"]].map(([w, kind]) => [`with a ${w} ${name} told of the next head`, [...S[5], red(NEXT, name, kind)]])),
  ["of parts, none merged", named],
  ["PARTIAL, no PR open", PARTIAL],
  ["PARTIAL, the next part with no map", [...PARTIAL, opened(2, H[1])]],
  ["PARTIAL, the next part scanned", [...PARTIAL, ...toOpen(2, H[1])]],
  ["PARTIAL, the next part in reads", [...PARTIAL, ...toRead(2, H[1])]],
  ["PARTIAL, the next part ready", [...PARTIAL, ...toReady(2, H[1])]],
  ...TOLD.map(([w, e]) => [`PARTIAL, the next part ready, ${w} told of the next head`, [...PARTIAL, ...toReady(2, H[1]), e]]),
  ...TOLD.map(([w, e]) => [`PARTIAL, no PR open, ${w} told of the next head`, [...named, e, merged(H[0], 1)]]),
  ["PARTIAL, edited", [...PARTIAL, edit]],
  ["PARTIAL, its builder released", [...PARTIAL, release]],
  ["PARTIAL, the next part ready, edited", [...PARTIAL, ...toReady(2, H[1]), edit]],
  ["PARTIAL, the next part ready, its builder released", [...PARTIAL, ...toReady(2, H[1]), release]],
  ...after(6), ["of parts, all merged", whole],
  ...after(7), ["of parts, all merged", [...whole, ...S[7].slice(-3).map(([by, e]) => [by, e.kind === "DONE_CHECK" ? { ...e, head8: H[1].slice(0, 8), acceptance_verified_sha: H[1] } : e])]],
  ["with its issue seen closed", [...S[7], ["CI", { kind: "ISSUE_OBSERVED", state: "closed", seen_ts: T0 }]]],
  back(edit, reverted()), back(release, reverted()), back(other, reverted()), back(late, reverted()), back(reverted()), back(reverted(), read(H[0]), state("clean")),
  // X.13 (Wanda 26-11 06:22, WO-M22564 item 8): the landings the probe of agents-25-11/r4-diag found undrawn; each row is the shortest that reaches one
  ["with the scan of the next head told", [...S[2], ...toOpen(1, H[0]).slice(0, 2), scan(NEXT)]],
  ["with the scan and the checks of the next head told", [...S[2], ...toOpen(1, H[0]).slice(0, 2), scan(NEXT), ...green(REQ, NEXT)]],
  ["with a PR over the size band", [...S[2], ["CI", { kind: "PR_OPENED", pr: 1, head: H[0], size: OVER }], map(), scan(H[0]), ...green(REQ, H[0])]],
];
// X.13: the landings a run reaches that are named in the head as a LIMIT, not drawn: [the row in words, its events, the event sent, the landing it must make, why]; each is run, and a LIMIT the machine no longer makes stops the generation
const LIMITS = [
  ["of parts, all merged, the last part reverted", [...whole, reverted()], drift(), "S5 --> S5 by DRIFT_DETECTED [DONE]",
    "the machine reads DONE's line (to_stage 2) but the PARTIAL row stays at 5 and finish() drops the void (core.mjs:345), no void is counted; tests/test_diagram_landings_25_11.py's mirror asks a DONE void of this event; no ruling needed: this stated LIMIT satisfies X.13's Done means (Wanda 26-11 10:42)"],
];
// the events that void, as they are sent to a row: [the event in words, by, event, wait]
const generic = built.generic.filter((n) => lines.some((l) => l.startsWith(`${n} [`)));
function sends(c) {
  const head = c.pr ? c.pr.head : H[0], part = c.parts && c.parts.merged[0];
  return [
    ...generic.map((kind) => [kind, "CI", { kind }]), ["BODY_EDITED", ...of("BODY_EDITED", "FDE", { hash: "v3" })], ["SCOPE_CHANGE", ...of("SCOPE_CHANGE", "Head")], ["POINT_MARKED_PROPOSAL", ...of("POINT_MARKED_PROPOSAL", "FDE")],
    ["BUILDER_RELEASED", ...release], ["STAGE_RETURN", "Scheduler", { kind: "STAGE_RETURN", reason: "no activity" }, HOUR], ["MAP_DRAFTED (another map)", ...map("Partial")], ["TEST_RENAMED_OR_REMOVED", ...of("TEST_RENAMED_OR_REMOVED", "CI", { test: "t" })],
    ["NAMED_TEST_FLAKY", ...of("NAMED_TEST_FLAKY", "CI", { test: "t" })], ["NEW_COMMIT", ...push(NEXT)], ["NEW_COMMIT (a reader's fix)", ...push(NEXT, { fixed_by: "reader-1" })], ["NEW_COMMIT (a pure merge of main)", ...push(NEXT, { pure_merge_of_main: true })], ["NEW_COMMIT (over the size band)", ...push(NEXT, { size: OVER })],
    ["NEW_COMMIT (the same head, over the size band)", ...push(head, { size: OVER })], ["PR_OPENED", ...opened(3, NEXT)], ["PR_CLOSED_UNMERGED", ...of("PR_CLOSED_UNMERGED", "CI")], ["PR_REVERTED", ...reverted()], ["DRIFT_DETECTED", ...drift()],
    ...(part ? [["PR_REVERTED (of a part)", ...reverted(part.pr)], ["DRIFT_DETECTED (of a part)", ...drift(part.pr)]] : []),
    ...[REQ[0], ...AT_MERGE.slice(0, 1)].flatMap((n) => ["CHECK_RED", "CHECK_SKIPPED"].map((k) => [`${k} (${n})`, ...red(head, n, k)])), ["MERGE_STATE (dirty)", ...state("dirty")],
    ["READ_CHANGES", ...of("READ_CHANGES", "FDE", { head, actor: "reader-2", points: ["AP1"] })], ["PARTS_SET (another count)", ...parts(1, c.parts ? c.parts.y + 1 : 2)], ...(c.parts ? [["PARTS_SET (as many as are merged)", ...parts(1, c.parts.merged.length || 1)]] : []), ["PART_COUNT_CHANGED", ...of("PART_COUNT_CHANGED", "Head")],
    ["PART_FOLLOWUP_MISSING", ...of("PART_FOLLOWUP_MISSING", "Head")], ["TAG_CHECK (a miss)", ...of("TAG_CHECK", "Head", { passed: false, missed: ["AP1"] })], ["WRONG_TAG", ...of("WRONG_TAG", "Head")], ["ISSUE_OBSERVED (open)", "CI", { kind: "ISSUE_OBSERVED", state: "open", seen_ts: T0 }],
    ["NEW_COMMIT (the same head, in the size band)", ...push(head, { size: 100 })], ["NEW_COMMIT (the same head, its reader's fix)", ...push(head, { fixed_by: "reader-1" })],      // X.13
  ];
}

// ---- the runs ---------------------------------------------------------------------------------------------------------------
const voidNames = new Set(lines.map((l) => l.split(" ")[0])), sent = new Set(), ever = new Set(), edges = new Map();
for (const [n, [row, events]] of ROWS.entries()) {
  let snapshot = null, ts = T0;
  for (const [by, e, wait = 60] of events) {
    const r = step(built, snapshot, by, e, (ts += wait));
    if (r.refusal) throw new Error(`row ${n} ${row}: ${e.kind} is refused: ${r.refusal}`);
    snapshot = r.snapshot;
  }
  const from = snapshot.context.stage;
  if (row === null && from !== n) throw new Error(`the straight row of stage ${n} is at ${from}`);
  for (const [words, by, e, wait = 60] of sends(snapshot.context)) {
    sent.add(e.kind);
    fired = new Set();
    const r = step(built, snapshot, by, e, ts + wait);
    if (r.refusal) continue;
    const to = r.snapshot.context.stage, gates = {};
    for (const l of fired) { ever.add(l); const [event, g] = l.split(" "); (gates[event] ||= []).push(g.slice(1, -1)); }
    if (!fired.size && to !== from && voidNames.has(e.kind)) gates[e.kind] = ["no line"];      // a void event moved the row by its own rule
    for (const event of Object.keys(gates)) {
      const key = `${from} ${to} ${event} ${words}`;
      if (edges.has(key)) continue;                                                             // another row, the same landing
      edges.set(key, `    S${from} --> S${to}: void by ${event} [${gates[event].join("/")}]${words === event ? "" : ` from ${words}`}${row ? ` on a row ${row}` : ""}`);
    }
  }
}
const limits = LIMITS.map(([row, events, [by, e], landing, why]) => {
  let snapshot = null, ts = T0;
  for (const [b, x] of events) { const r = step(built, snapshot, b, x, (ts += 60)); if (r.refusal) throw new Error(`LIMIT row ${row}: ${x.kind} is refused: ${r.refusal}`); snapshot = r.snapshot; }
  fired = new Set();
  const from = snapshot.context.stage, r = step(built, snapshot, by, e, ts + 60), gates = [...fired].filter((l) => l.startsWith(`${e.kind} [`)).map((l) => l.split(" ")[1].slice(1, -1));
  const got = r.refusal ? `refused: ${r.refusal}` : `S${from} --> S${r.snapshot.context.stage} by ${e.kind} [${gates.join("/") || "no line"}]`;
  if (got !== landing) throw new Error(`LIMIT on a row ${row}: the machine now lands ${got}, not ${landing}: draw it or drop the LIMIT`);
  if ([...edges.keys()].some((k) => k.startsWith(`${from} ${r.snapshot.context.stage} ${e.kind} `) && edges.get(k).includes(`[${gates.join("/")}]`) && k.endsWith(` ${e.kind}`))) throw new Error(`LIMIT ${landing} is drawn`);
  return `    %% LIMIT not drawn: ${landing} from ${e.kind}: on a row ${row}; ${why}`;
});
const unsent = [...voidNames].filter((n) => !sent.has(n));
if (unsent.length) throw new Error(`no run sends ${unsent.join(", ")}: the diagram would miss it`);

const out = ["stateDiagram-v2"];
for (const [i, n] of Object.entries(STAGE_NAMES)) out.push(`    S${i}: "${i} ${n}"`);
for (const g of GATE_ORDER) {
  const r = config.gates[g];
  if (r.stage_from !== r.stage_to) out.push(`    S${r.stage_from} --> S${r.stage_to}: ${g} (${r.signers.join("/") || "derived"})`);
}
out.push("    %% voids: dashed in the picture, each landing of a run of the machine (not each line of a voided_by list)");
out.push("    %% [the gates whose voided_by line it fired] from the event sent, if another; on a row: where the straight row of that stage does not land so");
out.push(...limits);
out.push(...[...edges.values()].sort());
for (const l of lines) if (!ever.has(l)) out.push(`    %% no run fires: ${l}`);
process.stdout.write(out.join("\n") + "\n");
