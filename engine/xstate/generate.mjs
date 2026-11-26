// X.2: the generator. rulesets/*.json (nine gate files) -> ONE machine config (plain data: regions, voids, keeps, entry refusals, signers).
// Nothing about a void or a refusal is written in code: a line dropped from a ruleset file is gone from the machine, a new line is in it.
// Run: node generate.mjs [rulesets-dir]   -> prints the config as JSON (also used by machine.mjs and by the diagram, X.9).
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";
import { GATE_ORDER, DEFAULT_CONFIG, EVENT_SIGNERS } from "./core.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
export const RULESETS_DIR = path.resolve(here, "..", "rulesets");

export function loadRulesets(dir = RULESETS_DIR) {
  const out = {};
  for (const f of fs.readdirSync(dir).sort()) {
    if (!f.endsWith(".json") || f === "schema.json") continue;
    const body = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8"));
    out[body.gate] = body;
  }
  return out;
}

// X.2 (Jarvis 26-11 11:03, WO-M23230): the gate files, strict, with the line readapi answers 503 with (bifrost/readapi.py REFUSAL, gate_files_why: the same rules, order and words)
// Jarvis 26-11 11:23 (WO-M23268), verbatim:
//   "(1) Use your patch's per-cause words ('<FILE>: not JSON', '<FILE>: "stage_to" is not a whole number 0 to 7', 'no gate file for TAG'), byte-identical in readapi and generate.mjs; that IS 'the same line' of my 11:03. Readapi stays 503. (2) Two files for the same gate: REFUSE (no fallback = no picking one), same words in both, add it to your table. (3) loadRulesets (machine, worker, diagram) and rulesets.load_all: NOT in this change; my 11:03 named readapi and generate.mjs only. List them in your report as a follow-up for Hawkeye. R4: your own test_lang_x2_regions:115 you move; Hawkeye's test_x2_readapi_one_source_26_11.py :140, :168, :184 (x6) need Romanoff's sign, asked now. One change, sha + Ran/OK line to her."
// Two files for one gate (11:23 (2)): refused with '<FILE>: gate <GATE> is also in <FILE read before it>', the same words in readapi; neither file is picked.
// LIMITS (Romanoff as PM, 26-11 13:27, WO-M23582, quoted in tests/test_lang_x2_one_source_26_11d.py: LIMIT, Python validate is the gate, JS being looser is no fault; GATE_REACHED core.mjs:13 is a LIMIT, left as it is): here, an integer of more than 4300 digits is read (Infinity) and refused under the words of its key, where readapi says '<FILE>: not JSON';
// a lone surrogate in a key or a gate name is written as the escape \\ud800, where readapi writes the character. Both readers refuse these; only the words differ. xstate/core.mjs:13 GATE_REACHED is left as it is.
// Parker 26-11 14:12 (R-P6, R-P7, both provisional [P]), verbatim:
//   "R-P6 (a) [P]: DEFECT, fix in this change. X.2's point is one strict reading: readapi and generate.mjs give the same answer on the same file. A rule file whose FILE NAME is not UTF-8 is refused by BOTH, with the same words, e.g. "<name as bytes, escaped>: file name is not UTF-8", before its content is read."
//   "R-P7 (b) [P]: FIX IN THIS CHANGE, not a follow-up (a crash with no refusal line is not strict). One depth cap, the same number in both readers, set well under what either can reach: 100 levels (rule files today are a few levels deep). Deeper than the cap: both refuse "<f>: nested too deep (over 100 levels)", no RecursionError/RangeError."
// The name is shown as its bytes: every byte that is not a printable ASCII one (0x20 to 0x7e) or is a backslash is written \\xHH (lower-case hex), as readapi writes it. Depth: [ and { open at once, read from the text (strings skipped) before any parse; the top-level object is level 1.
export const GATE_FILES_REFUSAL = "the gate files cannot be read: %s. The read API answers nothing until it is started on gate files it can read (no gate's stage is taken from anywhere else)";
export const MAX_DEPTH = 100;                                             // R-P7: the same number in readapi.py
const nameEsc = (b) => [...b].map((c) => (c >= 0x20 && c < 0x7f && c !== 0x5c ? String.fromCharCode(c) : "\\x" + c.toString(16).padStart(2, "0"))).join("");
// R-P6: the first (by bytes) name of a gate file that is not UTF-8 -> '<name escaped>: file name is not UTF-8', else null. Looked at before any file is read.
export function nameWhy(names) {
  const BYTES_JSON = Buffer.from(".json"), SCHEMA = Buffer.from("schema.json");
  for (const n of [...names].sort(Buffer.compare)) {
    if (n.length >= BYTES_JSON.length && n.subarray(n.length - 5).equals(BYTES_JSON) && !n.equals(SCHEMA)) {
      try { new TextDecoder("utf-8", { fatal: true }).decode(n); } catch { return `${nameEsc(n)}: file name is not UTF-8`; }
    }
  }
  return null;
}
// R-P7: true when [ and { are open more than MAX_DEPTH deep at some point. A plain scan, no recursion: it stands before JSON.parse and rawTree (RangeError).
export function tooDeep(text) {
  let depth = 0, i = 0;
  const n = text.length;
  while (i < n) {
    const c = text[i];
    if (c === '"') { i++; while (i < n && text[i] !== '"') i += text[i] === "\\" ? 2 : 1; }
    else if (c === "[" || c === "{") { if (++depth > MAX_DEPTH) return true; }
    else if (c === "]" || c === "}") depth--;
    i++;
  }
  return false;
}
const UTF8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });      // fatal: a byte that is no UTF-8 is refused, not replaced; ignoreBOM: a BOM is kept, so it is "not JSON", as in readapi
// The raw JSON text of every value, from text JSON.parse has accepted: an object is {key: node} (the last of a key, as JSON.parse keeps), an array is [node], any
// other value is its text. JSON.parse reads 7.0 as 7; the text tells them apart. No reviver `context.source`: package.json says node ">=20", and Node 20 may not
// have it (NOT CHECKED: no Node 20 on the box).
export function rawTree(text) {
  let i = 0;
  const ws = () => { while (i < text.length && " \t\n\r".includes(text[i])) i++; };
  const str = () => { const s = i++; while (text[i] !== '"') i += text[i] === "\\" ? 2 : 1; i++; return text.slice(s, i); };
  const value = () => {
    ws();
    const c = text[i];
    if (c === "{") {
      const out = Object.create(null);
      i++; ws();
      if (text[i] === "}") { i++; return out; }
      for (;;) { ws(); const k = JSON.parse(str()); ws(); i++; out[k] = value(); ws(); if (text[i++] !== ",") return out; }
    }
    if (c === "[") {
      const out = [];
      i++; ws();
      if (text[i] === "]") { i++; return out; }
      for (;;) { out.push(value()); ws(); if (text[i++] !== ",") return out; }
    }
    if (c === '"') return str();
    const s = i;
    while (i < text.length && !",]} \t\n\r".includes(text[i])) i++;
    return text.slice(s, i);
  };
  return value();
}
const wholeText = (raw) => typeof raw === "string" && /^-?\d+$/.test(raw);
export function gateFilesWhy(dir = RULESETS_DIR) {
  if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) return `no folder ${dir}`;
  const bad = nameWhy(fs.readdirSync(dir, { encoding: "buffer" }));
  if (bad !== null) return bad;
  const seen = {};
  for (const f of fs.readdirSync(dir).filter((n) => n.endsWith(".json") && n !== "schema.json").sort()) {
    let bytes, text, b;
    try { bytes = fs.readFileSync(path.join(dir, f)); } catch { return `${f}: cannot be read`; }      // a folder or a dangling link named X.json, no read rights: one line in both readers
    try { text = UTF8.decode(bytes); } catch { return `${f}: not UTF-8`; }
    if (tooDeep(text)) return `${f}: nested too deep (over ${MAX_DEPTH} levels)`;
    try { b = JSON.parse(text); } catch { return `${f}: not JSON`; }
    if (!plain(b)) return `${f}: not a JSON object`;
    if (!Object.hasOwn(b, "gate")) return `${f}: no "gate"`;
    const g = b.gate;
    if (typeof g !== "string") return `${f}: "gate" is not a gate name (a string)`;
    if (!GATE_ORDER.includes(g)) return `${f}: unknown gate ${JSON.stringify(g)}`;
    if (seen[g]) return `${f}: gate ${g} is also in ${seen[g]}`;      // two files for one gate: refused, no file picked (Jarvis 26-11 11:23 (2))
    const raw = rawTree(text);
    for (const k of ["stage_to", "stage_from"]) if (!(stageId(b[k]) && wholeText(raw[k]))) return `${f}: "${k}" is not a whole number 0 to 7`;
    const vb = [].concat(b.voided_by), rvb = [].concat(raw.voided_by);       // to_stage: the same range, or 'stays' (rulesets.py:210-212); Romanoff 26-11 12:01-12:02
    for (let j = 0; j < vb.length; j++)
      if (plain(vb[j]) && !(vb[j].to_stage === "stays" || (stageId(vb[j].to_stage) && wholeText(rvb[j].to_stage)))) return `${f}: voided_by: "to_stage" is not a whole number 0 to 7 or "stays"`;
    for (const [place, known] of Object.entries(KEYS))                  // the keys the machine reads (KEYS = bifrost/rulesets.py KEYS)
      for (const x of [].concat(place ? b[place] : b))
        if (plain(x)) for (const k of Object.keys(x).sort()) if (!known.includes(k)) return `${f}: ${place ? place + ": " : ""}unknown key ${JSON.stringify(k)}`;
    seen[g] = f;
  }
  const missing = GATE_ORDER.filter((g) => !seen[g]);
  return missing.length ? `no gate file for ${missing.join(", ")}` : null;
}

const canon = (o) => JSON.stringify(o, (k, v) => (v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort()) : v));
export const hashOf = (o) => crypto.createHash("sha256").update(canon(o)).digest("hex");

// item 6, the circuit breaker across rows: null or absent = OFF; -> its problem in words, or null
function badBreaker(b) {
  if (b === null || b === undefined) return null;
  if (Object.keys(b).sort().join() !== "n,resumed_by,window_h") return "must be null (off) or an object of exactly n, window_h and resumed_by";
  for (const k of ["n", "window_h"]) if (!Number.isSafeInteger(b[k]) || b[k] < 1) return `${k} must be a whole number from 1`;
  if (!Array.isArray(b.resumed_by) || !b.resumed_by.length || b.resumed_by.some((r) => !EVENT_SIGNERS.SWEEP_RESUMED.includes(r))) return "resumed_by must list roles that may sign SWEEP_RESUMED";
  return null;
}
// the keys something reads: bifrost/rulesets.py KEYS (M21145 (b))
export const KEYS = {
  "": ["gate", "version", "kind", "stage_from", "stage_to", "approves", "recorded_as", "signed_by_roles", "voided_by", "not_voided_by", "entry_refusals", "loop", "required_checks", "required_at_merge", "size_band", "timers", "stage_hours", "stage_hours_note", "return_again_after_h", "circuit_breaker", "circuit_breaker_note", "stall_after_h", "stall_note"],
  "loop": ["stage", "counts", "same", "cap", "escalate_to", "resolved_by", "holds", "keep_until", "action", "source"],
  "voided_by": ["event", "text", "to_stage", "notify", "blocked_by", "source"],
  "not_voided_by": ["event", "text", "source"],
  "entry_refusals": ["event", "text", "blocked_by", "source"],
  "size_band": ["normal_under", "split_over"]
};
function unknownKeys(r) {
  const out = [];
  for (const [place, known] of Object.entries(KEYS)) for (const b of [].concat(place ? r[place] : r)) if (plain(b)) for (const k of Object.keys(b)) if (!known.includes(k)) out.push(`${place ? place + ": " : ""}unknown key ${JSON.stringify(k)}: no rule reads it`);
  return out;
}
const stageId = (n) => Number.isInteger(n) && n >= 0 && n <= 7;
const plain = (o) => o !== null && typeof o === "object" && !Array.isArray(o);
const orElse = (v, d) => (v === undefined ? d : v);                                             // M21057: only what a file does not say falls back; [], null or 0 is never read as "the default"
export function generateConfig(rulesets) {
  const problems = [];
  for (const g of GATE_ORDER) if (!rulesets[g]) problems.push(`missing ruleset ${g}`);
  for (const g of Object.keys(rulesets)) if (!GATE_ORDER.includes(g)) problems.push(`unknown gate ${g}`);
  const gates = {};
  for (const g of GATE_ORDER) {
    const r = rulesets[g];
    if (!r) continue;
    for (const x of unknownKeys(r)) problems.push(`${g}: ${x}`);
    for (const k of ["stage_from", "stage_to"]) if (!stageId(r[k])) problems.push(`${g}: ${k} ${JSON.stringify(r[k])} is not a stage 0 to 7`);      // there is no id 8 (ruling 10)
    for (const k of Object.keys(r.stage_hours || {})) if (!/^[2-7]$/.test(k)) problems.push(`${g}: stage_hours for ${JSON.stringify(k)}: only stages 2 to 7 take one (0 and 1 keep their own clocks, 3.1 and 3.2)`);
    if (g === "BUILDER" ? badBreaker(r.circuit_breaker) : "circuit_breaker" in r) problems.push(`${g}: circuit_breaker: ${g === "BUILDER" ? badBreaker(r.circuit_breaker) : "it is read in BUILDER.json only"}`);
    if (r.timers !== undefined) {                                      // the numbers of rulesets.py validate(): clocks of whole hours from 1, a size band that goes up from 0
      if (!plain(r.timers)) problems.push(`${g}: timers must be an object of whole hours`);
      else for (const [k, v] of Object.entries(r.timers)) {
        if (!Object.hasOwn(DEFAULT_CONFIG.timers, k)) problems.push(`${g}: timers.${k}: no clock has that name`);
        if (!(Number.isInteger(v) && v >= 1)) problems.push(`${g}: timers.${k} must be whole hours from 1, not ${JSON.stringify(v)}`);
      }
    }
    if (r.required_checks !== undefined && !(Array.isArray(r.required_checks) && r.required_checks.length && r.required_checks.every((x) => typeof x === "string"))) problems.push(`${g}: required_checks must be a list of check names, at least one`);
    if (r.size_band !== undefined) {
      const a = plain(r.size_band) ? r.size_band.normal_under : null, b = plain(r.size_band) ? r.size_band.split_over : null;
      if (!(Number.isInteger(a) && Number.isInteger(b) && 0 <= a && a <= b)) problems.push(`${g}: size_band must be whole numbers that go up from 0: normal_under, then split_over`);
    }
    const voids = {}, keeps = [], refusals = {};
    for (const v of r.voided_by || []) {
      if (voids[v.event]) problems.push(`${g}: ${v.event} listed twice`);
      if (!(v.to_stage === "stays" || stageId(v.to_stage))) problems.push(`${g}/${v.event}: to_stage ${JSON.stringify(v.to_stage)} is not a stage 0 to 7`);
      voids[v.event] = { to_stage: v.to_stage, blocked_by: v.blocked_by, notify: v.notify || [], text: v.text, source: v.source };
    }
    for (const n of r.not_voided_by || []) { if (voids[n.event]) problems.push(`${g}: ${n.event} is both voided_by and not_voided_by`); keeps.push(n.event); }
    for (const e of r.entry_refusals || []) refusals[e.event] = { blocked_by: e.blocked_by, text: e.text, source: e.source };
    gates[g] = { stage_from: r.stage_from, stage_to: r.stage_to, kind: r.kind, reached: r.stage_to, signers: r.signed_by_roles || [], voids, keeps, refusals, version: r.version, hash: hashOf(r) };
  }
  // numbers the files may carry (X.10 moves them there); until then the defaults of core.mjs stand
  const pt = rulesets.PT_MAP_CI || {}, rd = rulesets.READ || {}, bd = rulesets.BUILDER || {};
  // the loops (24-11, Anthropic loop rules): one `loop` block per gate file, keyed by the stage it guards (the gate's stage_from)
  const loops = {};
  for (const g of GATE_ORDER) {
    const lp = rulesets[g] && rulesets[g].loop;
    if (!lp) continue;
    if (lp.stage !== rulesets[g].stage_from) problems.push(`${g}: loop.stage ${JSON.stringify(lp.stage)} is not the gate's stage_from`);
    if ((lp.keep_until ?? null) !== null && !stageId(lp.keep_until)) problems.push(`${g}: loop.keep_until ${JSON.stringify(lp.keep_until)} is not a stage 0 to 7`);      // D4: there is no id 8
    if (loops[lp.stage]) problems.push(`${g}: stage ${lp.stage} already has a loop`);
    loops[lp.stage] = { gate: g, counts: lp.counts || [], same: lp.same ?? null, cap: lp.cap, escalate_to: lp.escalate_to ?? null, resolved_by: lp.resolved_by || [], action: lp.action, source: lp.source, keep_until: lp.keep_until ?? null, holds: lp.holds !== false };
  }
  const cfg = {
    loops,
    required_checks: orElse(pt.required_checks, DEFAULT_CONFIG.required_checks),
    required_at_merge: orElse(rd.required_checks, DEFAULT_CONFIG.required_at_merge),
    size_band: orElse(pt.size_band, DEFAULT_CONFIG.size_band),
    timers: { ...DEFAULT_CONFIG.timers, ...bd.timers },      // a name the file does not carry: the fallback, as scheduler.file_timers
    stage_hours: bd.stage_hours || null,
    stall_after_h: bd.stall_after_h || null,
    return_again_after_h: bd.return_again_after_h ?? null,
    circuit_breaker: bd.circuit_breaker ?? null,
    entry_text: Object.fromEntries(Object.values(rulesets).flatMap((r) => (r.entry_refusals || []).map((e) => [e.event, e.blocked_by]))),
    from_files: { required_checks: pt.required_checks !== undefined, required_at_merge: rd.required_checks !== undefined, size_band: pt.size_band !== undefined, timers: !!bd.timers },
  };
  // every event name a ruleset mentions becomes an event of the machine ("voided_by -> events")
  const names = new Set();
  for (const g of Object.values(gates)) { Object.keys(g.voids).forEach((e) => names.add(e)); g.keeps.forEach((e) => names.add(e)); }
  return { id: "bifrost-ticket", type: "parallel", regions: GATE_ORDER, gates, cfg, ruleset_events: [...names].sort(), versions: Object.fromEntries(GATE_ORDER.map((g) => [g, gates[g]?.version])), problems };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const dir = process.argv[2] || RULESETS_DIR, why = gateFilesWhy(dir);
  if (why !== null) { console.error(GATE_FILES_REFUSAL.replace("%s", () => why)); process.exit(1); }
  const cfg = generateConfig(loadRulesets(dir));
  process.stdout.write(JSON.stringify(cfg, null, 2) + "\n");
  if (cfg.problems.length) { console.error("PROBLEMS:", cfg.problems.join("; ")); process.exit(1); }
}
