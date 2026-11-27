// P2: the machine built from rules/transitions.json (one row per line of the design's transition list). No rule lives in code: a row is data.
// XState 5.33.4 decides; this file only turns rows into states, guards and one assign per row.
import fs from "node:fs";
import { setup, assign, getNextSnapshot } from "xstate";

export const ROOT = new URL("../../", import.meta.url).pathname;
export const RULES = process.env.BIFROST_TRANSITIONS || ROOT + "rules/transitions.json";
export const loadRules = (p = RULES) => JSON.parse(fs.readFileSync(p, "utf8"));

// the Node version is pinned (.nvmrc): any other version is refused, never run
export function pinned() {
  const want = fs.readFileSync(ROOT + ".nvmrc", "utf8").trim();
  if (process.version !== "v" + want) throw new Error(`node ${process.version} is not the pinned v${want} (.nvmrc)`);
  return want;
}

const has = (want, got) => (Array.isArray(want) ? want.includes(got) : want === got);
const falsy = (v) => v === undefined || v === null || v === false;
const fits = (row, ctx, ev) =>
  Object.entries(row.when).every(([k, w]) => has(w, ev[k])) &&
  Object.entries(row.ctx).every(([k, w]) => (typeof w === "boolean" ? falsy(ctx[k]) === !w : ctx[k] === w));

export const BLANK = () => ({ work: "active", done_check_failed: false });

export function build(rules = loadRules()) {
  const guards = {}, on = {};
  for (const s of Object.keys(rules.states)) on[s] = {};
  for (const row of rules.rows) {
    guards[row.id] = ({ context, event }) => fits(row, context, event);
    for (const from of row.from) {
      (on[from][row.event] ||= []).push({
        guard: row.id,
        target: row.to === "=" ? undefined : "S_" + row.to,
        actions: assign(({ context }) => ({
          last_row: row.id,
          work: row.effect.work ?? context.work,
          done_check_failed: row.effect.done_check_failed ?? context.done_check_failed,
        })),
      });
    }
  }
  const states = {};
  for (const [s, ev] of Object.entries(on)) {
    const o = {};
    for (const [e, arr] of Object.entries(ev)) o[e] = arr.map((t) => (t.target === undefined ? { guard: t.guard, actions: t.actions } : t));
    states["S_" + s] = { on: o };
  }
  const machine = setup({ guards }).createMachine({ id: "bifrost", initial: "S_none", context: { ...BLANK(), last_row: null }, states });
  return { machine, rules };
}

// state = { state, work, done_check_failed } (null = no ticket yet). -> { ok, state, row, effects, outside_pipeline } or { ok: false, refused }
export function decide({ machine, rules }, stored, event) {
  const cur = stored || { state: "none", ...BLANK() };
  if (!event || typeof event.type !== "string") return { ok: false, refused: "event has no type", state: cur };
  if (!Object.hasOwn(rules.states, cur.state)) return { ok: false, refused: `unknown state ${cur.state}`, state: cur };
  const snap = machine.resolveState({ value: "S_" + cur.state, context: { work: cur.work, done_check_failed: cur.done_check_failed, last_row: null } });
  const next = getNextSnapshot(machine, snap, event);
  const rowId = next.context.last_row;
  if (!rowId) {
    if (event.github_fact === true) return { ok: true, state: cur, row: null, effects: {}, outside_pipeline: true, note: "GitHub fact with no row: recorded, flagged" };
    return { ok: false, refused: `no row for state ${cur.state} and event ${event.type}`, state: cur };
  }
  const row = rules.rows.find((r) => r.id === rowId);
  const to = String(next.value).slice(2);
  const effects = { ...row.effect };
  if (event.type === "HEAD_CHANGED") effects.read = event.only_merge_of_main === true ? "none" : "delta_on_new_commits";   // the collector computes only_merge_of_main, never a typed claim
  return {
    ok: true, row: rowId, effects, outside_pipeline: row.effect.outside_pipeline === true,      // set by a row only; a typed claim on an event is ignored
    state: { state: to, work: next.context.work, done_check_failed: next.context.done_check_failed },
  };
}
