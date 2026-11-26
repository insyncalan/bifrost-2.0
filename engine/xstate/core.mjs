// Bifrost 2.0 state engine, the pure part (X.2). No clock, no I/O, no XState here: a context, an event, a result.
// `derive` computes the stage from the evidence; `handlers` apply one event to a copy of the context; `applyVoid` reads voided_by lines
// from the ruleset config (never from code). The machine (machine.mjs) wraps these in XState v5; the Python adapter (X.3) talks to it.
// Folded 24-11: old 5 and 6 are ONE stage, 5 "Ready to merge"; renumbered 24-11 (Human via Wanda M18014): Merged is 6 and Released is 7, eight stages with no hole.
// The old ledger's ids (0 to 8) are kept on the import side only: see OLD_STAGE_NAMES and the MIGRATED handler.
export const STAGE_NAMES = {0: "Backlog", 1: "Ready to build", 2: "Building", 3: "PR open", 4: "In reads", 5: "Ready to merge", 6: "Merged", 7: "Released"};
export const OLD_STAGE_NAMES = { 0: "Ticket review", 1: "Not started", 2: "Building", 3: "PR open", 4: "In reads", 5: "Reads passed", 6: "Merge ready", 7: "Merged", 8: "Released" };
export const GATE_ORDER = ["LINT", "BUILDER", "CI_SCAN", "PT_MAP_CI", "READ", "MERGE_ARGOS", "DONE", "TAG"];
// the stage a gate has reached once it has approved (TAG's stage_to differs from the page; see X notes)
// X.2 A2 (Wanda 26-11 07:37): the configuration (generate.mjs `reached`) and the gate approval (gateApproved, applyVoid's landing) follow the gate
// file's stage_to, not this constant. LIMIT: the derived stage does not (this table, and deriveChain/derive, hand code with the same numbers); a file
// whose stage_to differs from this table moves when its gate approves, not the stage the row derives (X.2 A2: READ stage_to 6 leaves the row at 5, READ open).
export const GATE_REACHED = { LINT: 1, BUILDER: 2, CI_SCAN: 3, PT_MAP_CI: 4, READ: 5, MERGE_ARGOS: 6, DONE: 7, TAG: 7 };
export const ROLES = ["FDE", "Product Manager", "Head", "Human", "CI", "Scheduler", "wanda"];
export const CLOSE_KINDS = ["superseded", "duplicate", "withdrawn"];
const EXACT_TAG = /^v\d+\.\d+\.\d+$/;
// what a gate clears when it is voided: the evidence it had recorded
export const VOID_CLEARS = { LINT: ["lint"], BUILDER: ["builder"], CI_SCAN: ["ci_scan"], PT_MAP_CI: ["checks", "pt_ok"], READ: ["read", "merge_state"], MERGE_ARGOS: [], DONE: ["done"], TAG: [] };
export const DEFAULT_CONFIG = {
  required_checks: ["Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards"],
  required_at_merge: ["Scan"],
  size_band: { normal_under: 400, split_over: 800 },
  timers: { stage0_assign_after_h: 4, check_every_h: 4, alert_after_h: 8, super_alert_after_h: 12, balance_every_h: 4, deep_dive_every_h: 6, release_builder_after_idle_h: 2, cut_alert_after_h: 6, stage1_escalate_after_h: 4 },
};

export const LEADS = ["cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill"];
export const KINDS = ["superseded", "not-planned", "duplicate", "shipped"];

export class Refused extends Error { constructor(reason) { super(reason); this.reason = reason; } }

export function newContext() {
  return { v: 2, exists: false, closed: null, held: null, pinned: null, author_actor: null, body_hash: null, points: [],
    lint: null, builder: null, map: null, pr: null, ci_scan: null, checks: {}, pt_ok: null, size_reason: null, read: null, fixers: [],
    merge_state: null, parts: null, merged: null, done: null, tag: null, flags: {}, last_void: null,
    owner: null, release: null, disposition: null, verdict: null, ledger_pr: null, legacy: null, imported: null,
    work_state: "queued", work_state_since: 0, evidence_ts: null, waiting_on: null, stalled: false, stalled_ts: null,        // 24-11 work-state (Human ruling ~19:30): beside the stage, never a stage
    new_head_at_5: null,                                                              // the head that arrived while the row was Ready to merge, until its scan and its checks are there
    build_logs: [], build_logs_past: [], build_stayed: null, build_told: [], wait_cleared: null, evidence_at: null, stage_return: null,                                               // 3.12: the logs of THIS visit to Building ({1: ..., 2: ...}); the last stop, with its logs
    edit_alarm: null,                                                                  // ruling 2, 25-11: an edit of a merged or released row, told to the Head; the stage stays
    late_alarm: null,                                                                  // a revert or a wrong tag seen on a closed row (ruling C): told to the Head, moves nothing
    gh: null, gh_alarm: null,                                                         // 4.5: the last observed GitHub state of the issue, and the mismatch with the ledger (an alarm) when there is one
    loops: {},                                                                       // 24-11 loop caps: { "<stage>": { attempts: {key: n}, overruns, escalated: null | {...}, since_ts, resolved: [] } }
    stage: 0, blocked_by: "no ticket yet", stage_since: 0, last_ts: 0, version_events: 0 };
}

const need = (e, ...keys) => { const m = keys.filter((k) => e[k] === undefined || e[k] === null); if (m.length) throw new Refused(`${e.kind} is missing ${m.join(", ")}`); };
// boxes 4.4, 1.12, X.12 (Jarvis 25-11 13:18, M21090): the words of an event are text with a letter or a digit that shows. At the door only: what the log holds folds
const SAYS = /(?!\p{Default_Ignorable_Code_Point})[\p{L}\p{N}]/u;
const needWords = (e, rs, ...keys) => { if (!rs.fold) for (const k of keys) if (typeof e[k] !== "string" || !SAYS.test(e[k])) throw new Refused(`${e.kind}: ${k} must be text with a letter or a digit in it, not ${cut(JSON.stringify(e[k]), 40)}`); };
const saysSomething = (e, rs, ...keys) => needWords(e, rs, ...keys.filter((k) => e[k] !== undefined && e[k] !== null));      // where it may be left out: when it is given it says something (the Head 25-11 13:54, M21122)
export const who = (x) => String(x ?? "").trim().toLowerCase();                                  // a name is the same name in other letters or with a space
// N4 (Jarvis 26-11 07:24, 08:10, v3 08:48): a name is MISSING when it is null, undefined or blank after trim ('null' is a name, '()' stays as is). A missing name on either side is never a match:
// at samePerson and names() and at each place that compares names, each keeping its own compare (=== at REVIEW_APPROVE, who() elsewhere): never routed through samePerson
export const isMissingName = (x) => x === null || x === undefined || String(x).trim() === "";
// `said` names `actor`: the words of the one stand, side by side, among the words of the other ("@reader-1", "reader-1, x", "x and Anna B.", a reader "reader-1 <mail>"). A name of one person inside another's is taken as that person: the safe side
const ends = (w) => { let a = 0, b = w.length; while (a < b && "._-".includes(w[a])) a += 1; while (b > a && "._-".includes(w[b - 1])) b -= 1; return w.slice(a, b); };
const words = (x) => who(x).split(/[^\p{L}\p{N}._-]+/u).map(ends).filter(Boolean).join(" ");
export function names(said, actor) {
  if (isMissingName(said) || isMissingName(actor)) return false;
  const a = ` ${words(who(actor).replace(/[<(][^<>()]*[>)]/g, " "))} `, b = ` ${words(said)} `;      // (a reader's mail or long name in brackets is not the name)
  return who(said) === who(actor) || (a.trim() !== "" && b.trim() !== "" && (b.includes(a) || a.includes(b)));
}
// ALAN 25-11 12:47 (R11, FINAL): at the doors of READ_APPROVE, REVIEW_APPROVE and AMENDMENT_APPROVED only, never in a replay: a name has a letter or a digit, and is the same without zero-width characters, in NFKC, and without brackets round the whole (no word outside them)
const plain = (x) => String(x).replace(/[\p{Cf}\p{Default_Ignorable_Code_Point}]|(?!\s)\p{Cc}/gu, "").normalize("NFKC");
function named(e) { if (!/[\p{L}\p{Nd}]/u.test(plain(e.actor))) throw new Refused(`${e.kind}: actor has no letter or digit: it names nobody`); }
export function samePerson(said, actor) {
  if (isMissingName(said) || isMissingName(actor)) return false;
  const a = plain(actor);
  return names(said, actor) || names(plain(said), words(a.replace(/[<(][^<>()]*[>)]/g, " ")) ? a : words(a));
}
export const cut = (t, n) => [...t].slice(0, n).join("");                                        // the first n characters, never half of one (a string is iterated by code point)
const sameSet = (a, b) => a.every((x) => b.includes(x)) && b.every((x) => a.includes(x));      // the same point twice is one point (INV s5)

// ---- the one place a stage is computed ---------------------------------------------------------------------------------------
// Alan's fold ruling (Wanda 25-11 00:35): a new head at "Ready to merge" goes to In reads AT ONCE, with this reason, and waits there for its scan and its checks.
// It is held only while they are MISSING: any void (a red or skipped check, a changed map or body) ends the hold in applyVoid and takes the row where the ruleset says; a new head
// whose size needs a split or a reason is never held (NEW_COMMIT).
export const NEW_HEAD_AT_5 = "scan and checks missing on the new head";
export const sizeBlocks = (s, cfg) => { const n = (s.pr && s.pr.size) || 0; return n > cfg.size_band.split_over || (n >= cfg.size_band.normal_under && !s.size_reason); };
export function heldAt4(s, cfg = DEFAULT_CONFIG) {
  const pr = s.pr;
  if (!pr || pr.state !== "open" || s.new_head_at_5 !== pr.head) return false;
  const on = (n) => (s.checks[n] && s.checks[n].head === pr.head ? s.checks[n].result : null);
  return !s.ci_scan || s.ci_scan.head !== pr.head || cfg.required_checks.some((n) => on(n) === null);
}
// 6.8 (Wanda 26-11 11:58; the Human 11:48: no row into stage 5 unless compliant): the hold names each piece still missing on the new head, after the fixed words (ci_scan, then the required checks in their order)
export function newHeadText(s, cfg = DEFAULT_CONFIG) {
  const pr = s.pr, on = (n) => !!s.checks[n] && s.checks[n].head === pr.head;
  const missing = [...(!s.ci_scan || s.ci_scan.head !== pr.head ? ["ci_scan"] : []), ...cfg.required_checks.filter((n) => !on(n))];
  return missing.length ? `${NEW_HEAD_AT_5}: ${missing.join(", ")}` : NEW_HEAD_AT_5;
}
const NEW_HEAD_AT_3 = "scan missing on the new head";
const heldAt3 = (s) => !!s.new_head_at_3 && !!s.pr && s.pr.state === "open" && s.new_head_at_3 === s.pr.head && !(s.ci_scan && s.ci_scan.head === s.pr.head);      // R5a: a row at 3 stays at 3, its scan is owed there
export function deriveChain(s, cfg = DEFAULT_CONFIG) {
  if (!s.exists) return [0, "no ticket yet"];
  if (s.legacy) return [s.legacy.stage, `imported from the old ledger at stage ${s.legacy.stage}${s.legacy.old_stage !== undefined && s.legacy.old_stage !== s.legacy.stage ? ` (old stage ${s.legacy.old_stage}${s.legacy.stage === 4 ? ": no green read on the head on record" : ""})` : ""} (${s.legacy.src || "no src"}): no gate evidence yet`];   // 7.1: the first evidence event hands over to the gates
  if (s.merged && s.pr && s.pr.state === "merged") return afterMerge(s);
  const lint = s.lint;
  if (!lint) return [0, "waiting for REVIEW APPROVE"];
  if (lint.hash !== s.body_hash) return [0, `body changed after stamp ${lint.hash} (now ${s.body_hash})`];
  if (lint.ready_hash !== s.body_hash) return [0, "waiting for the Ready check"];
  const b = s.builder;
  if (!b || b.points_hash !== s.body_hash) return [1, !b ? "waiting for a builder" : "points changed after the builder was assigned"];
  const pr = s.pr;
  if (!pr || pr.state === "closed") return [2, pr ? "PR closed unmerged" : "no PR yet"];
  if (!s.map) return [2, "no point map drafted"];
  if (heldAt4(s, cfg)) return [4, newHeadText(s, cfg)];
  if (heldAt3(s)) return [3, NEW_HEAD_AT_3];
  if (!s.ci_scan || s.ci_scan.head !== pr.head) return [2, `ci_scan not recorded on head ${cut(pr.head, 8)}`];
  const bad = notGreen(s, cfg.required_checks);
  const latched = !!s.pt_ok && s.pt_ok.head === pr.head;
  if (bad && !latched) return [3, bad];
  const size = pr.size || 0;
  if (size > cfg.size_band.split_over) return [3, fmt((cfg.entry_text && cfg.entry_text.SIZE_BAND_EXCEEDED) || "PR is <size> lines: over <split>, split it", { size, split: cfg.size_band.split_over })];   // the entry refusal of PT_MAP_CI: its words come from the file
  if (size >= cfg.size_band.normal_under && !s.size_reason) return [3, `PR is ${size} lines: needs a size_reason`];
  const r = s.read;
  if (!r) return [4, "no read yet"];
  if (r.verdict !== "APPROVE") return [4, "the last read is CHANGES"];
  if (r.head8 !== cut(pr.head, 8)) return [4, `the read is for ${r.head8}, the head is ${cut(pr.head, 8)}`];
  const covered = r.points, wanted = Object.keys(s.map.points);
  if (!sameSet(wanted, s.points)) return [4, "the point map does not list the points of the ticket"];      // a body edit or an amendment changed the points after the map
  if (!sameSet(covered, wanted)) return [4, `read covers ${covered.filter((x) => wanted.includes(x)).length} of ${wanted.length} points`];
  // stage 5 "Ready to merge" (folded 24-11): the read is approved on the exact head; what the merge still waits for is the reason, not another stage
  const late = notGreen(s, [...cfg.required_checks, ...cfg.required_at_merge]);
  if (late) return [5, late];
  if (s.merge_state !== "clean") return [5, `merge state is ${s.merge_state || "unknown"}, not clean`];
  return [5, null];
}

function notGreen(s, names) {
  const head = s.pr.head;
  for (const n of names) {
    const c = s.checks[n];
    if (!c) return `${n} is missing`;
    if (c.head !== head) return `${n} is for another head`;
    if (c.result !== "green") return `${n} is ${c.result}`;
  }
  return null;
}

function afterMerge(s) {
  const p = s.parts;
  if (p && s.flags.dropped) return [5, DISAGREE];                                        // a part is dropped between the parts: they are named again first (ruling g)
  if (p && p.merged.length < p.y) return [5, `PARTIAL ${p.merged.length} of ${p.y}: waiting for the other parts`];
  const { done, tag, merged: m } = s;
  const dv = s.flags && s.flags.done_void;
  if (dv && !done) {                                                    // 2.10 (Jarvis 26-11 08:38): the done-check is void, the stage stays (a merge and a release are facts); the row says what it waits for
    if (Number.isInteger(dv.at)) return [dv.at, `${dv.text}; ${dv.at >= 7 ? "label withheld: the tag check has not passed" : "waiting for a new done-check on the merged head"}`];      // (only a tag check was cleared: no done-check to stand in for)
    const [at, why] = afterMerge({ ...s, flags: { ...s.flags, done_void: null }, done: m.imported ? { imported: true } : { head8: cut(m.head, 8) } });
    return at >= 7 ? [7, why === null ? dv.text : `${dv.text}; ${why}`] : [6, `${dv.text}; waiting for a new done-check on the merged head`];
  }
  if (m.imported) {                                                       // 7.1: merged and released by facts imported from the old ledger (GitHub merge, release.json)
    // Q20 (ruled 25-11): its merged head is not known, so no done-check can name it: a passed check of an exact tag of our own releases it. A done-check of "" is not the imported fact, nor does it take that fact away
    const fact = !!done && !s.done_withdrawn && m.withdrawn !== true && (done.imported || m.release_fact === true);
    const checked = !!tag && !tag.imported && (tag.verified === true || (tag.again === true && tag.verified === null)) && !tag.wrong && !s.done_withdrawn && m.withdrawn !== true;      // (m.withdrawn: a row stored by 0083983 or 2cd7a68)
    if (!fact && !checked) return [6, "merged (imported from the old ledger): waiting for the done-check on the merged head"];
    if (!tag || !tag.exact) return [6, "waiting for an exact release tag"];
    if (tag.wrong) return [7, "label withheld: the tag is wrong for this release"];
    return [7, tag.verified === true ? null : "label withheld: imported from the old ledger, released by release.json; the tag check is not recorded" + (m.unknown_pr ? "; no merged PR on record" : "")];
  }
  if (!done || done.head8 !== cut(m.head, 8)) return [6, "waiting for the done-check on the merged head"];
  if (!tag || !tag.exact) return [6, "waiting for an exact release tag"];
  if (tag.wrong) return [7, "label withheld: the tag is wrong for this release"];
  if (tag.verified === true) return [7, null];
  return [7, tag.verified === null ? "label withheld: the tag check has not passed" : "label withheld: the tag check missed a point"];
}

const DISAGREE = "part count changed: titles and row disagree";                                    // the words of MERGE_ARGOS.json PART_COUNT_CHANGED
// plan box 2.12: the PR title on the Head's MERGED of a part: `Row <id> part <x> of <y>: ...`, x at most y, y the Ledger row's part count (PARTS_SET y). At the door only: what the log holds folds
const PART_TITLE = /^Row (\d+) part (\d+) of (\d+): \S/;
const partTitleWrong = (t, y) => {
  const m = typeof t === "string" ? PART_TITLE.exec(t) : null;
  if (!m) return `the PR title is not 'Row <id> part <x> of <y>: ...' (${cut(JSON.stringify(t ?? null), 60)})`;
  if (Number(m[2]) > Number(m[3])) return `the PR title says part ${m[2]} of ${m[3]}: x is more than y`;
  if (Number(m[3]) !== y) return `the PR title says ${m[3]} parts, the Ledger row has ${y}`;
  return null;
};
// box 2.12 rulings (Wanda 26-11 08:05, WO-M22746; the title form PROVISIONAL, ALAN), on top of Lang's partTitleWrong (which says x > y and y not the Ledger's):
// Q7 the form `Row <id> part <x> of <y>: <what>`, F4 <what> says something (SAYS), Q5 x is not 0, Q6 numbers are numbers. Q4 (the row id) is the ledger's: the machine does not know the row's name.
// Q1 (a part's MERGED must name its title) is not here: Wanda 26-11 08:48 (WO-M22804) landed 2.12 without it; Q1 is its own change after Lang moves his three files
const PART_FORM = "Row <id> part <x> of <y>: <what>";
const partTitleRuled = (t, y) => {
  const m = typeof t === "string" ? PART_TITLE.exec(t) : null;
  if (!m) return `the PR title is not '${PART_FORM}' (${cut(JSON.stringify(t ?? null), 60)})`;
  if (!SAYS.test(t.slice(t.indexOf(": ") + 2))) return `the PR title says nothing after the colon: <what> needs a letter or a digit that shows (${cut(JSON.stringify(t), 60)})`;
  if (Number(m[2]) === 0) return `the PR title says part ${m[2]} of ${m[3]}: parts count from 1`;
  return partTitleWrong(t, y);
};
const disagrees = (s) => !!(s.flags.disagree || (s.parts && s.parts.disagree) || (s.last_void && s.last_void.event === "PART_COUNT_CHANGED"));      // (the two last: a row stored before it was kept)
const NOBODY_READ = "the read is by nobody (its reader has no name with a letter or a digit): somebody reads it";      // N4 (the Head 25-11 13:48, M21119; FINAL: ALAN 25-11 14:31 item 3 "N4 yes (no real reader name = does not count)", PROV lifted)
const nobodyRead = (s) => !!s.read && s.read.verdict === "APPROVE" && !(typeof s.read.actor === "string" && /[\p{L}\p{Nd}]/u.test(plain(s.read.actor)));
const OWN_READ = "the read is by one who built, fixed or wrote this change: a different reader reads it";
// who built and who fixed the change in an earlier PR of the row: the same number, or the head it is at. Of another PR that did not merge: who fixed it or pushed to it (the Head 25-11 07:17, PROVISIONAL)
// a part whose merge was taken back (a revert or a drift, also of one the row does not hold) is no merged part: who fixed it does not read its re-land (ruling e, M20417, PROVISIONAL)
const takenBack = (s, pr) => (s.taken_back || []).includes(String(pr));
const earlier = (s) => (s.pr.past || []).flatMap((x) => (x.number === s.pr.number || x.heads.some((h) => h === s.pr.head || ofHead(h, s.pr.head) || ofHead(s.pr.head, h)) ? x.who : x.merged && !takenBack(s, x.number) ? [] : x.pushed || []));
// N5 (ALAN 25-11 14:31 item 4): R11's forms (brackets round the whole, zero-width characters, NFKC) at the MERGED door too; the row says so as MERGED does. A replay folds (MERGED checks it only live)
const ownRead = (s) => !!(s.read && s.pr && [...(s.pr.builders || []), ...earlier(s), ...s.fixers, s.builder && s.builder.actor, s.author_actor].some((x) => x && samePerson(x, s.read.actor)));
// the test a flaky mark names; one stored by older code may be no text: the same value is the same test, in any order of its keys
const sorted = (v) => (Array.isArray(v) ? v.map(sorted) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])])) : v);
const sameTest = (a, b) => JSON.stringify(sorted(a ?? "?")) === JSON.stringify(sorted(b ?? "?"));
const flaky = (s) => (s.blocked_points && s.blocked_points.length ? `a named test is flaky (${cut([...new Set(s.blocked_points.map((b) => (typeof b.test === "string" ? b.test : "?")))].join(", "), 120)})` : null);      // INV:49, ruling 12 as the Head widened it 25-11 07:10 (PROVISIONAL)      // [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R6: 'keep, and a second way out (CI says it is stable)' (lang-open-rulings-25-11.md:115); Lang stale-labels-6a3ee89 (row 165 on 6a3ee89)]
// an amendment the closed row refused (the Head 25-11 08:30, FINAL since M20359: ALAN 37): it lands nothing; it is asked again, or the text that stands is stamped again
const AMENDMENT_REFUSED = "an amendment came while the row was closed and did not land: ask for it again, or approve the text that stands again";      // (the words: N9, the Head 25-11 13:49, M21120)
// in the order they were told, one of an earlier close first, until each is answered; told again, its last place counts
function amendmentsRefused(s, e) {
  if (!Array.isArray(e.refused_amendments) || !e.refused_amendments.length) return;
  const told = e.refused_amendments.map(String);
  s.flags.amendment_refused = [...[].concat(s.flags.amendment_refused || []).filter((h) => !told.includes(h)), ...told];
}
// asked again: it settles itself and what was told before it, not a newer one; another hash settles nothing (E1, PROVISIONAL)
function amendmentAsked(s, hash) {
  const l = [].concat(s.flags.amendment_refused || []), left = l.slice(l.indexOf(String(hash)) + 1);
  if (left.length) s.flags.amendment_refused = left; else delete s.flags.amendment_refused;
}
// R12 (Lang B, ALAN 25-11 12:47, PROVISIONAL; ALAN 14:31 item 7 "R12 read before the fresh scan does not count" lifted only that point [corrected 26-11 (Lang 08:11): the rest of Lang B stays PROVISIONAL]): an old row whose scan was given before its map: no merge without a scan after the map, and then a new read
const EARLY = "given before the point map: ";
const earlyScan = (s) => (s.ci_scan && s.ci_scan.before_map ? `the scan was ${EARLY}a scan after the map is owed, and then a new read` : s.read && s.read.before_map ? `the scan of the read was ${EARLY}a new read is owed` : null);
const ODD_MERGE = "the merge state was told of a PR that cannot be read: it is asked again";
const oddMerge = (s) => (s.merge_odd === true && s.merge_state === "clean" ? ODD_MERGE : null);
const NO_SIZE = "the PR's size is not checked: a NEW_COMMIT names it";                             // the Head 25-11 06:41: no size is not checked, never 0
const escalatedText = (e) => `escalated to ${e.to} after ${e.at_attempt} attempts: ${e.action}`;
const returns = (s) => s.flags.escalated.returns ?? s.flags.back_to_4_from_5 ?? 2;                  // a row stored before the number was kept: its count, then the cap of that time
const backText = (s) => `escalated to ${s.flags.escalated.role} after ${returns(s)} return${returns(s) === 1 ? "" : "s"}: ${s.flags.escalated.reason}`;
const holdText = (s) => `on hold: ${s.held.why || s.held.reason || "no reason recorded"}`;
const holds = (k, cfg) => !(cfg && cfg.loops && cfg.loops[k] && cfg.loops[k].holds === false);      // ruling 7, 25-11: a shard failure escalates and holds nothing (macOS never blocks)
export function derive(s, cfg = DEFAULT_CONFIG, free = false) {      // free: as if it were not on hold
  let [stage, blocked] = deriveChain(s, cfg);
  const p = s.parts;
  if (s.exists && p && p.merged.length >= 1 && p.merged.length < p.y)
    [stage, blocked] = [5, `PARTIAL ${p.merged.length} of ${p.y}: waiting for the other parts (the open part is at stage ${Math.min(stage, 5)})`];
  if (p && p.follow_up_missing && stage === 5 && blocked === null) blocked = p.follow_up_missing;      // MERGED refuses it: the row says so also when a later void has hidden the line
  // what MERGED refuses beside the evidence: the row says so, PARTIAL or not
  for (const why of [disagrees(s) ? DISAGREE : null, ...(s.pr && s.pr.state === "open" ? [s.pr.size === null ? NO_SIZE : null, nobodyRead(s) ? NOBODY_READ : null, ownRead(s) ? OWN_READ : null, s.flags.amendment_refused ? AMENDMENT_REFUSED : null, earlyScan(s), flaky(s), oddMerge(s)] : [])])
    if (why && stage === 5 && !(blocked || "").includes(why) && (blocked === null || blocked.startsWith(DISAGREE) || blocked.startsWith(NO_SIZE) || blocked.startsWith(NOBODY_READ) || blocked.startsWith(OWN_READ) || blocked.startsWith(AMENDMENT_REFUSED) || blocked.includes(EARLY) || blocked.startsWith("PARTIAL "))) blocked = blocked === null ? why : `${blocked}; ${why}`;
  // the holds are part of the derived stage: an escalated loop holds its stage (I2); the second return from Ready to merge holds the row at 4 until the Head resolves it (ruling A, 25-11 01:25)
  // N6 (PROVISIONAL, ALAN: Wanda 26-11 07:37, the 08:00 retro): a row with parts merged wholly (an old log's merge let in while its open part's loop was escalated) shows its own stage (6 or on);
  // the escalation is not held here, it stays in s.loops and in /api/escalations until LOOP_RESOLVED. The live door refuses that merge (readyToMerge), so only an old log gets here.
  const whole = !!(s.parts && s.merged && stage >= 6);
  for (const [k, st] of Object.entries(s.loops || {})) if (st.escalated && stage > Number(k) && holds(k, cfg) && !(isPartial(s) && OPEN_PART.has(Number(k))) && !(whole && OPEN_PART.has(Number(k)))) [stage, blocked] = [Number(k), escalatedText(st.escalated)];
  if (s.flags.escalated && stage === 5 && !(s.merged && s.pr && s.pr.state === "merged")) [stage, blocked] = [4, backText(s)];
  // DR16 (firm, 25-11): a hold stops an advance: facts are recorded and count at the clear.
  if (!free && s.held && Number.isInteger(s.hold_stage) && stage > s.hold_stage) [stage, blocked] = [s.hold_stage, holdText(s)];
  return [stage, blocked];
}

// ---- the loops (24-11): do / verify / count / cap / escalate. Counters saturate at the cap (more facts are counted in `overruns`, a fact is always recorded); while a
// loop is escalated the stage cannot advance past it and blocked_by says why; leaving the stage downward, or LOOP_RESOLVED by a named role, resets it. Clock outside the machine.
export const SEES_EVERY_ESCALATION = "wanda";                                                   // Alan 24-11, Wanda 25-11 00:35: whoever owns an escalation, Wanda sees it
// the hour steps of the ruled stages (BUILDER.json stage_hours): the scheduler says which step an event is; the machine only remembers the highest one done in this stage
function stepDone(s, e) { if (Number.isInteger(e.step)) s.flags.sched_step = Math.max(s.flags.sched_step ?? -1, e.step); }
// What a lower stage does to a count: a loop with `keep_until` in its gate file (stage 4: until 5, ruled 25-11 00:58) keeps it, escalation included, until the ticket gets there; a stage 2
// count is kept for the one STAGE_RETURN to stage 1 (ruled 25-11 00:35, C); every other way down is a fresh count.
// The stage the OPEN part of a PARTIAL row stands at (its own evidence); for every other row the row's stage.
const OPEN_PART = new Set([3, 4]);                                                              // Q11: the loops the open part of a PARTIAL row can stand in, beside its own (5)
const isPartial = (s) => !!(s.parts && s.parts.merged.length >= 1 && (s.parts.merged.length < s.parts.y || s.flags.dropped));
export function openPartAt(s, cfg = DEFAULT_CONFIG) { return s.exists && s.stage === 5 && isPartial(s) ? Math.min(deriveChain(s, cfg)[0], 5) : s.stage; }
const freeStage = (s, cfg) => (s.held && s.exists ? derive(s, cfg, true)[0] : s.stage);
export function settleLoops(s, cfg = DEFAULT_CONFIG) {
  s.loops = s.loops || {};
  const free = freeStage(s, cfg);                                                                // on hold: the loops go with the row as it would stand without the hold
  for (const [k, st] of Object.entries(s.loops)) {
    const L = Number(k);
    const at = OPEN_PART.has(L) ? openPartAt({ ...s, stage: free }, cfg) : free;                                             // Q11: the open part of a PARTIAL row is in reads while the row shows 5
    if (at < L && cfg.loops && cfg.loops[k] && cfg.loops[k].keep_until !== null && cfg.loops[k].keep_until !== undefined) continue;
    if (st.kept_for_return) { if (at === L - 1) continue; delete st.kept_for_return; }
    if (at < L && st.escalated) { st.attempts = {}; st.overruns = 0; continue; }                   // Q5: the counters are fresh, the escalation stays until its resolver
    if (at < L || (at > L && !st.escalated)) { delete s.loops[k]; continue; }      // the ticket left this stage downward, or moved on with nothing escalated: a fresh count next time
  }
}
function showEscalation(s, cfg) {                                                                  // last word of finish(): blocked_by says why a held ticket does not move
  for (const [k, st] of Object.entries(s.loops || {})) if (st.escalated && holds(k, cfg) && (s.stage === Number(k) || st.kept_for_return || (isPartial(s) && OPEN_PART.has(Number(k))))) s.blocked_by = escalatedText(st.escalated);
  if (s.flags.escalated && s.stage === 4 && !(s.loops && s.loops["4"] && s.loops["4"].escalated)) s.blocked_by = backText(s);
}

export function countLoop(s, kind, e, ts, cfg) {
  // Q11 (25-11, provisional with ruling 7): a CHANGES read of the open part of a PARTIAL row counts in the loop of In reads; a shard failure of a Released row counts as the done-check's
  const at = freeStage(s, cfg), L = kind === "READ_CHANGES" ? 4 : kind === "CHECK_RED" ? openPartAt({ ...s, stage: at }, cfg) : kind === "SHARD_FAILED" && at === 7 ? 6 : at;
  const lp = cfg.loops && cfg.loops[L];
  if (!lp || !lp.counts.includes(kind)) return false;
  if (kind === "NEW_COMMIT") return false;                                                    // a real new head leaves the stage: it is counted as a return (finish); the ones that stay are not counted
  if (e.head !== undefined && s.pr && e.head !== s.pr.head && !((kind === "CHECK_RED" || kind === "CHECK_SKIPPED") && ofHead(e.head, s.pr.head)) && !(kind === "READ_CHANGES" && cut(String(e.head), 8) === cut(s.pr.head, 8))) return false;                      // about another head: a fact, not a run of this stage
  s.loops = s.loops || {};
  const st = s.loops[L] || (s.loops[L] = { attempts: {}, overruns: 0, escalated: null, since_ts: ts, resolved: [] });
  const key = lp.same ? String(e[lp.same] ?? e.name ?? "unknown").replace(/^__proto__$/, "__proto__ ") : "_";                      // no cause given: the failing check's own name is the cause (updated plan item 4)
  const n = Object.hasOwn(st.attempts, key) ? st.attempts[key] : 0, before = L === 5 ? s.flags.back_to_4_from_5 || 0 : 0;       // Q8: a return by a new head and a refused merge are one count
  if (lp.cap === null) { st.attempts[key] = n + 1; return true; }                             // I6: a queue is recorded, never escalated
  if (n >= lp.cap) { st.overruns += 1; return true; }                                         // I1: saturated; the fact is still counted
  st.attempts[key] = n + 1;
  if (n + 1 + before >= lp.cap && !st.escalated) {
    st.escalated = { to: lp.escalate_to, at_attempt: n + 1, since: ts, action: lp.action, key, resolved_by: lp.resolved_by, visible_to: [SEES_EVERY_ESCALATION] };
    if (holds(L, cfg) && s.stage >= L) s.blocked_by = escalatedText(st.escalated);
  }
  return true;
}

// ---- work_state (24-11, design section 10): what is happening to the row now, beside its stage. A field of the context, never a state region and never a gate.
// hold and waiting_on are RECORDED by signed events; done_pending_check, active and queued are computed from the evidence; stalled is written by the Scheduler (the only clock).
// Counters of the loops are untouched by every one of them. Order when more than one could apply: hold, waiting_on, done_pending_check, stalled, active, queued.
export const WORK_STATES = ["queued", "active", "waiting_on", "hold", "stalled", "done_pending_check"];
export const EVIDENCE_EVENTS = new Set(["PR_OPENED", "NEW_COMMIT", "MAP_DRAFTED", "CI_SCAN_GREEN", "CHECK_GREEN", "CHECK_RED", "CHECK_SKIPPED", "READ_APPROVE", "READ_CHANGES", "MERGED", "DONE_CHECK", "ACTIVITY"]);
export function workStateOf(s) {
  if (s.held) return "hold";
  if (s.waiting_on) return "waiting_on";
  if (s.stage === 6 && !s.done) return "done_pending_check";                                  // merged (stage 6) and no DONE_CHECK recorded yet
  if (s.stalled) return "stalled";
  if (s.evidence_ts !== null && s.evidence_ts !== undefined) return "active";
  return "queued";
}
export function settleWorkState(s, ts) {
  const w = workStateOf(s);
  if (w !== s.work_state) { s.work_state = w; s.work_state_since = ts; }
}

// ---- 4.5: the closed state follows the OBSERVED GitHub close; a mismatch is an alarm, never a silent correction.
// A row closes by observation only when nothing is owed any more: Released with the tag check passed. A close seen earlier (GitHub closes at the merge, or somebody closes by
// hand) does not close the row, so the done-check and the tag check can still land.
export const delivered = (s) => s.stage === 7 && !!s.tag && s.tag.verified === true && !s.tag.wrong && !(s.flags && s.flags.done_void);      // 2.10 (Jarvis 26-11 08:38): no close while the done-check is void
// Q1 to Q3 (Jarvis 25-11 02:43, firm; ALAN 11:43): a reopened row passes a NEW tag check before it is shipped again; not planned and duplicate are never "shipped"; opposite looks of one second ship nothing
const notDone = (g) => typeof g.reason === "string" && ["not_planned", "duplicate"].includes(g.reason.trim().toLowerCase().replace(/[\s-]+/g, "_"));
function tagAgain(s) { if (s.tag && s.tag.verified === true) s.tag = { ...s.tag, verified: null, ...(s.merged && s.merged.imported ? { again: true } : {}) }; }      // again: a tag we checked ourselves, the row stays released (TAG.json ISSUE_REOPENED: to 7, the label withheld)
export function settleClosed(s, ts) {
  const g = s.gh, undone = !!g && notDone(g);
  if (!s.closed && g && g.state === "closed" && !g.overridden && !undone && !g.tie && delivered(s)) s.closed = { kind: "shipped", ref: "GitHub", reason: g.reason ?? "closed on GitHub", observed: g.seen_ts };
  let text = null;
  if (g && g.tie) text = "open and closed on GitHub in one second: not known until a later look";
  else if (g && g.state === "closed" && !s.closed) {
    if (g.overridden) text = "closed on GitHub, reopened in the Ledger";
    else if (s.stage < 6) text = `closed on GitHub${g.reason ? ` (${g.reason})` : ""} but not delivered: the Ledger has it at stage ${s.stage}`;
    else if (undone) text = `closed on GitHub as ${/dup/i.test(g.reason) ? "duplicate" : "not planned"}, the work is merged: never shipped by itself, the Head decides`;      // no stage in it: one alarm, one since
    else if (s.flags && s.flags.done_void) text = `closed on GitHub, but ${s.flags.done_void.text}: not closed in the Ledger until a new done-check`;      // 2.10 (Jarvis 26-11 08:38)
  } else if (g && g.state === "open" && s.closed) text = `closed in the Ledger (${s.closed.kind}) but open on GitHub`;
  else if (g && g.state === "open" && s.stage === 7) text = "Released in the Ledger but open on GitHub";      // ledger-rewrite plan 23-11 line 32: a mismatch is an alarm (ALAN 25-11 11:43)
  if (text === null) s.gh_alarm = null;
  else if (!s.gh_alarm || s.gh_alarm.text !== text) s.gh_alarm = { text, to: "Head", since: ts };
}

// What a gate says now: reached by the stage, except that in the wait at 4 for a new head the scan and the checks have not approved it (F13, INV "The rule").
export function gateApproved(s, g, cfg = DEFAULT_CONFIG, at) {      // at: the stage the gate approves at, its file's stage_to (the config's gates[g].reached; X.2 A2, Wanda 26-11 07:37)
  if (!Number.isInteger(at)) throw new Error(`gateApproved ${g}: no approval stage from the gate file`);
  if (s.stage < at) return false;
  if (heldAt3(s)) return g !== "CI_SCAN";
  if (!heldAt4(s, cfg)) return true;
  return g === "CI_SCAN" ? !!(s.ci_scan && s.ci_scan.head === s.pr.head) : g !== "PT_MAP_CI";
}

const PUSHED = new Set(["NEW_COMMIT", "HEAD_MOVED", "READER_FIX_PUSHED"]);
export function finish(s, ts, cfg, voided = true) {      // voided: this very event voided something (not another one of the same second)
  const old = s.stage, l5was = s.loops && s.loops["5"], refused = l5was && !l5was.escalated ? Object.values(l5was.attempts).reduce((a, b) => a + b, 0) : 0;
  [s.stage, s.blocked_by] = derive(s, cfg);
  if (s.held) s.hold_stage = Math.min(s.hold_stage ?? s.stage, s.stage); else if (Number.isInteger(s.hold_stage)) s.hold_stage = null;      // DR16: the ceiling goes down with a void, never up (null, not delete: XState merges the context, a deleted field comes back)
  settleLoops(s, cfg);
  if (s.new_head_at_3 && !heldAt3(s)) { s.new_head_at_3 = null; if (s.last_void && s.last_void.blocked_by === NEW_HEAD_AT_3) s.last_void = null; }
  if (s.new_head_at_5 && !heldAt4(s, cfg)) { s.new_head_at_5 = null; if (s.last_void && s.last_void.blocked_by === NEW_HEAD_AT_5) s.last_void = null; }
  if (s.stage >= 4 && !s.new_head_at_5 && s.pr && s.pr.state === "open" && deriveChain(s, cfg)[0] >= 4) s.pt_ok = { head: s.pr.head };   // the gate 3 -> 4 approved this head
  if (s.flags.done_void && !s.merged) delete s.flags.done_void;                               // 2.10: the merge is taken back, its done-check with it
  const lv = s.last_void;
  if (lv) {
    if (s.stage > lv.to_stage) s.last_void = null;
    else if ((s.blocked_by !== null || s.stage === lv.to_stage) && !(lv.blocked_by === NEW_HEAD_AT_5 && (s.blocked_by || "").startsWith(NEW_HEAD_AT_5))) s.blocked_by = lv.blocked_by;      // 6.8: the hold's own line names what is missing; the void line keeps the fixed words
  }
  // D4 (Wanda 24-11 19:39; no Alan record; Alan's own related word 25-11 12:47 'R3. keep the hold; count pushes and refused merges only'; cite fixed 26-11, Wanda 12:02): a row sent back from "Ready to merge" to In reads is counted by a saturating per-row flag (no limit); the SECOND return escalates to
  // Jarvis (the Head). Counted here, where the landing is known: a row that drops below 4, or a PARTIAL row that stays at 5, did not return to In reads.
  const pushed = s.flags.pushed_at_5 === ts && s.stage <= 4;      // also when a fact of the new head, told before it, says another line;                                          // N52 (the Head 25-11 06:46, PROVISIONAL, the Human's): a real push that lands below In reads is a return too
  delete s.flags.pushed_at_5;
  if (old === 5 && (pushed || (s.stage === 4 && lv && voided && lv.ts === ts && PUSHED.has(lv.event)))) {          // R3 (ALAN 25-11 12:47): a push is a return, a refused merge counts with it (Q8); a dirty state, a red and a CHANGES read (Q7) are none
             // Q7: a CHANGES read at 5 is not a return (it counts in the loop of In reads)
    const l5 = cfg && cfg.loops && cfg.loops[5], cap = l5 && l5.counts.includes("NEW_COMMIT") && l5.cap ? l5.cap : 2;        // ruling 6, 25-11: the cap is rule data (MERGE_ARGOS.json)
    s.flags.back_to_4_from_5 = Math.min(cap, (s.flags.back_to_4_from_5 || 0) + 1 + refused);      // Q8: refused merges count with it
    if (s.flags.back_to_4_from_5 >= cap) {
      s.flags.escalated = { to: "Jarvis", role: "Head", returns: cap, reason: `the same row went back from Ready to merge to In reads ${cap === 2 ? "twice" : `${cap} times`}${refused ? ", refused merges included" : ""} (last: ${lv.event})`, ts, visible_to: [SEES_EVERY_ESCALATION] };
      if (s.last_void) s.last_void.notify = [...new Set([...s.last_void.notify, "Head"])].sort();
    }
  }
  else if (old === 5 && s.stage < 5 && refused) {                                              // R3: a refused merge is not forgotten when something that is no return takes the row down
    const l5 = cfg && cfg.loops && cfg.loops[5];
    s.flags.back_to_4_from_5 = Math.min((l5 && l5.cap) || 2, (s.flags.back_to_4_from_5 || 0) + refused);
  }
  if (s.stage !== old || !s.stage_since) {
    s.stage_since = ts;
    delete s.flags.stuck_level; delete s.flags.paused_in_stage; delete s.flags.sched_step; delete s.flags.last_chase_ts; delete s.flags.paused_since_chase; delete s.flags.paused_since_evidence; delete s.flags.paused_since_check; for (const k of ["paused_since_balance", "assign_fde_ts", "ready_escalated", "last_balance_ts", "last_check_ts", "last_deep_dive_ts"]) delete s.flags[k]; delete s.flags.holds;      // leaving a stage clears its stuck flag and its hour steps
  }
  if (s.stage !== old) { s.evidence_ts = null; if (s.evidence_times) s.evidence_times = []; s.stalled = false; if ((s.build_logs || []).length) s.build_logs_past = [...(s.build_logs_past || []), ...s.build_logs]; s.build_logs = []; s.build_stayed = null; s.build_told = []; s.wait_cleared = null; s.evidence_at = null; if (s.build_evidence) s.build_evidence = null; }                   // a new visit to a stage starts with no evidence (queued); a hold and a wait stay
  settleWorkState(s, ts);
  settleClosed(s, ts);
  showEscalation(s, cfg);
  if (s.held && derive(s, cfg, true)[0] > s.stage) s.blocked_by = holdText(s);                     // only the hold keeps it here
  return s;
}

// ---- the void: read from the ruleset config ---------------------------------------------------------------------------------
const fmt = (text, ctx = {}) => Object.entries(ctx).reduce((t, [k, v]) => t.split(`<${k}>`).join(String(v)), text);

// Evidence that names its head (a scan, a check, a merge state) is compared with the head where it is used, and may come before its head does: these lines clear nothing above the row.
// the points are not the ones that were read: the read is void, wherever the row stands (ledger-rewrite-plan:131; READ.json SCOPE_CHANGE: "or a new points_version")
const POINTS_CHANGED = new Set(["POINTS_VERSION_CHANGED", "POINTS_EDITED", "NEWER_STAMP_OTHER_HASH", "POINT_MARKED_PROPOSAL"]);
const ABOUT_ONE_HEAD = new Set(["NEW_COMMIT", "REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN", "MERGE_OF_MAIN_PURE"]);
// 2.10 (Jarvis 26-11 08:38): the first change that a DONE or TAG line voids with to_stage "stays" (the line, with its event), or null
function staysLine(rs, changes) {
  for (const c of changes) for (const g of ["DONE", "TAG"]) { const v = rs.gates[g] && rs.gates[g].voids[c]; if (v && v.to_stage === "stays") return { event: c, blocked_by: v.blocked_by }; }      // (only these two fields: diagram.mjs counts a line as fired when its notify is read)
  return null;
}
// the time of an event as the reports say it (common.pin_text): 26-11-2026 08:38 Dubai; no clock is read
export function dubai(ts) {
  const d = new Date((ts + 4 * 3600) * 1000), two = (n) => String(n).padStart(2, "0");
  return Number.isFinite(d.getTime()) ? `${two(d.getUTCDate())}-${two(d.getUTCMonth() + 1)}-${d.getUTCFullYear()} ${two(d.getUTCHours())}:${two(d.getUTCMinutes())} Dubai` : `${ts} s`;
}
const voidRefused = (s, rs, what) => { if (!rs.fold && s.flags && s.flags.done_void) throw new Refused(`${what} is refused: ${s.flags.done_void.text}: refused until a new DONE_CHECK (APPROVE-DONECHECK by the Product Manager) on the merged head is recorded`); };      // 2.10: at the door only
export function applyVoid(s, rs, changes, ts, ctx, only = null) {
  const stage = s.stage, hits = [], below = [];
  if (changes.includes("ISSUE_REOPENED")) tagAgain(s);
  for (const g of GATE_ORDER) {
    const r = rs.gates[g];
    if (!r) continue;
    if (only && !only(g)) continue;                                                       // a line that applies only to some gates (a check named by that gate)
    for (const c of changes) if (r.voids[c]) { if (stage >= r.stage_from) hits.push([g, c, r.voids[c]]); else if (!ABOUT_ONE_HEAD.has(c)) below.push(g); }
  }
  if (s.builder) builtBy(s, s.builder.actor);                                                // (a void may take the builder)
  const clear = (g) => { for (const key of VOID_CLEARS[g]) s[key] = key === "checks" ? {} : null; };
  const hadDone = !!s.done, hadTagCheck = !!(s.tag && s.tag.verified === true), stays = staysLine(rs, changes);      // (2.10: the done-check or the tag check given before the change)
  for (const [g] of hits) clear(g);
  for (const g of below) clear(g);                                                        // the row stands below this gate now, what was given at it is void all the same (R2); it moves nothing
  if (changes.includes("DONE_APPROVAL_WITHDRAWN") && s.merged && s.merged.imported) { s.done_withdrawn = { tag: s.tag ? s.tag.name : null, seen: tagsSeen(s) }; if (s.tag) { const { after_withdrawal, again, ...tag } = s.tag; s.tag = { ...tag, verified: null }; } }      // kept as its own fact: the next void does not end it
  if (stays && s.merged && stage >= 6) {                                                     // 2.10 (Jarvis 26-11 08:38): DONE.json and TAG.json "stays": the done-check and the tag check are cleared, the tag (a fact) and the stage stay
    if (s.tag && s.tag.verified !== null) { const { again, ...tag } = s.tag; s.tag = { ...tag, verified: null }; }
    const was = s.flags.done_void, onlyTag = !hadDone && (was ? Number.isInteger(was.at) : hadTagCheck);      // (a tag check alone, no done-check before: the stage it stood at is kept, `at`)
    if (hadDone || hadTagCheck || was) s.flags.done_void = { event: stays.event, ts, text: fmt(stays.blocked_by, { time: dubai(ts) }), ...(onlyTag ? { at: was ? was.at : stage } : {}) };
  }
  if (changes.some((c) => POINTS_CHANGED.has(c)) && !(s.merged && s.pr && s.pr.state === "merged")) clear("READ");      // READ.json: "a scope change or a new points_version"
  // a void line says WHERE the ticket lands (to_stage): clear what the gate guarding the step out of that stage had recorded, so it lands there
  for (const [, , v] of hits) if (Number.isInteger(v.to_stage) && v.to_stage < stage) for (const g of GATE_ORDER) if (rs.gates[g] && rs.gates[g].reached === v.to_stage + 1) clear(g);      // the gate file's stage_to (X.2 A2, Wanda 26-11 07:37)
  if (hits.length) {
    const nums = hits.map((h) => h[2].to_stage).filter((x) => x !== "stays");
    if (nums.some((x) => x < 3) && s.new_head_at_3) s.new_head_at_3 = null;
    if (nums.some((x) => x < 4)) s.new_head_at_5 = null;                                  // a line that says 4 or later does not end the wait at 4 (INV case B: "on void: the row stays at stage 4")
    const low = hits.reduce((a, b) => ((a[2].to_stage === "stays" ? 99 : a[2].to_stage) <= (b[2].to_stage === "stays" ? 99 : b[2].to_stage) ? a : b));
    s.last_void = { gate: low[0], event: low[1], to_stage: nums.length ? Math.min(...nums) : stage, blocked_by: fmt(low[2].blocked_by, ctx),
      notify: [...new Set(hits.flatMap((h) => h[2].notify))].sort(), ts };
    s.flags.voids = (s.flags.voids || 0) + hits.length;
  }
  return hits;
}

// who may send each event: a role, never a name (the ruleset gates' signed_by_roles are checked against these in the tests)
export const EVENT_SIGNERS = {
  CREATED: ["Head", "Product Manager", "Human", "FDE"], BODY_EDITED: ["FDE", "Product Manager", "Head", "Human", "CI"], HEADER_EDITED: ["FDE", "Product Manager", "Head", "Human", "CI"],
  SCOPE_CHANGE: ["Human", "Product Manager", "Head"], POINT_MARKED_PROPOSAL: ["FDE", "Product Manager"], REVIEW_APPROVE: ["FDE"], READY_SIGNED: ["Product Manager"],
  AMENDMENT_APPROVED: ["FDE"], BUILDER_ASSIGNED: ["Head"], BUILDER_RELEASED: ["Head"], BUILD_LOG: ["CI"], BUILD_NOT_CHECKED: ["Scheduler"], BUILD_KEPT: ["Scheduler"], BUILD_STAYS: ["Scheduler"], EVIDENCE_READ: ["Scheduler"], STAGE_RETURN: ["Scheduler"], MAP_DRAFTED: ["FDE"], CI_SCAN_GREEN: ["CI"], PR_OPENED: ["CI", "FDE"],
  SIZE_REASON: ["FDE", "Head"], NEW_COMMIT: ["CI"], PR_CLOSED_UNMERGED: ["CI", "Head"], PR_REVERTED: ["CI", "Head", "Product Manager"], NAMED_TEST_FLAKY: ["CI"], NAMED_TEST_STABLE: ["CI"], TEST_RENAMED_OR_REMOVED: ["CI"], CHECK_GREEN: ["CI"], CHECK_RED: ["CI"],
  CHECK_SKIPPED: ["CI"], MERGE_STATE: ["CI"], ARGOS_RESULT: ["CI"], READ_APPROVE: ["FDE", "Product Manager"], READ_CHANGES: ["FDE", "Product Manager"], PARTS_SET: ["Head", "FDE"],
  MERGED: ["Head"], PART_FOLLOWUP_MISSING: ["CI", "FDE", "Head", "Human", "Product Manager"], PART_COUNT_CHANGED: ["CI", "FDE", "Head", "Human", "Product Manager"], DONE_CHECK: ["Product Manager"], DRIFT_DETECTED: ["CI", "Product Manager"], TAG_OBSERVED: ["CI", "Head"], TAG_CHECK: ["Head", "Product Manager"], WRONG_TAG: ["Head", "CI"],
  BY_EYE_NOTE: ["Head", "Product Manager"], CLOSE: ["Head"], REOPEN: ["Head", "Human"], HOLD: ["Head", "Human"], RESUME: ["Head", "Human"], ISSUE_OBSERVED: ["CI"], PIN: ["Head", "Human"], UNPIN: ["Head", "Human"], OWNER_SET: ["Head", "Human"], RELEASE_SET: ["Head", "Human"], DISPOSED: ["Head", "Human"], VERDICT: ["Head", "Human", "Product Manager"], PR_SET: ["Head", "Human"],
  SET_HOLD: ["Head", "Human"], CLEAR_HOLD: ["Head", "Human"], SET_WAITING_ON: ["Head", "Human", "FDE", "Product Manager"], CLEAR_WAITING_ON: ["Head", "Human", "FDE", "Product Manager"], ACTIVITY: ["FDE", "CI", "Head"], STALLED: ["Scheduler"],
  CHASE: ["Scheduler"], MERGE_REFUSED: ["Head"], SHARD_FAILED: ["CI"], REVIEW_CHANGES: ["FDE", "Product Manager"], LOOP_RESOLVED: ["FDE", "Product Manager", "Head", "Human", "wanda"],
  STUCK_ALERT: ["Scheduler"], STUCK_CHECK: ["Scheduler"], UNASSIGNED_ALERT: ["Scheduler"], READY_ESCALATED: ["Scheduler"], BALANCE_COUNT: ["Scheduler"], DEEP_DIVE: ["Scheduler"], CUT_STARTED: ["Head", "Scheduler"], CUT_DONE: ["Head"], CUT_ALERT: ["Scheduler"], PIN_EXPIRED: ["Scheduler"], HOLD_OLD: ["Scheduler"], SWEEP_PAUSED: ["Scheduler"], SWEEP_RESUMED: ["Head", "Human"], MIGRATED: ["Head", "Human"], MERGE_FACT_IMPORTED: ["Head", "Human"], RELEASE_FACT_IMPORTED: ["Head", "Human"],
};
// a red or skipped check voids the gates that REQUIRE it: PT_MAP_CI its own list, MERGE_ARGOS the merge-time list (Scan) and the earlier ones too
const checkGate = (rs, name) => (g) => g === "PT_MAP_CI" ? rs.cfg.required_checks.includes(name) : g === "MERGE_ARGOS" ? (rs.cfg.required_at_merge.includes(name) || rs.cfg.required_checks.includes(name)) : true;
export const EDITS = new Set(["BODY_EDITED", "SCOPE_CHANGE", "POINT_MARKED_PROPOSAL", "POINTS_EDITED", "POINTS_VERSION_CHANGED"]);
export const ABOUT_THE_SWEEP = new Set(["SWEEP_PAUSED", "SWEEP_RESUMED"]);                       // item 6: facts about the whole sweep, kept on the row that tripped it, closed or not: they say nothing of the row itself
export const LATE_ON_CLOSED = new Set(["PR_REVERTED", "WRONG_TAG"]);
// every late event of a closed row is kept; the text names each kind (a row stored before the list was kept has its one event in the text)
export function lateAlarm(s, kind, by, ts, e = {}) {
  const was = s.late_alarm, events = [...(was ? lateEvents(was) : []), { kind, by, ts, n: s.version_events, ...(kind === "PR_REVERTED" ? { ...(e.pr !== undefined ? { pr: e.pr } : {}), of: e.pr ?? (s.merged ? s.merged.pr : null) } : {}) }];      // n: the event's number in the row; of: the PR it was told about (with no pr: the last merged one of that moment)
  return alarmOf(events, was ? was.since : ts, s.closed.kind);
}
const lateEvents = (a) => a.events ?? [{ kind: a.text.split(" ")[0], by: null, ts: a.since }];
function alarmOf(events, since, closed) {
  const n = {};
  for (const e of events) n[e.kind] = (n[e.kind] || 0) + 1;
  return { text: `${Object.entries(n).map(([k, c]) => (c > 1 ? `${k} (${c} times)` : k)).join(", ")} on a closed row (${closed}): reopen it or not`, to: "Head", since, events, closed };
}
// the fact is told again on the open row, or what it was about is gone: its alarm is settled, another one (also of another PR) stays
function settleLate(s, kind, of) {
  if (!s.late_alarm || s.closed) return;
  const all = lateEvents(s.late_alarm), left = all.filter((e) => e.kind !== kind || (of !== undefined && String(e.of ?? e.pr ?? of) !== String(of)));
  if (left.length < all.length) s.late_alarm = left.length ? alarmOf(left, s.late_alarm.since, s.late_alarm.closed ?? "closed") : null;
}
// the row is open again: what was told while it was closed counts now, once. A revert (the Head 25-11 07:10; PROVISIONAL since 08:41, M20304) for a MERGED row; a wrong tag (07:17, PROVISIONAL): both touch ruling C. In the order they were told: 08:21, PROVISIONAL. `was`: the closed row      // [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R8: 'it lands at REOPEN'; Alan 14:31 item 1: 'C7: yes, widen ruling C as Lang's draft sheet says.' (lang-alan-questions-25-11-v2.md:12 (R8 = ruling C: a revert or wrong tag told on a closed row)); Lang stale-labels-6a3ee89 (row 420 on 6a3ee89)]
const ofPr = (s, e) => (e.pr !== undefined && e.pr !== null ? { pr: e.pr } : e.of !== undefined && e.of !== null && s.merged && String(s.merged.pr) !== String(e.of) ? { pr: e.of } : {});      // with no pr it is about the one that was the last merged when it was told
export function landLate(s, was, ts, rs, quiet = false) {      // quiet: an old log that does not fold with the revert landed (ruling b, M20417): it does not land, its alarm stays for the Head
  const told = was.late_alarm ? lateEvents(was.late_alarm) : [];
  for (const e of told) {
    if (e.kind === "PR_REVERTED" && !quiet && (s.merged || partNamed(s, e))) handlers.PR_REVERTED(s, e.by, ofPr(s, e), ts, rs);
    if (e.kind === "WRONG_TAG" && s.tag) handlers.WRONG_TAG(s, e.by, {}, ts, rs);
  }
  const left = quiet ? told.filter((e) => e.kind === "PR_REVERTED") : [];
  s.late_alarm = left.length ? { ...was.late_alarm, events: left, text: "PR_REVERTED told while the row was closed; older code opened it and the revert did not land: the Head decides" } : null;
}
export const HOLD_LINE_AFTER_H = 72;                                                                // A21: a hold older than this sends the Head one line a day (scheduler.py HOLD_LINE_AFTER_H)
// A21: the door of a daily line: about this pin / hold (`key`), at or after `from`, day = whole days since `from`, a day not told yet
function dailyLine(of, e, ts, key, is, other, from, early) {
  if (e[key] !== is) throw new Refused(`the line is about ${other}: ${key} ${cut(JSON.stringify(e[key] ?? null), 20)}, the row has ${JSON.stringify(is)}`);
  if (!Number.isInteger(from) || ts < from) throw new Refused(early);
  const day = Math.floor((ts - from) / 86400);
  if (e.day !== day) throw new Refused(`day must be ${day} (whole days since ${from}), not ${cut(JSON.stringify(e.day ?? null), 20)}`);
  if (Number.isInteger(of.told_day) && e.day <= of.told_day) throw new Refused(`the line of day ${e.day} was already sent`);
}
export const SCHEDULER_EVENTS = ["STUCK_ALERT", "STUCK_CHECK", "UNASSIGNED_ALERT", "READY_ESCALATED", "BALANCE_COUNT", "DEEP_DIVE", "CUT_ALERT", "CHASE", "STALLED", "BUILD_NOT_CHECKED", "BUILD_KEPT", "BUILD_STAYS", "EVIDENCE_READ", "STAGE_RETURN", "SWEEP_PAUSED", "PIN_EXPIRED", "HOLD_OLD"];

function pinWho(p) {                                                                                // 4.4 (Wanda 26-11 07:37): a pinned refusal names the owner (the role that signed the PIN), plus "by" if given; an imported pin has no owner
  const by = p.by === null || p.by === undefined || !String(p.by).trim() ? null : p.by;
  return `owner ${p.owner || "not recorded"}${by === null ? "" : `, by ${by}`}`;
}
// a hold pauses each clock only for the part of it that the clock was running: this stage, since the last evidence, since the last chase, since the last 4-hourly check
function endHold(s, ts) {
  const since = s.held.since, add = (k, from) => { s.flags[k] = (s.flags[k] || 0) + Math.max(0, ts - Math.max(since, from)); };
  add("paused_total", 0); add("paused_in_stage", s.stage_since); add("paused_since_evidence", Math.max(s.stage_since, s.evidence_ts || 0));
  if (s.flags.last_chase_ts) add("paused_since_chase", s.flags.last_chase_ts);
  add("paused_since_check", Math.max(s.stage_since, s.flags.last_check_ts || 0));
  add("paused_since_balance", Math.max(s.stage_since, s.flags.last_balance_ts || 0));
  const c = s.flags.cut, held = c && !c.done ? Math.max(0, ts - Math.max(since, c.started)) : 0;      // N4(b) (Wanda 26-11 06:22, PROVISIONAL): the held part of an open cut comes off its 6 h; kept on the cut, so a stage step does not clear it
  if (held) s.flags.cut = { ...c, paused: (c.paused || 0) + held };
  (s.flags.holds ||= []).push([since, ts]);
  s.held = null;
}
// evidence (LED:102, the time of the LAST push, PR or build line): a late event never moves it back, and one dated before the stall ends no stall; the hours on hold after it stay off the quiet clock
// the times of evidence of this visit, [[ts, hours of building then, hold time of the visit then], ...] in order; (a row stored before 25-11 06:1x has the one time)
export const evidenceTimes = (s) => (s.evidence_times && s.evidence_times.length ? s.evidence_times : s.evidence_ts === null || s.evidence_ts === undefined ? [] : [[s.evidence_ts, s.evidence_at ?? 0]]);
// the last evidence a sweep at `now` counts: none that is dated after it (the Head 25-11 05:59)
export const lastEvidence = (s, now) => evidenceTimes(s).filter(([t]) => t <= now).pop() || null;
// the last evidence of the 3.12 rule, [ts, hours of building then]. R9c (ALAN 25-11 12:47, FINAL): what is dated past the sweep that kept the build is counted at that sweep: build_evidence, the list from there on; until then the evidence as it is
const lastBuildEvidence = (s) => (s.build_evidence ? s.build_evidence.at(-1) : s.evidence_ts === null || s.evidence_ts === undefined ? null : [s.evidence_ts, s.evidence_at ?? 0]);
// the whole list of the 3.12 rule, [[ts, building then], ...] (scheduler.py build_evidence): until a sweep or a stay counted something at its time, the evidence of the visit up to the last
const buildList = (s) => (s.build_evidence ? s.build_evidence : s.evidence_ts === null || s.evidence_ts === undefined ? [] : [...evidenceTimes(s).filter(([t]) => t < s.evidence_ts), [s.evidence_ts, s.evidence_at ?? 0]]);
export function noteEvidence(s, ts) {
  if (s.build_evidence) s.build_evidence = [...s.build_evidence.filter(([t]) => t !== ts), [ts, buildAt(s, ts)]].sort((a, b) => a[0] - b[0]).slice(-200);
  if (!(s.evidence_times || []).some(([t]) => t === ts)) s.evidence_times = [...evidenceTimes(s).filter(([t]) => t !== ts), [ts, buildAt(s, ts)]].sort((a, b) => a[0] - b[0]).slice(-200);
  if (ts >= (s.stalled_ts ?? 0)) s.stalled = false;
  if (s.evidence_ts !== null && s.evidence_ts !== undefined && ts < s.evidence_ts) return;
  s.evidence_ts = ts; s.evidence_at = buildAt(s, ts);
  s.flags.paused_since_evidence = (s.flags.holds || []).reduce((n, [a, b]) => n + Math.max(0, b - Math.max(a, ts, s.stage_since)), 0);
  if (!s.flags.paused_since_evidence) delete s.flags.paused_since_evidence;
}
// RR:133, RR:131 (10.4, 10.5): the hours of the stage (BUILDER.json stall_after_h) with no evidence, less the time on hold since. The same rule as scheduler.py stalled_and_chase, asked again at the write.
export function quietFor(s, ts) {
  const last = lastEvidence(s, ts), from = last ? last[0] : 0;
  const paused = from === (s.evidence_ts || 0) ? s.flags.paused_since_evidence || 0 : (s.flags.holds || []).reduce((n, [a, b]) => n + Math.max(0, b - Math.max(a, from, s.stage_since)), 0);
  return ts - Math.max(s.stage_since, from) - paused;
}
const readyQuiet = (s, ts) => Math.min(quietFor(s, ts), Number.isInteger(s.reopened) ? ts - s.reopened : Infinity);      // R4, READING: the time a row was shut is no quiet time: its reopening is activity
function needQuiet(s, ts, cfg) {
  const h = cfg && cfg.stall_after_h && cfg.stall_after_h[String(s.stage)];
  if (!h) throw new Refused(`stage ${s.stage} has no quiet time in the gate file: a row there never stalls`);
  if (quietFor(s, ts) < h * 3600) throw new Refused(`less than ${h} h with no evidence (hours on hold taken off)`);
  return h;
}
// DR14, Q6: the setter or the Head. The setter is the role that signed the wait; `name` is the set_by of a replacement (a clear carries none: only the Head or the Human clears, ruling A17 with Jarvis 26-11 08:11)
function needSetter(w, by, name) {
  if (by === "Head") return;
  if (by !== w.signed_by || (name !== undefined && (isMissingName(name) || isMissingName(w.set_by) || who(name) !== who(w.set_by)))) throw new Refused(`only ${w.signed_by} (${w.set_by}), who set the wait, or the Head replaces or clears it`);
}
// ---- 3.12, the two-log stop of a build (rulings 25-11: 11, the twelve of 01:30, S2 S3 S4 S7 R-A R-B R-C; provisional until the Human). Times in seconds of BUILDING: a hold pauses them all.
export const buildAt = (s, ts) => ts - s.stage_since - (s.flags.paused_in_stage || 0) - (s.held ? Math.max(0, ts - Math.max(s.held.since, s.stage_since)) : 0);
const visitLogs = (s) => (Array.isArray(s.build_logs) ? s.build_logs : Object.values(s.build_logs || {}));
// a log with nothing in it: no commit, no line, no PR, no test, and no branch that moved since the log before (E13)
export const zeroLog = (l) => !!l && l.taken === true && !l.unknown && !(l.commits_since_last || l.tests_run || l.lines_added || l.lines_removed || l.pr_number) && !(l.branch_exists && l.moved);
// the logs that count: read, the branch's push time known, not taken during a hold or a wait (G14), after the clear of a wait (G13) and after the last time the row stayed (F14)
const BUILD_FIELDS = ["branch_exists", "commits_since_last", "lines_added", "lines_removed", "pr_number", "tests_run"];
const told = (s, line) => { if (!(s.build_told || []).includes(line)) s.build_told = [...(s.build_told || []), line]; };
export function countedLogs(s) {
  const base = s.wait_cleared ? s.wait_cleared.ts : s.stage_since;
  return visitLogs(s).filter((l) => l.taken && !l.unknown && !l.held && !l.waiting && l.ts >= base && (s.build_stayed === null || s.build_stayed === undefined || l.ts > s.build_stayed));
}
// -> [verdict, why]: "stop", "stays" (movement: the pair is spent), "not checked" (no pair), "kept" (why is a list of lines), "early", "exempt"
export function stopVerdict(s, ts, cfg) {
  const h = cfg && cfg.stage_hours && cfg.stage_hours["2"];
  if (s.stage !== 2) return ["early", "only a build in Building is stopped"];
  if (!h) return ["early", "no ruled hours for a build: nothing is stopped"];
  if (s.held || s.waiting_on) return ["exempt", "a held or waiting row is never stopped"];
  const now = buildAt(s, ts), base = s.wait_cleared ? s.wait_cleared.at : 0;
  if (now - base < h[2] * 3600) return ["early", `the decision is at ${h[2]} h of building`];
  const c = countedLogs(s);
  if (c.length < 2) return ["not checked", c.length ? "log 2 is missing" : "log 1 is missing"];
  if (c[c.length - 1].at - c[0].at < (h[1] - h[0]) * 3600) return ["not checked", `the logs are less than ${h[1] - h[0]} h apart`];
  const [ev, evAt] = lastBuildEvidence(s) ?? [null, 0];                                 // whatever its date (the Human 25-11 08:50, line 32: the verdict as 2cd7a68 had it), once (R9c)
  if (!c.every(zeroLog)) return ["stays", "a log shows movement"];
  if (ev !== null && ev >= c[0].ts) return ["stays", "evidence since the first log"];
  if (Number.isInteger(s.evidence_n) && Number.isInteger(c[1].n) && s.evidence_n > c[1].n) return ["stays", "evidence recorded after the second log"];      // also dated before the first one (E2, PROVISIONAL)
  if (s.build_stayed && ev !== null && now - evAt < h[2] * 3600) return ["early", `less than ${h[2]} h since the last evidence`];
  const lines = [];
  if (s.legacy && !s.builder) lines.push("imported, no builder");
  if (s.pinned) lines.push("pinned and stuck");
  if (lines.length || (s.pr && s.pr.state === "open")) return ["kept", lines];
  if (!s.builder) return ["kept", []];
  if (s.stage_return && ts - s.stage_return.ts < (cfg.return_again_after_h ?? 24) * 3600) return ["kept", [`sent back once in ${cfg.return_again_after_h ?? 24} h already: for the Head`]];
  return ["stop", c];
}
const ownTag = (s) => !!s.tag && (!s.tag.imported || s.tag.verified !== null || !!s.tag.wrong || s.tag.again === true);      // a tag that a signed event of our own observed, checked or called wrong
// a revert or a drift names the merged part by its PR; with no pr it is about the last merged one
const partNamed = (s, e) => (s.parts && e.pr !== undefined && e.pr !== null ? s.parts.merged.find((p) => String(p.pr) === String(e.pr)) : undefined);
// INV case A: exactly that part is not merged any more. -> true when it is the PR the row holds; another part's PR and evidence stay as they were (DR3)
function unmerge(s, e) {
  const gone = (partNamed(s, e) || s.merged).pr;
  s.taken_back = [...new Set([...(s.taken_back || []), String(gone)])];
  delete s.flags.dropped;
  if (s.named) s.named = null;
  if (s.parts) s.parts.merged = s.parts.merged.filter((p) => p.pr !== gone);
  if (s.merged && s.merged.pr === gone) s.merged = null;
  Object.assign(s, { done: null, tag: null });
  return (s.pr && s.pr.number) === gone;
}
const evidenceOf = ({ ci_scan, checks, pt_ok, read, merge_state }) => ({ ci_scan, checks, pt_ok, read, merge_state });
// an imported row has the old ledger's stage and no stamp of ours (the Head 25-11 05:59, provisional: IMP is the Human's)
function ownStamp(s, what) { if (s.imported && !(s.lint && s.lint.hash === s.body_hash && s.lint.ready_hash === s.body_hash)) throw new Refused(`${what} on an imported row needs its own REVIEW APPROVE and Ready check first`); }
// a PARTIAL or merged row stands at 5 or above whatever its stamp: an amendment is no stamp, and a builder is assigned to a stamped text (INV stages 1 and 2; BUILDER.json STAMP_NOT_CURRENT). Imported rows: ownStamp
function standingStamp(s, what) { if (!s.imported && !s.legacy && !(s.lint && s.lint.hash === s.body_hash && s.lint.ready_hash === s.body_hash)) throw new Refused(`${what} needs the current REVIEW APPROVE and Ready check first`); }
// every PR the row has had, the one it holds included: its heads, who built or fixed it, who pushed to it, merged or not
function pastOf(s) {
  const was = s.pr, past = was ? [...(was.past || [])] : [];
  if (was) {
    const i = past.findIndex((x) => x.number === was.number), x = i >= 0 ? past[i] : { number: was.number, heads: [], who: [] };
    past.splice(i >= 0 ? i : past.length, 1, { number: was.number, heads: [...new Set([...x.heads, ...(was.heads || []), was.head])], who: [...new Set([...x.who, ...(was.builders || []), ...s.fixers])],
      pushed: [...new Set([...(x.pushed || []), ...(was.pushed || []), ...s.fixers])], ...(was.state === "merged" ? { merged: true } : {}), ...(was.old_scope ? { old_scope: true } : {}) });
  }
  return past;
}
// a dropped part (the Head 25-11 07:37, PROVISIONAL): the parts are named again and are the merged ones, no PR is open: the row holds the last one merged
// N8 (the Head 25-11 13:48, M21119, PROVISIONAL [corrected 26-11: N8 is ALAN's 25-11 14:31 item 5 (relayed Jarvis WO-M21175, cap-bifrost2-read-1692807-findings-25-11.md:181), not provisional; Lang 09:30]; 07:24's letter): was a PR open, or did a part merge (or a merge go back), since the parts were last named? `named.quiet`: no PR was open at that naming; PR_OPENED (so a merge too), a revert and a drift end it. A row stored before this was kept: whenever it has or had a PR
const sinceNamed = (s) => !!s.pr && !(s.named && s.named.quiet === true);
function settleParts(s) {
  const last = s.parts.merged[s.parts.merged.length - 1];
  if (s.parts.merged.length !== s.parts.y || s.flags.disagree || !s.pr || s.pr.state !== "closed") return;
  const past = pastOf(s), old = past.some((x) => x.number === last.pr && x.old_scope);      // (i: what the row knew of the old scope stays)
  s.pr = { number: last.pr, head: last.head, size: null, state: "merged", builders: [], pushed: [], past, ...(old ? { old_scope: true } : {}) };
  Object.assign(s, { merged: { head: last.head, merge_sha: last.merge_sha, pr: last.pr }, done: null, tag: null, fixers: [] });
}
// everybody who builds the change of this PR, as long as the row holds the PR (open, merged, or closed and perhaps opened again): they never read it (READ.json:132). Called before a builder goes (BUILDER_ASSIGNED, every void): a row stored by older code has no list
function builtBy(s, actor) { if (actor && s.pr) s.pr = { ...s.pr, builders: [...new Set([...(s.pr.builders || []), actor])] }; }
// every tag the row ever held (ruling a, M20417): one that the event replaced or took away is kept (`was`: the row's tag before it)
export function noteTag(s, was) { if (was && !(s.tag && s.tag.name === was.name) && !(s.tags_seen || []).includes(was.name)) s.tags_seen = [...(s.tags_seen || []), was.name].sort(); }
const tagsSeen = (s) => [...new Set([...(s.tags_seen || []), ...(s.tag ? [s.tag.name] : [])])].sort();
// DR9 (firm), item 1: the builder of the old scope builds no PR of the new one
// ruling d (M20417, PROVISIONAL): a push told on the row is of the one who pushed: `actor`, or the builder in place at that time. They read neither the change it went to nor, as it did not merge, a later PR
function pushTold(s, actor, at) {
  const placed = (s.placed || []).filter((b) => at === null || b.ts <= at).pop(), by = actor || (at !== null && placed ? placed.actor : s.builder ? s.builder.actor : placed && placed.actor);
  if (!by) return;
  const add = (l) => [...new Set([...(l || []), by])];
  if (s.pr && s.pr.state !== "closed") s.pr = { ...s.pr, builders: add(s.pr.builders), pushed: add(s.pr.pushed) };            // (a closed one: PR_OPENED takes them) also told after its merge: when that is taken back they read neither it nor its re-land (who pushed to a part that stays merged reads the next one, unless PR_OPENED takes them)
  if (!s.pr || s.pr.state !== "open") s.pushers = add(s.pushers);                                                               // before the next PR: taken by PR_OPENED
}
const PUSH = /(^|[^\p{L}\p{N}_])push(es|ed|ing)?($|[^\p{L}\p{N}_])/iu;
function oldScope(s) { if (s.pr && s.pr.old_scope && s.builder && !s.builder.new_scope) s.builder = null; }
const prOf = (x) => (Number.isSafeInteger(x) && x > 0 ? x : typeof x === "string" && /^[0-9]+$/.test(x) && Number.isSafeInteger(Number(x)) && Number(x) > 0 ? Number(x) : null);      // the number of a PR, or null when it cannot be read as one
const openPr = (s) => { if (!s.pr || s.pr.state !== "open") throw new Refused("there is no open PR"); return s.pr; };

// ---- handlers: one per event; `rs` is the ruleset config (voids, refusals); each states its own guards --------------------------------------
export const handlers = {
  CREATED(s, by, e) { need(e, "hash", "points"); Object.assign(s, { exists: true, body_hash: e.hash, points: [...e.points], author_actor: e.author_actor ?? null }); },
  BODY_EDITED(s, by, e, ts, rs) {
    need(e, "hash");
    if (e.hash === s.body_hash) throw new Refused("the body hash did not change");
    const old = (s.lint ? s.lint.hash : s.body_hash).replace(/^v/, "");
    s.body_hash = e.hash; if (e.points) s.points = [...e.points];
    applyVoid(s, rs, ["BODY_EDITED", "POINTS_EDITED", "POINTS_VERSION_CHANGED"], ts, { old, new: e.hash.replace(/^v/, "") });
    if (!(s.merged && s.pr && s.pr.state === "merged")) Object.assign(s, { checks: {}, ci_scan: null, read: null, pt_ok: null, merge_state: null });      // evidence of an old text is never evidence of the new one, at whatever stage it was given (Lang A1)
  },
  HEADER_EDITED() {},
  SCOPE_CHANGE(s, by, e, ts, rs) {                                                              // DR9 (firm): a scope change voids everything; the PR is a fact, and what is merged stays merged
    applyVoid(s, rs, ["SCOPE_CHANGE"], ts); s.lint = null;
    if (s.pr && s.pr.state === "merged" && s.builder) { const { new_scope, ...b } = s.builder; s.builder = b; }      // the builder of that moment is the old scope's, also at a second change
    if (s.pr && s.pr.state === "merged") s.pr = { ...s.pr, old_scope: true };                       // what it was merged on is of the old scope: if the merge is reverted, it does not come back (the Head 25-11 05:59)
    if (s.merged && s.pr && s.pr.state === "merged" && !isPartial(s)) return;
    s.builder = null;
    if (!(s.pr && s.pr.state === "merged")) Object.assign(s, { map: null, ci_scan: null, checks: {}, pt_ok: null, read: null, merge_state: null });
  },
  POINT_MARKED_PROPOSAL(s, by, e, ts, rs) { applyVoid(s, rs, ["POINT_MARKED_PROPOSAL"], ts); },
  REVIEW_APPROVE(s, by, e, ts, rs) {
    need(e, "hash", "actor");
    if (!rs.fold) named(e);
    if (e.hash !== s.body_hash) throw new Refused(`stamp ${e.hash} is for another body (now ${s.body_hash})`);
    if (e.lint_ok !== true) throw new Refused("the lint is not READY-FOR-REVIEW");
    if ((!isMissingName(e.actor) && !isMissingName(s.author_actor) && e.actor === s.author_actor) || (!rs.fold && s.author_actor && samePerson(s.author_actor, e.actor))) throw new Refused("the author cannot approve their own ticket");
    s.lint = { hash: e.hash, review_actor: e.actor, ready_hash: null };
    delete s.flags.amendment_refused;
  },
  READY_SIGNED(s, by, e) {
    need(e, "hash");
    if (!s.lint || s.lint.hash !== s.body_hash) throw new Refused("no current REVIEW APPROVE to sign the Ready check on");
    if (e.hash !== s.body_hash) throw new Refused(`Ready check ${e.hash} is for another body (now ${s.body_hash})`);
    s.lint.ready_hash = e.hash;
  },
  AMENDMENT_APPROVED(s, by, e, ts, rs) {
    need(e, "hash", "actor");
    if (!rs.fold) { named(e); ownStamp(s, "an amendment"); standingStamp(s, "an amendment"); }
    if (s.stage < 1) throw new Refused("an amendment needs a ticket past the lint");
    s.body_hash = e.hash; s.lint = { hash: e.hash, review_actor: e.actor, ready_hash: e.hash };
    amendmentAsked(s, e.hash);
    if (s.builder) s.builder.points_hash = e.hash;
    if (e.points) s.points = [...e.points];
    if (!(s.merged && s.pr && s.pr.state === "merged")) s.read = null;                             // Q19 and DR9 (firm): an amendment voids the read, and only the read
  },
  BUILDER_ASSIGNED(s, by, e, ts, rs) {
    need(e, "builder", "points_hash");
    if (!rs.fold) ownStamp(s, "a builder");
    if (s.stage < 1) throw new Refused(`stage 0 evidence is not current (${s.blocked_by})`);
    if (!rs.fold) standingStamp(s, "a builder");
    if (e.points_hash !== s.body_hash) throw new Refused(`points hash ${e.points_hash} is not the current ${s.body_hash}`);
    const back = s.loops && s.loops["2"];                                                          // S4 (25-11, provisional): a new builder starts the chase count again; an escalation stays until the Head resolves it (C)
    if (back && back.kept_for_return && !back.escalated && s.stage_return && s.stage_return.builder && (isMissingName(s.stage_return.builder.actor) || isMissingName(e.builder) || who(s.stage_return.builder.actor) !== who(e.builder))) delete s.loops["2"];
    builtBy(s, s.builder && s.builder.actor);
    s.placed = [...(s.placed || (s.builder ? [{ actor: s.builder.actor, ts: 0 }] : [])), { actor: e.builder, ts }];
    s.builder = { actor: e.builder, points_hash: e.points_hash, ...(s.pr && (s.pr.old_scope || (s.pr.past || []).some((x) => x.old_scope)) ? { new_scope: true } : {}) };      // (also while another PR is open: the row may go back to the part of the old scope)
    builtBy(s, e.builder);
    if (s.read && s.read.verdict === "APPROVE" && !isMissingName(s.read.actor) && !isMissingName(e.builder) && who(s.read.actor) === who(e.builder) && !(s.merged && s.pr && s.pr.state === "merged")) s.read = null;      // INV:61: by a reader who is not the builder; what was merged was read before
  },
  BUILD_LOG(s, by, e, ts) {                                                                     // CI's log of one check of a build: six fields and the branch's last push; a check that could not be read says so
    if (s.stage !== 2) throw new Refused(`a build log is for a ticket in Building; the ticket is at ${s.stage}`);
    const logs = visitLogs(s), read = logs.filter((l) => l.taken);
    if (logs.length && logs[logs.length - 1].ts >= ts) throw new Refused("there is already a log of that second or later");
    const log = { ts, n: s.version_events, at: buildAt(s, ts), held: !!s.held, waiting: !!s.waiting_on, taken: e.taken !== false };
    if (e.taken === false) {
      if (!String(e.reason ?? "").trim()) throw new Refused("a log that was not taken needs a reason");
      Object.assign(log, { reason: cut(String(e.reason).trim(), 500), delta: null, text: "not checked" });
    } else {
      if (typeof e.branch_exists !== "boolean") throw new Refused("branch_exists must be true or false");
      for (const f of ["commits_since_last", "lines_added", "lines_removed", "tests_run"]) if (!Number.isInteger(e[f]) || e[f] < 0) throw new Refused(`${f} must be a whole number from 0`);
      if (e.pr_number === undefined || (e.pr_number !== null && (!Number.isInteger(e.pr_number) || e.pr_number < 1))) throw new Refused("pr_number must be a PR number, or null for none");
      const pushed = e.branch_ts ?? null;
      if (pushed !== null && !Number.isInteger(pushed)) throw new Refused("branch_ts must be whole seconds, or null when it is not known");
      for (const f of BUILD_FIELDS) log[f] = e[f];
      log.branch_ts = pushed;
      log.unknown = e.branch_exists && pushed === null;                                          // a branch whose last push is not known is not checked, never zero
      log.moved = pushed !== null && pushed >= (read.length ? read[read.length - 1].ts : s.stage_since);      // E13: a branch counts when it moved since the log before
      log.delta = read.length ? Object.fromEntries(BUILD_FIELDS.map((f) => [f, Number(e[f] ?? 0) - Number(read[0][f] ?? 0)])) : null;
      log.text = log.unknown ? "not checked: the branch, no push time" : zeroLog(log) ? "No activity" : "activity";
    }
    s.build_logs = [...logs, log];
    if (log.taken && e.commits_since_last > 0) pushTold(s, null, log.branch_ts);
  },
  BUILD_NOT_CHECKED(s, by, e, ts, rs) {
    if (s.stage !== 2) throw new Refused("not checked is said of a build only");
    need(e, "why");
    if (!rs.fold) { const [v] = stopVerdict(s, ts, rs.cfg); if (v !== "not checked") throw new Refused(`the check can be decided: ${v}`); }      // a log landed since the sweep looked (Lang, ffb45be no. 8)
    told(s, "not checked");
  },
  BUILD_KEPT(s, by, e) { if (s.stage !== 2) throw new Refused("kept is said of a build only"); need(e, "line"); told(s, String(e.line)); },
  BUILD_STAYS(s, by, e, ts, rs) {                                                               // the pair showed movement: the next decision needs two fresh logs (F14)
    if (!rs.fold) { const [v, why] = stopVerdict(s, ts, rs.cfg); if (v !== "stays") throw new Refused(`the build does not stay: ${v}${typeof why === "string" ? ": " + why : ""}`); }
    const last = lastBuildEvidence(s);
    if (last && last[0] > ts) s.build_evidence = [[ts, buildAt(s, ts)]];      // R9c: dated past this sweep, from now on counted at it
    s.build_stayed = ts;
  },
  // EVIDENCE_READ: PROVISIONAL (Wanda, design owner, 26-11 03:41: "a NEW Scheduler event, written once by the first sweep that reads evidence dated past it (names the row, the evidence ts and the sweep ts);
  // the machine counts from that event. No stored sweep state outside the log: a rebuild must give the same clocks"). R9c (ALAN 25-11 14:31, relayed): the clock starts at "the sweep that first reads the evidence".
  // The 3.12 clock counts all evidence dated past this sweep at the sweep's time; a second sweep has nothing dated past it to read (the evidence is counted), so it writes nothing. A log without it folds as before:
  // what is dated ahead is counted at the BUILD_STAYS that kept the build (below).
  EVIDENCE_READ(s, by, e, ts, rs) {
    const last = lastBuildEvidence(s);
    if (!rs.fold) {
      if (s.stage !== 2) throw new Refused(`evidence is read for the clock of a build in Building; the ticket is at ${s.stage}`);
      need(e, "row", "evidence_ts", "sweep_ts");
      needWords(e, rs, "row");
      if (e.sweep_ts !== ts) throw new Refused(`sweep_ts ${cut(JSON.stringify(e.sweep_ts), 30)} is not the time of this sweep (${ts})`);
      const h = rs.cfg && rs.cfg.stage_hours && rs.cfg.stage_hours["2"];
      if (s.held || s.waiting_on) throw new Refused("a held or waiting build is not decided: no sweep reads its evidence");
      if (!h || buildAt(s, ts) - (s.wait_cleared ? s.wait_cleared.at : 0) < h[2] * 3600) throw new Refused(`the 3.12 rule is asked from ${h ? h[2] : "?"} h of building: no sweep reads the evidence before`);
      if (!last || last[0] <= ts) throw new Refused("no evidence dated past this sweep is waiting to be read: it is counted already, or none was told");
      if (e.evidence_ts !== last[0]) throw new Refused(`the evidence dated past this sweep is of ${last[0]}, not ${cut(JSON.stringify(e.evidence_ts), 30)}`);
    }
    if (last && last[0] > ts) s.build_evidence = [...buildList(s).filter(([t]) => t <= ts), [ts, buildAt(s, ts)]];      // R9c: from this sweep on, counted at it
  },
  STAGE_RETURN(s, by, e, ts, rs) {                                                              // the stop. The machine asks the whole rule again at the write: a fact that came in between is not missed
    need(e, "reason");
    if (s.stage !== 2) throw new Refused("only a build in Building is stopped");
    if (!rs.fold) { const [v, why] = stopVerdict(s, ts, rs.cfg); if (v !== "stop") throw new Refused(`not stopped: ${v}: ${Array.isArray(why) ? why.join("; ") || "a live PR" : why}`); }
    s.stage_return = { reason: cut(String(e.reason).trim(), 500), logs: visitLogs(s), builder: s.builder, owner: s.owner ?? null, clean_up: "park the branch (keep it, delete nothing)", ts };
    if (s.loops && s.loops["2"]) s.loops["2"].kept_for_return = true;
    applyVoid(s, rs, ["BUILDER_RELEASED"], ts); s.builder = null; s.owner = null;
  },
  BUILDER_RELEASED(s, by, e, ts, rs) { if (!s.builder) throw new Refused("no builder to release"); applyVoid(s, rs, ["BUILDER_RELEASED"], ts); s.builder = null; },
  MAP_DRAFTED(s, by, e, ts, rs) {
    need(e, "points");
    if (s.stage < 2) throw new Refused("a point map needs a builder first");
    if (!sameSet(Object.keys(e.points), s.points)) throw new Refused(`the map lists ${JSON.stringify(Object.keys(e.points).sort())}, the ticket has ${JSON.stringify([...s.points].sort())}`);
    const flat = (m) => JSON.stringify(Object.entries(m).sort(([x], [y]) => (x < y ? -1 : x > y ? 1 : 0)));      // the order of the keys is not a change (a stored map comes back sorted: AP10 before AP2)
    const changed = s.map && flat(s.map.points) !== flat(e.points);
    if (!s.map) s.ci_scan = rs.fold && e.kept_scan === "ledger" && s.ci_scan ? { ...s.ci_scan, before_map: true } : null;      // a scan given while the row had no map is not of this map: a fresh one is owed (the Head 25-11 05:19, provisional); an old log that rests on it (R12, ledger._relax): kept with its mark
    s.map = { points: { ...e.points } };
    if (changed) { applyVoid(s, rs, ["POINT_MAP_CHANGED"], ts); s.read = null; s.merge_state = null; }      // the read was of the old map, also when the row is below In reads (Lang A2)
  },
  CI_SCAN_GREEN(s, by, e) { need(e, "head"); if (s.pr && s.ci_scan && s.ci_scan.head === s.pr.head && e.head !== s.pr.head) return; s.ci_scan = { head: e.head }; },
  NAMED_TEST_FLAKY(s, by, e, ts, rs) {
    if (!rs.fold && e.test !== undefined && e.test !== null && typeof e.test !== "string") throw new Refused(`test must be the name of a test, not ${cut(JSON.stringify(e.test), 40)}`);                                                              // ruling 12 (25-11): it blocks the point, the row does not move; how a blocked point shows at a gate is not ruled: recorded only
    s.blocked_points = [...(s.blocked_points || []).filter((b) => !sameTest(b.test, e.test)), { test: e.test ?? "?", point: e.point ?? null, ts }];
  },
  NAMED_TEST_STABLE(s, by, e) {                                                             // R6 (ALAN 25-11 12:47): the second way out, CI says that it is stable again (the name PROVISIONAL, M21001); the row does not move
    if (!(typeof e.test === "string" && e.test.trim())) throw new Refused("test must be the name of a test");
    const left = (s.blocked_points || []).filter((b) => !sameTest(b.test, e.test));
    if (left.length === (s.blocked_points || []).length) throw new Refused(`no flaky mark of ${cut(e.test, 60)} is on this row`);
    s.blocked_points = left;
  },
  TEST_RENAMED_OR_REMOVED(s, by, e, ts, rs) { if (s.blocked_points) s.blocked_points = s.blocked_points.filter((b) => !sameTest(b.test, e.test)); applyVoid(s, rs, ["TEST_RENAMED_OR_REMOVED"], ts, { test: e.test ?? "?" }); },
  PR_OPENED(s, by, e, ts, rs) {
    need(e, "pr", "head");
    if (!rs.fold && !(Number.isInteger(e.pr) && e.pr > 0)) throw new Refused(`pr must be a PR number, not ${JSON.stringify(e.pr)}`);      // "101" and 101 were two parts
    if (s.stage < 2 && !(s.pr && s.pr.state === "merged")) throw new Refused("a PR needs a builder first");
    if (!rs.fold && e.size !== undefined && e.size !== null && !(Number.isInteger(e.size) && e.size >= 0)) throw new Refused(`size must be a whole number of lines, not ${JSON.stringify(e.size)}`);
    if (s.pr && s.pr.state === "open" && (!s.pr.reverted || (!rs.fold && String(e.pr) === String(prOf(s.pr.number) ?? s.pr.number)))) throw new Refused(`PR ${s.pr.number} is still open`);      // (7: a revert frees the slot for a new number; the same 07:17)
    if (s.pr && s.pr.state === "merged" && !(s.parts && s.parts.merged.length < s.parts.y)) throw new Refused("the PR is merged and the ticket has no further parts");
    // every PR of the row: who built and who fixed it. The same number or a head it had is the same change (a head said by its first letters too): they never read it
    if (s.named) s.named = null;
    if (s.new_head_at_5) s.new_head_at_5 = null;                                            // a wait of the PR before it is none of this one, nor its line
    if (s.new_head_at_3) s.new_head_at_3 = null;
    if (s.last_void && [NEW_HEAD_AT_3, NEW_HEAD_AT_5].includes(s.last_void.blocked_by)) s.last_void = null;
    const past = pastOf(s), built = [...new Set([...(s.builder ? [s.builder.actor] : []), ...(s.pushers || [])])];
    if (s.pushers) s.pushers = null;
    s.pr = { number: e.pr, head: e.head, size: e.size ?? null, state: "open", builders: built, pushed: built, past };      // who builds this change: they never read it (READ.json:132)
    Object.assign(s, { map: null, ci_scan: null, checks: {}, pt_ok: null, read: null, size_reason: null, merge_state: null, fixers: [] });
    earlyFacts(s, rs, ts);
  },
  SIZE_REASON(s, by, e) {
    if (e.clear) { if (s.size_reason == null) throw new Refused("size_reason is already null"); s.size_reason = null; return; }
    need(e, "reason"); s.size_reason = cut(String(e.reason).trim(), 500);
  },
  NEW_COMMIT(s, by, e, ts, rs) {
    need(e, "head");
    for (const f of ["pure_merge_of_main", "identical_patch"]) if (!rs.fold && e[f] !== undefined && e[f] !== null && typeof e[f] !== "boolean") throw new Refused(`${f} must be true or false, not ${JSON.stringify(e[f])}`);
    if (!rs.fold && e.size !== undefined && e.size !== null && !(Number.isInteger(e.size) && e.size >= 0)) throw new Refused(`size must be a whole number of lines, not ${JSON.stringify(e.size)}`);
    const pr = openPr(s), pure = e.pure_merge_of_main === true || e.identical_patch === true;
    if (e.head === pr.head) { if (e.size !== undefined && e.size !== null) pr.size = e.size; if (e.fixed_by) { s.fixers = [...new Set([...s.fixers, e.fixed_by])].sort(); if (s.read && !isMissingName(s.read.actor) && !isMissingName(e.fixed_by) && who(s.read.actor) === who(e.fixed_by)) s.read = null; } return false; }                // the same head told twice changes nothing (F06)
    const old = pr.head, old8 = cut(old, 8);
    pr.heads = [...new Set([...(pr.heads || []), old])];
    if (!pure && s.builder) pr.pushed = [...new Set([...(pr.pushed || []), s.builder.actor])];
    pr.head = e.head; if (e.size !== undefined && e.size !== null) pr.size = e.size;
    if (e.fixed_by) s.fixers = [...new Set([...s.fixers, e.fixed_by])].sort();
    const changes = pure ? ["MERGE_OF_MAIN_PURE"] : ["NEW_COMMIT", "HEAD_MOVED", ...(e.fixed_by ? ["READER_FIX_PUSHED"] : [])];
    if (!pure) s.merge_state = null;                                                      // a pure merge of main keeps the merge state (MERGE_ARGOS: not voided by it)
    const before = { read: s.read, ci_scan: s.ci_scan, pt_ok: s.pt_ok };
    const from5 = !pure && s.stage === 5, from4 = !pure && (s.stage === 5 || s.stage === 4), from3 = !pure && s.stage === 3;      // R5a (ALAN 25-11 12:47): at 4 as at 5; 3 stays 3
    if (from5) s.flags.pushed_at_5 = ts;            // finish() reads it and takes it away
    applyVoid(s, rs, changes, ts);
    if (!pure) {                                                                          // below its gate too: what was given on a head that is pushed away does not come back with it (INV:13, :55)
      if (s.ci_scan && s.ci_scan.head === old) s.ci_scan = null;
      s.checks = Object.fromEntries(Object.entries(s.checks).filter(([, c]) => c.head !== old));
      s.pt_ok = null;
    }
    if (pure && s.new_head_at_3 && s.new_head_at_3 === old) s.new_head_at_3 = e.head;
    if (pure && s.new_head_at_5 === old) s.new_head_at_5 = e.head;                        // a pure merge or an identical patch during the hold: still the same wait
    if (from3) {
      s.new_head_at_3 = e.head;
      if (s.last_void) s.last_void = { ...s.last_void, gate: "PT_MAP_CI", event: "NEW_COMMIT", to_stage: 3, blocked_by: NEW_HEAD_AT_3 };
    }
    if (from4 && !(s.parts && s.parts.merged.length) && !sizeBlocks(s, rs.cfg)) {                 // the landing is ruled: 4, not the lowest line of the files
      s.new_head_at_5 = e.head;
      if (s.last_void) s.last_void = { ...s.last_void, gate: "MERGE_ARGOS", event: "NEW_COMMIT", to_stage: 4, blocked_by: NEW_HEAD_AT_5 };
    }
    // only a pure merge of main or an identical patch moves the evidence to the new head (Rule 20); the evidence of an old head is never evidence of a real new one, whatever stage it came from
    if (!pure) return earlyFacts(s, rs, ts);
    if (before.ci_scan && s.ci_scan && before.ci_scan.head === old) s.ci_scan = { ...before.ci_scan, head: e.head, carried_from: before.ci_scan.head };
    // A1 PROVISIONAL (6.8 Q1, Wanda 26-11 11:58: "keep as built, mark PROVISIONAL, open A1"): a pure merge of main (or an identical patch) carries the read to the new head, so the row
    // stays at 5 on a head nobody read; whether a carried read is a read "on the exact head" is open (A1)
    if (before.read && s.read && s.read.head8 === old8) s.read = { ...s.read, head8: cut(e.head, 8), carried_from: old8 };
    for (const [n, c] of Object.entries(s.checks)) if (c.head === old) s.checks[n] = { ...c, head: e.head, carried_from: old };
    if (before.pt_ok && s.pt_ok && before.pt_ok.head === old) s.pt_ok = { head: e.head, carried_from: old };
    if (s.read && !isMissingName(s.read.actor) && s.fixers.some((x) => !isMissingName(x) && who(x) === who(s.read.actor))) s.read = null;              // a carried read of the one who fixed this head (READ.json READER_FIX_PUSHED: a different reader)
    return earlyFacts(s, rs, ts);
  },
  PR_CLOSED_UNMERGED(s, by, e, ts, rs) {
    if (e.pr !== undefined && e.pr !== null && String(e.pr) !== String(openPr(s).number)) return;      // about another PR: a fact, it moves nothing
    openPr(s).state = "closed";
    applyVoid(s, rs, ["PR_CLOSED_UNMERGED", ...(s.parts ? ["PART_PR_CLOSED_UNMERGED"] : [])], ts);
    Object.assign(s, { map: null, ci_scan: null, checks: {}, pt_ok: null, read: null, merge_state: null });
  },
  CHECK_GREEN(s, by, e) { check(s, e, "green"); },
  CHECK_RED(s, by, e, ts, rs) { if (check(s, e, "red")) redCheck(s, rs, ts, e.name, "CHECK_RED"); },
  CHECK_SKIPPED(s, by, e, ts, rs) { if (check(s, e, "skipped")) redCheck(s, rs, ts, e.name, "CHECK_SKIPPED"); },
  MERGE_STATE(s, by, e, ts, rs) {
    need(e, "state");
    if (e.pr !== undefined && e.pr !== null && s.pr) {
      const told = prOf(e.pr), mine = prOf(s.pr.number);
      if (told !== null && told !== mine && (mine !== null || (e.state === "clean" && !rs.fold))) return;      // about another PR (the Head 25-11 07:24, FINAL): a fact, it moves nothing; a row whose own number cannot be read takes no clean one of a number, a not clean one is about it
      if (told === null && e.state === "clean" && !rs.fold) throw new Refused(`pr cannot be read: ${cut(JSON.stringify(e.pr), 40)}`);      // not clean and not readable: about this row, the safe side (Lang 08:48)
      if (rs.fold && s.pr.state !== "open" && String(e.pr) !== String(s.pr.number)) { s.flags.unread = (s.flags.unread || 0) + 1; return; }      // a log of 3cfc043 to d552101: it had no effect there; listed (finding 1, E3 PROVISIONAL)
    }
    const odd = e.state === "clean" && e.pr !== undefined && e.pr !== null && !!s.pr && (prOf(e.pr) === null || prOf(s.pr.number) === null);      // only in a replay: it counts so that the events after it fold, it is listed, and it is no proof for a merge of today (finding 2)
    if (typeof e.head === "string" && e.state !== "clean" && ofHead(e.head, openPr(s).head)) e = { ...e, head: s.pr.head };      // not clean, told of this head by capitals or its first letters: of this head (a clean one so told is no proof)
    if (e.head !== undefined && e.head !== null && !openPr(s).head.startsWith(String(e.head))) { s.early_merge = { ...mergeTold(s), [String(e.head)]: { state: e.state, n: s.version_events, ...sawOf(mergeTold(s)[String(e.head)], e.state, s.version_events) } }; return; }      // about another head: it moves nothing now; kept for that head
    openPr(s);
    if (odd) { s.flags.unread = (s.flags.unread || 0) + 1; s.merge_odd = s.merge_state !== "clean" || s.merge_odd === true; } else if (s.merge_odd) s.merge_odd = false;
    s.merge_state = e.state;
    notMergeable(s, rs, e.state, ts);
  },
  ARGOS_RESULT(s, by, e) { s.flags.argos = e.result ?? null; },
  READ_APPROVE(s, by, e, ts, rs) { read(s, e, "APPROVE", rs); },
  READ_CHANGES(s, by, e, ts, rs) {
    if (read(s, e, "CHANGES", rs)) return;                                                         // below In reads: the standing read is ended, the row does not move
    applyVoid(s, rs, ["READ_CHANGES"], ts);
    if (s.read === null) s.read = { head8: cut(s.pr.head, 8), points: [...(e.points || [])].sort(), actor: e.actor, verdict: "CHANGES" };      // the points that fail, named (gates-stages-0-4:180); no read: deriveChain asks for APPROVE
  },
  PARTS_SET(s, by, e, ts, rs) {
    need(e, "x", "y");
    if (!rs.fold && !(Number.isInteger(e.x) && Number.isInteger(e.y))) throw new Refused(`x and y must be whole numbers, not ${JSON.stringify([e.x, e.y])}`);
    if (!rs.fold && e.follow_up_id !== undefined && e.follow_up_id !== null && !(typeof e.follow_up_id === "string" || Number.isInteger(e.follow_up_id))) throw new Refused(`follow_up_id must be a ticket id, not ${JSON.stringify(e.follow_up_id)}`);
    if (!(e.x >= 1 && e.x <= e.y)) throw new Refused(`part ${e.x} of ${e.y} is not valid`);
    const whole = !!s.merged && !(s.parts && s.parts.merged.length < s.parts.y);               // the last part is merged: the count may only be RAISED (the Head 25-11 03:34, provisional)
    const again = whole && !!s.parts && s.parts.y === e.y && disagrees(s) && !!s.pr && (s.pr.state === "closed" || s.flags.dropped === true || rs.fold === true);      // a dropped part: they are named again (a log of 7ff1489 and after it has no mark on the first naming: the second one folds)
    if (whole && !again && (e.y <= (s.parts ? s.parts.y : 1) || s.merged.imported)) throw new Refused("the ticket is merged: its parts are settled");
    if (s.parts && e.y < s.parts.merged.length) throw new Refused(`${s.parts.merged.length} parts are merged already`);
    if (e.y > 1 && !e.follow_up_id) throw new Refused("a partial ticket needs a follow-up ticket id");
    if (!rs.fold && e.y > 1 && typeof e.follow_up_id === "string" && !SAYS.test(e.follow_up_id)) throw new Refused("a partial ticket needs a follow-up ticket id");      // PLAN 2.11: an id with no letter or digit in it (" ", "-", a zero-width mark) is no id either, the SAYS rule of needWords; an old log folds as it was accepted
    if (s.last_void && s.last_void.event === "PART_FOLLOWUP_MISSING") s.last_void = null;      // it is set again (a new part count below says its own line)
    const another = !!s.parts && s.parts.y !== e.y, told = (s.flags.disagree === "told" || (!!s.named && s.named.told === true)) && !(s.parts && e.y <= s.parts.merged.length && s.pr && s.pr.state === "open");      // INV:96, the Head 25-11 06:25: after the event the next PARTS_SET names the parts again; after a PARTS_SET with another y it is the next with the same y
    if (s.last_void && s.last_void.event === "PART_COUNT_CHANGED") s.last_void = null;
    const drop = !!s.parts && s.parts.merged.length > 0 && e.y === s.parts.merged.length;      // (N8 only where no part is dropped: ruling g, the Head 25-11 13:54, M21122)
    // Q1 = B, PROVISIONAL (Wanda 26-11 04:51, WO-M22271; ALAN): a drop to the merged count with a CLOSED PR and nothing since the naming holds the row live, and the ledger marks it (`drops`, as for a merged PR);
    // in a replay only a marked one holds: a log of d3b871e/70b1b0f has no mark and folds as it did there (voided, not held; the row may ship)
    const closedDrop = another && !told && drop && !sinceNamed(s) && !!s.pr && s.pr.state === "closed", unmarked = closedDrop && !!rs.fold && e.drops !== "ledger";
    const since = sinceNamed(s) || (drop && !unmarked);
    if (another && !told && (since || !s.pr || unmarked)) applyVoid(s, rs, ["PART_COUNT_CHANGED"], ts, { x: e.x, y: e.y });
    s.parts = { x: e.x, y: e.y, follow_up_id: e.follow_up_id ?? null, merged: s.parts ? s.parts.merged : whole ? [{ pr: s.merged.pr, head: s.merged.head, merge_sha: s.merged.merge_sha }] : [] };
    if (another && !told && since) s.flags.disagree = "set"; else { delete s.flags.disagree; s.named = { quiet: !(s.pr && s.pr.state === "open") }; }
    if (another && !told && s.pr && s.pr.state === "merged" && s.parts.merged.length === e.y && (!rs.fold || e.drops === "ledger")) s.flags.dropped = true; else delete s.flags.dropped;      // ruling g (M20417): between the parts as with a closed PR: it is named twice
    if (closedDrop && !unmarked) s.flags.dropped_closed = true; else delete s.flags.dropped_closed;      // Q1 = B, PROVISIONAL (Wanda 04:51, ALAN): only for the ledger's mark; it moves no stage
    settleParts(s);
    if (whole) { oldScope(s); Object.assign(s, { done: null, tag: null }); }                                    // back to 5 PARTIAL: the done-check and the tag check come after the last part
  },
  PART_COUNT_CHANGED(s, by, e, ts, rs) {
    applyVoid(s, rs, ["PART_COUNT_CHANGED"], ts);      // Q2 = B (Wanda 26-11 04:51, WO-M22271): INV:96 holds (the Head 25-11 06:25, M19899, FINAL): the merge is refused until PARTS_SET names the parts again, N8 too
    if (sinceNamed(s)) s.flags.disagree = "told";                                                           // (07:24, PROVISIONAL) no PR yet: no title says otherwise      // [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 5 (N8) = the 07:24 'parts named again' rule (alan-answers-14-31-25-11.md:6); Lang stale-labels-6a3ee89 (row 859 on 6a3ee89)]
    else if (s.pr && s.pr.state === "closed" && s.named) s.named = { ...s.named, told: true };      // a closed PR, nothing since the naming (N8): it holds nothing, but the next PARTS_SET names them, a drop too (06:25, 07:37; F1 of r4-rep: a log of base61/67). With a merged PR: F2, for the Head
  },
  PART_FOLLOWUP_MISSING(s, by, e, ts, rs) {                                                     // MERGE_ARGOS: the merge waits until PARTS_SET names a follow-up again; the words are the file's
    applyVoid(s, rs, ["PART_FOLLOWUP_MISSING"], ts);
    const line = rs.gates.MERGE_ARGOS && rs.gates.MERGE_ARGOS.voids.PART_FOLLOWUP_MISSING;
    if (line && s.parts && s.parts.y > 1) s.parts.follow_up_missing = line.blocked_by;
  },
  MERGED(s, by, e, ts, rs) {
    need(e, "head", "merge_sha");
    const pr = openPr(s);
    if (s.held && !rs.fold) throw new Refused(`a merge is an advance and the ticket is ${holdText(s)}`);
    if (!readyToMerge(s, rs.cfg, rs.fold)) throw new Refused(`merge needs stage 5 (Ready to merge) with nothing left to wait for; the ticket is at ${s.stage}: ${s.blocked_by}`);
    if (pr.size === null && !rs.fold) throw new Refused(`merge refused: ${NO_SIZE}`);
    if (!rs.fold && disagrees(s)) throw new Refused(`merge refused: ${DISAGREE}`);
    if (!rs.fold && s.parts && s.parts.merged.length >= s.parts.y) throw new Refused(`merge refused: ${s.parts.merged.length} of ${s.parts.y} parts are merged already`);
    if (!rs.fold && s.flags.amendment_refused) throw new Refused(`merge refused: ${AMENDMENT_REFUSED}`);
    if (!rs.fold && earlyScan(s)) throw new Refused(`merge refused: ${earlyScan(s)}`);
    if (!rs.fold && flaky(s)) throw new Refused(`merge refused: ${flaky(s)}`);
    if (!rs.fold && nobodyRead(s)) throw new Refused(`merge refused: ${NOBODY_READ}`);
    if (!rs.fold && ownRead(s)) throw new Refused(`merge refused: ${OWN_READ}`);
    if (!rs.fold && oddMerge(s)) throw new Refused(`merge refused: ${ODD_MERGE}`);
    if (s.parts && s.parts.follow_up_missing && !rs.fold) throw new Refused(`merge refused: ${s.parts.follow_up_missing}`);
    // box 2.12 rulings (Wanda 26-11 08:05): a live MERGED of a part that names a title has it checked whole (partTitleRuled); one with no title is not checked until Q1 (Wanda 26-11 08:48); an old log folds. Lang's line below stays as delivered: after this one it refuses nothing more
    if (!rs.fold && s.parts && s.parts.y > 1 && e.title !== undefined) { const why = partTitleRuled(e.title, s.parts.y); if (why) throw new Refused(`merge refused: ${why}`); }
    // box 2.12: a MERGED that names no title is not checked (QUESTION FOR THE HEAD: must every part's MERGED carry one?)
    if (!rs.fold && s.parts && s.parts.y > 1 && e.title !== undefined) { const why = partTitleWrong(e.title, s.parts.y); if (why) throw new Refused(`merge refused: ${why}`); }
    if (e.head !== pr.head) throw new Refused(`merge of ${cut(e.head, 8)} but the PR head is ${cut(pr.head, 8)} (merge with the exact head)`);
    if (s.held) s.hold_stage = 6;                                                                    // only in a replay: an old log's merge on a held row is a fact, the ceiling goes up with it
    if (s.done_withdrawn) s.done_withdrawn = null;                                                  // a merge of our own: its done-check and its tag come after it
    if (s.tag && s.tag.of !== undefined) s.tag = null;                                             // it was of an imported merge that is taken back
    pr.state = "merged"; s.merged = { head: e.head, merge_sha: e.merge_sha, pr: pr.number };
    if (s.taken_back) s.taken_back = s.taken_back.filter((n) => n !== String(pr.number));          // merged again: a merged part again
    if (s.parts && !s.parts.merged.some((p) => p.pr === pr.number)) s.parts.merged.push({ pr: pr.number, head: e.head, merge_sha: e.merge_sha });
  },
  DONE_CHECK(s, by, e, ts, rs) {
    need(e, "head8");
    if (!s.merged) throw new Refused("nothing is merged yet");
    if (e.head8 !== cut(s.merged.head, 8)) throw new Refused(`the done-check is for ${e.head8}, the merged head is ${cut(s.merged.head, 8)}`);
    if (!rs.fold) { need(e, "acceptance_verified_sha"); needWords(e, rs, "acceptance_verified_sha"); }      // 2.8 door rule (Wanda 26-11 07:37): at the door only; an old log's done-check without it folds
    s.done = { head8: e.head8, acceptance_verified_sha: e.acceptance_verified_sha ?? null };
    delete s.flags.done_void;                                                                       // 2.10: a new done-check (APPROVE-DONECHECK) lifts the void
  },
  PR_REVERTED(s, by, e, ts, rs) {
    if (!s.merged && !partNamed(s, e)) throw new Refused("nothing is merged, nothing to revert");
    if (e.pr !== undefined && e.pr !== null && !partNamed(s, e) && String(e.pr) !== String(s.merged.pr)) return;      // about a PR that is no part of this row: a fact, it moves nothing
    const kept = evidenceOf(s);
    settleLate(s, "PR_REVERTED", (partNamed(s, e) || s.merged).pr);
    applyVoid(s, rs, ["PR_REVERTED"], ts);                                                // DONE.json: to_stage 4 (a reverted merge needs the checks and a read again)
    if (!unmerge(s, e)) { Object.assign(s, kept); oldScope(s); return; }
    if (s.pr && s.pr.state === "merged") s.pr = { ...s.pr, state: "open", reverted: true };               // the PR is open again; reads and checks stay on its head
    if (s.pr && s.pr.old_scope) {                                                            // DR9: a scope change voids everything
      const { old_scope, ...pr } = s.pr;
      Object.assign(s, { pr, builder: null, map: null, ci_scan: null, checks: {}, pt_ok: null });
    }
    Object.assign(s, { merge_state: null, read: null });         // clear the merge evidence; a reverted merge is read again, a part of a PARTIAL row too (Lang B1)
  },
  DRIFT_DETECTED(s, by, e, ts, rs) {
    if (!s.merged && !partNamed(s, e)) {
      if (!s.pr || s.pr.state !== "open" || !s.pr.reverted || (e.pr !== undefined && e.pr !== null && String(e.pr) !== String(s.pr.number))) throw new Refused("nothing is merged, nothing to drift");
      applyVoid(s, rs, ["DRIFT_DETECTED"], ts);                                              // the merge was reverted, a drift told after it counts (ALAN 25-11 08:54, 35: B): it takes map, scan, checks and the read; the PR stays as it is
      const v = rs.gates.DONE && rs.gates.DONE.voids.DRIFT_DETECTED;                          // its own line, and the Head is told (E4, PROVISIONAL): DONE.json's, whose own stage the row has left with the revert
      Object.assign(s, { map: null, ci_scan: null, checks: {}, pt_ok: null, read: null, merge_state: null, new_head_at_5: null, ...(s.new_head_at_3 ? { new_head_at_3: null } : {}) }, v ? { last_void: { gate: "DONE", event: "DRIFT_DETECTED", to_stage: v.to_stage, blocked_by: fmt(v.blocked_by), notify: [...v.notify].sort(), ts } } : {});
      return;
    }
    if (e.pr !== undefined && e.pr !== null && !partNamed(s, e) && String(e.pr) !== String(s.merged.pr)) return;      // the open part, or a PR that is no part of this row: a fact, it moves nothing
    const kept = evidenceOf(s);
    applyVoid(s, rs, ["DRIFT_DETECTED"], ts);
    if (!unmerge(s, e)) { Object.assign(s, kept); oldScope(s); return; }      // a part reopened by drift is not merged (INV s8, case A; Lang n28)
    oldScope(s);
    if (s.pr) s.pr = { ...s.pr, state: "closed" };
    Object.assign(s, { map: null, ci_scan: null, checks: {}, pt_ok: null, read: null, merge_state: null });
  },
  TAG_OBSERVED(s, by, e, ts, rs) {
    need(e, "name");
    voidRefused(s, rs, "a tag");
    if (!s.merged) throw new Refused("a tag cannot carry a ticket that is not merged");
    if (!rs.fold && isPartial(s)) throw new Refused("a tag cannot carry a ticket whose parts are not all merged");
    const w = s.done_withdrawn, exact = EXACT_TAG.test(e.name);
    if (!rs.fold && !w && !s.imported && !s.merged.imported && typeof s.release === "string" && EXACT_TAG.test(`v${s.release}`) && e.name !== `v${s.release}`) throw new Refused(`the tag ${cut(e.name, 40)} is not of this row's release ${s.release}`);      // the Head 25-11 13:02, 13:12 (M21058, M21066)
    if (!s.tag || s.tag.name !== e.name) settleLate(s, "WRONG_TAG");                       // it was about the tag the row held
    // Q20 as the Head worded it 25-11 07:12 (PROVISIONAL): the NEW tag is an exact name that CI observed and that was not on the row before the latest withdrawal      // [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R7: 'keep' (its question: 'a withdrawal ends only by a new exact tag CI observed AND its check (PROV...)') (lang-alan-questions-25-11-v2.md:11, :30); Lang stale-labels-6a3ee89 (row 934 on 6a3ee89)]
    s.tag = { name: e.name, exact, verified: null, ...(w && by === "CI" && exact && e.name !== w.tag && !(w.seen || []).includes(e.name) ? { after_withdrawal: true } : {}) };
    s.tags_seen = tagsSeen(s);
  },
  TAG_CHECK(s, by, e, ts, rs) {
    need(e, "passed");
    voidRefused(s, rs, "a tag check");
    if (!s.tag) throw new Refused("no tag observed");
    if (!rs.fold && isPartial(s)) throw new Refused("a tag check of a ticket whose parts are not all merged");
    s.tag.verified = !!e.passed;
    if (e.passed && s.done_withdrawn && s.tag.after_withdrawal && !s.tag.wrong) s.done_withdrawn = null;      // Q20 (the Head 25-11 05:52, provisional): a withdrawal ends only by a NEW tag and its check after it
    if (!e.passed) { applyVoid(s, rs, ["TAG_CHECK_MISS"], ts, { point: (e.missed || ["?"]).join(", ") }); s.tag.verified = false; }
  },
  WRONG_TAG(s, by, e, ts, rs) {
    if (!s.tag) throw new Refused("no tag observed");
    settleLate(s, "WRONG_TAG");
    applyVoid(s, rs, ["WRONG_TAG"], ts); s.tag = { ...s.tag, wrong: true, verified: null };
  },
  BY_EYE_NOTE(s, by, e) { (s.flags.by_eye ||= []).push(e.point ?? "?"); },
  CLOSE(s, by, e, ts, rs) {
    need(e, "close_kind", "ref", "reason");
    voidRefused(s, rs, "the close");
    if (!CLOSE_KINDS.includes(e.close_kind)) throw new Refused(`close kind '${e.close_kind}' is not one of ${CLOSE_KINDS}`);
    s.closed = { kind: e.close_kind, ref: e.ref, reason: e.reason };
  },
  REOPEN(s, by, e, ts, rs) {
    if (!s.closed && !(rs.fold && (s.gh || Number.isInteger(s.reopened)))) throw new Refused("the ticket is not closed");
    if (!s.closed) s.gh = { reason: null, seen_ts: ts, ...s.gh, state: "closed" };                                          // an old log: the rules of then had shipped it on a GitHub close that today's rules do not take
    s.closed = null; amendmentsRefused(s, e); s.late_alarm = null; s.reopened = ts; tagAgain(s);
    if (s.gh && s.gh.state === "closed") s.gh = { ...s.gh, overridden: true };
  },
  ISSUE_OBSERVED(s, by, e, ts, rs) {                                                            // 4.5: what GitHub said of the issue; a look that failed is not an event ("not checked" is never "no change")
    need(e, "state", "seen_ts");
    if (!["open", "closed"].includes(e.state)) throw new Refused(`an issue is open or closed, not ${JSON.stringify(e.state)}`);
    if (!Number.isInteger(e.seen_ts) || e.seen_ts > ts) throw new Refused("seen_ts must be whole seconds, not after the event");
    const read = Array.isArray(e.labels) && e.labels.every((l) => typeof l === "string" && SAYS.test(l));      // 2.11 (Jarvis 26-11 08:06): P0 is the issue label 'priority:p0', read here, no new field
    if (!rs.fold && e.labels !== undefined && !read) throw new Refused(`labels must be a list of text (the issue's label names), not ${JSON.stringify(e.labels)}`);      // an old log folds as it was accepted
    if (Number.isInteger(s.reopened) && e.seen_ts < s.reopened) { if (rs.fold) return; throw new Refused(`a look (${e.seen_ts}) made before the REOPEN (${s.reopened}) changes nothing`); }
    if (s.gh && e.seen_ts < s.gh.seen_ts) throw new Refused(`an older look (${e.seen_ts}) cannot replace a newer one (${s.gh.seen_ts})`);
    const was = s.gh && s.gh.state, same = was === e.state, overridden = !!(same && s.gh.overridden);
    const tie = (!!s.gh && s.gh.seen_ts === e.seen_ts && (!same || !!s.gh.tie)) || (e.state === "closed" && e.seen_ts === s.reopened && !overridden);
    const reason = typeof e.reason === "string" && e.reason.trim() ? e.reason : same ? s.gh.reason : null;        // a look that says no reason does not take away the one the issue was closed with
    const labels = read ? [...e.labels] : s.gh && s.gh.labels;                                  // a look that did not read the labels does not take away the ones seen before
    s.gh = { state: e.state, reason, seen_ts: e.seen_ts, overridden, ...(tie ? { tie } : {}), ...(labels ? { labels } : {}) };
    if (e.state === "closed" && notDone(s.gh) && s.closed && s.closed.observed !== undefined) { s.closed = null; amendmentsRefused(s, e); if (!rs.fold || e.opens === "ledger") tagAgain(s); }      // GitHub says now that it was not done: a reopening as any other (the Head's own CLOSE stays)
    if (e.state === "open" && was === "closed") {
      if (s.closed && s.closed.observed !== undefined) { s.closed = null; amendmentsRefused(s, e); }                          // a close that came from GitHub ends with it; the Head's own CLOSE stays and is an alarm
      applyVoid(s, rs, ["ISSUE_REOPENED"], ts);                                                  // TAG.json: a Released row's label is withheld again
    }
  },
  // ---- 1.12 work-state events: signed, append-only; a hold or a wait neither adds to nor resets any loop counter, and both survive a stage move ----
  SET_HOLD(s, by, e, ts, rs) {
    if (!rs.fold) need(e, "why", "release_condition");
    needWords(e, rs, "why", "release_condition");
    if (s.held) throw new Refused("the ticket is already on hold: clear the hold first");
    s.held = { reason: String(e.why), why: String(e.why), release_condition: String(e.release_condition), by, since: ts };
  },
  CLEAR_HOLD(s, by, e, ts, rs) {
    need(e, "reason");
    if (!s.held) throw new Refused("the ticket is not on hold");
    needWords(e, rs, "reason");
    endHold(s, ts);
  },
  SET_WAITING_ON(s, by, e, ts, rs) {
    need(e, "target", "since", "set_by");
    if (rs.fold) { s.waiting_on = { target: String(e.target), since: Number.isInteger(e.since) ? e.since : ts, set_by: String(e.set_by), signed_by: by, ts }; return; }
    needWords(e, rs, "target");
    if (!Number.isInteger(e.since) || e.since < 0) throw new Refused("since must be whole seconds");
    if (e.since > ts) throw new Refused("since must be whole seconds, not after the event");          // Lang 26-11 C2: as ISSUE_OBSERVED's seen_ts
    needWords(e, rs, "set_by");
    if (by !== "Head" && by !== "Human" && s.builder && samePerson(e.set_by, s.builder.actor)) throw new Refused("the builder does not exempt their own row by a wait");      // Q6; own is read from set_by, by the R11 check (Lang 26-11 C1)
    if (s.waiting_on) needSetter(s.waiting_on, by, e.set_by);
    s.waiting_on = { target: e.target, since: e.since, set_by: String(e.set_by), signed_by: by, ts };       // a later one replaces the earlier (row 1523: #1594, then #1602)
  },
  CLEAR_WAITING_ON(s, by, e, ts, rs) {
    need(e, "reason");
    if (!s.waiting_on) throw new Refused("the ticket is not waiting on anything");
    needWords(e, rs, "reason");
    if (!rs.fold && by !== "Head" && by !== "Human") throw new Refused(`a clear names no person: only the Head or the Human clears a wait (${s.waiting_on.signed_by}, ${s.waiting_on.set_by} set it and asks the Head)`);      // ruling A17 (DR14, Jarvis 26-11 03:28): until an event carries the acting person; at the door only. The Human may always clear (Jarvis 26-11 08:11: 'only Jarvis' means among the agents)
    s.waiting_on = null;
    if (s.stage === 2) s.wait_cleared = { ts, at: buildAt(s, ts) };                                 // G13: a fresh pair of logs from the clear of a wait
  },
  ACTIVITY(s, by, e, ts, rs) {
    need(e, "what");
    needWords(e, rs, "what");                                                                       // Q14
    if (typeof e.what === "string" && PUSH.test(e.what)) pushTold(s, typeof e.actor === "string" && e.actor.trim() ? e.actor : null, null);
  },                                                      // a push, a PR or a build line: evidence the row is moving (counted as evidence by decide)
  STALLED(s, by, e, ts, rs) {
    if (e.stage !== undefined && e.stage !== null && e.stage !== s.stage) throw new Refused(`stalled for stage ${e.stage} but the ticket is at ${s.stage}`);      // a sweep's view may be older than the row
    if (s.held) throw new Refused("a held ticket is never stalled");
    if (s.waiting_on) throw new Refused("a ticket that waits on something is never stalled");
    if (s.stage < 1 || s.stage > 5) throw new Refused(`only a ticket in stages 1 to 5 can stall; the ticket is at ${s.stage}`);
    if (!rs.fold) needQuiet(s, ts, rs.cfg);
    if (!s.stalled) s.stalled_ts = ts;
    s.stalled = true;
  },
  HOLD(s, by, e, ts, rs) { saysSomething(e, rs, "reason"); if (s.held && !rs.fold) throw new Refused("the ticket is already on hold: clear the hold first"); s.held = { reason: e.reason ?? "", since: ts }; },
  RESUME(s, by, e, ts, rs) {
    if (!s.held) throw new Refused("the ticket is not on hold");
    if (!rs.fold && s.held.release_condition !== undefined && !String(e.reason ?? "").trim()) throw new Refused("a hold signed with SET_HOLD is resumed with a reason: reason must be text with a letter or a digit in it");      // RR:126, RR:129 (INFERRED for RESUME)
    saysSomething(e, rs, "reason");
    endHold(s, ts);
  },
  PIN(s, by, e, ts, rs) {                                                                           // 4.4: owner is the role that signed it, `by` the person the old CLI names; an expiry is a time after the pin
    need(e, "reason");
    needWords(e, rs, "reason");
    saysSomething(e, rs, "by");
    const expires = e.expires ?? null;
    if (!rs.fold && expires === null) throw new Refused("a pin needs an expiry");                          // Q4 (the Head, 25-11 02:34); a pin the import brings is kept as it is
    if (!rs.fold && expires !== null && !(Number.isInteger(expires) && expires > ts)) throw new Refused(`a pin's expiry must be whole seconds after the pin, not ${JSON.stringify(expires)}`);
    s.pinned = { owner: by, reason: e.reason, expires, by: e.by ?? null, stage: s.stage, ts };
  },
  UNPIN(s, by, e, ts, rs) { if (!s.pinned) throw new Refused("the ticket is not pinned"); saysSomething(e, rs, "reason"); s.pinned = null; },
  // A21 / DECISIONS 57 (Jarvis 26-11 03:28): a pin past its expiry and a hold older than 72 h stay in force and send the Head one line a day; nothing here ends them. The day told is kept on the pin / the hold itself
  PIN_EXPIRED(s, by, e, ts, rs) {
    if (!s.pinned) { if (rs.fold) return; throw new Refused("the ticket is not pinned"); }      // an old log: the line was stored while a pin held, the pin is gone since: it does nothing (refused live only)
    if (!rs.fold) dailyLine(s.pinned, e, ts, "pin_ts", s.pinned.ts, "another pin", s.pinned.expires, "the pin is not past its expiry");
    s.pinned = { ...s.pinned, told_day: e.day };
  },
  HOLD_OLD(s, by, e, ts, rs) {
    if (!s.held) { if (rs.fold) return; throw new Refused("the ticket is not on hold"); }      // an old log: as PIN_EXPIRED, it does nothing on a row no longer held (refused live only)
    if (!rs.fold) dailyLine(s.held, e, ts, "hold_since", s.held.since, "another hold", Number.isInteger(s.held.since) ? s.held.since + HOLD_LINE_AFTER_H * 3600 : null, `the hold is not ${HOLD_LINE_AFTER_H} h old`);
    s.held = { ...s.held, told_day: e.day };
  },
  // ---- 4.1: the ledger decisions of the CLI (own, release, dispose, verdict, setpr, sizereason): facts about the row, never a stage ----
  OWNER_SET(s, by, e) {
    need(e, "owner");
    if (!LEADS.includes(String(e.owner).toLowerCase())) throw new Refused("owner must be one of " + [...LEADS].sort().join("|"));
    if (s.owner === String(e.owner).toLowerCase()) throw new Refused(`the ticket is already owned by ${s.owner}`);
    s.owner = String(e.owner).toLowerCase();
  },
  RELEASE_SET(s, by, e) {
    need(e, "release");
    if (e.release !== "none" && !/^\d+(\.\d+)*$/.test(e.release)) throw new Refused("release must be a version like 1.3.5, or none");
    if (s.release === e.release) throw new Refused(`the ticket is already release ${e.release}`);
    s.release = e.release;
  },
  DISPOSED(s, by, e, ts) {
    need(e, "disposition", "ref", "reason");                                     // (the event's own `kind` is its type, so the disposition kind is `disposition`)
    if (!KINDS.includes(e.disposition)) throw new Refused("kind must be one of " + KINDS.join("|"));
    s.disposition = { kind: e.disposition, ref: e.ref, reason: e.reason, by: e.by ?? null, ts };
  },
  VERDICT(s, by, e, ts) {
    need(e, "value", "ref");
    if (!["DONE", "PARTIAL"].includes(e.value)) throw new Refused("verdict must be DONE or PARTIAL");
    s.verdict = { value: e.value, ref: e.ref, by: e.by ?? null, ts };
  },
  PR_SET(s, by, e) {
    need(e, "pr");
    if (!Number.isInteger(e.pr)) throw new Refused("pr must be a number");
    if (s.pinned) throw new Refused(`the ticket is pinned (${pinWho(s.pinned)}): unpin it first`);
    if (s.ledger_pr === e.pr) throw new Refused(`the ticket already has pr ${e.pr}`);
    s.ledger_pr = e.pr;
  },
  STUCK_ALERT(s, by, e, ts) {
    need(e, "level");
    if (!["alert", "super"].includes(e.level)) throw new Refused(`stuck level '${e.level}' is not alert or super`);
    if (e.stage !== undefined && e.stage !== null && e.stage !== s.stage) throw new Refused(`stuck alert for stage ${e.stage} but the ticket is at ${s.stage}`);
    s.flags.stuck_level = e.level; (s.flags.alerts ||= []).push({ level: e.level, stage: s.stage, ts });
    stepDone(s, e);
  },
  STUCK_CHECK(s, by, e, ts) { s.flags.last_check_ts = ts; delete s.flags.paused_since_check; stepDone(s, e); },
  UNASSIGNED_ALERT(s, by, e, ts) { s.flags.assign_fde_ts = ts; },
  // ALAN 25-11 12:47 (R4, FINAL; was Q17, never): a Ready row with no builder and no activity goes to Wanda, once in a stay: a line, it holds nothing and no loop counts it. The hours: BUILDER.json timers
  READY_ESCALATED(s, by, e, ts, rs) {
    if (!rs.fold) {
      const h = rs.cfg.timers.stage1_escalate_after_h;
      if (s.stage !== 1) throw new Refused(`only a ticket in Ready to build is escalated by its hours; the ticket is at ${s.stage}`);
      if (s.held) throw new Refused("the ticket is on hold, its clocks are paused");
      if (s.waiting_on) throw new Refused("a ticket that waits on something is exempt");
      if (s.flags.ready_escalated) throw new Refused("already escalated to wanda in this stay");
      if (readyQuiet(s, ts) < h * 3600) throw new Refused(`less than ${h} h with no activity (hours on hold taken off)`);
    }
    if (s.stage === 1 && !s.flags.ready_escalated) s.flags.ready_escalated = { to: SEES_EVERY_ESCALATION, since: ts, hours: Math.floor(readyQuiet(s, ts) / 3600) };
  },
  BALANCE_COUNT(s, by, e, ts) { s.flags.last_balance_ts = ts; delete s.flags.paused_since_balance; },
  DEEP_DIVE(s, by, e, ts) { s.flags.last_deep_dive_ts = ts; stepDone(s, e); },
  CUT_STARTED(s, by, e, ts, rs) {
    need(e, "cut"); if (!s.merged) throw new Refused("a cut carries merged tickets only");
    const c = s.flags.cut;
    if (!rs.fold && c && !c.done) throw new Refused(`the cut ${c.id} is open on this ticket: CUT_DONE first (3.6: an open cut is never replaced, so its alert is not lost)`);      // at the door only: an old log's second start folds as it was taken (it replaces)
    s.flags.cut = { id: e.cut, started: ts, done: null };
  },
  MIGRATED(s, by, e, ts) {
    // 7.1: one row of the old ledger becomes one event, with its source recorded; the old stage is a FACT about the import, not evidence: the first gate event replaces it
    need(e, "row", "legacy", "source");
    const L = e.legacy;
    if (!Number.isInteger(L.stage) || L.stage < 0 || L.stage > 8) throw new Refused(`the old stage ${JSON.stringify(L.stage)} is not a whole number from 0 to 8`);
    if (s.body_hash !== "legacy" || s.points.length || (!s.imported && s.version_events > 1) || (s.imported && !s.legacy && !(s.merged && s.merged.imported)))
      throw new Refused("only a row the importer created, with nothing of its own on it, is imported: a stage is never typed onto another row");
    if (!s.legacy && s.lint) throw new Refused("the ticket already has gate evidence: it cannot be imported over it");
    // D6 (24-11 fold): the old ledger's stages 5 (Reads passed) and 6 (Merge ready) are ONE stage, 5 "Ready to merge" (id 6 is retired). An old row keeps it only
    // when the import records a green read on the exact head (`read_green_head`: true); a row without that evidence stays at 4 (In reads), as a fact, never as proof.
    // Renumber (24-11, Human via Wanda M18014): the legacy block carries the OLD ledger's ids (0 to 8, kept on the import side); the machine shows the NEW ones: old 7 Merged is 6, old 8 Released is 7.
    const mapped = (L.stage === 5 || L.stage === 6) ? (L.read_green_head === true ? 5 : 4) : L.stage === 7 ? 6 : L.stage === 8 ? 7 : L.stage;
    const set = s.imported ? s.imported.set : {};                           // what the last import set
    s.legacy = { stage: mapped, old_stage: L.stage, src: L.src ?? null, source: e.source, row: e.row };
    s.imported = { stage: mapped, old_stage: L.stage, src: L.src ?? null, source: e.source, row: e.row, set: { ...set } };      // stays for good: the report of what the hand-over changed reads it
    // C1 (25-11): what an earlier import said of the merge, the done-check and the tag goes with it; a tag observed or checked by a signed event of our own stays
    if (s.tag && s.merged && s.merged.imported && s.tag.of === undefined) s.tag = { ...s.tag, of: s.merged.pr };      // whose tag it is, should another merge stand next (the Head 25-11 05:59, provisional)
    if (s.merged && s.merged.imported) Object.assign(s, { merged: null, pr: null });
    if (s.done && s.done.imported) s.done = null;
    if (!ownTag(s)) s.tag = null;
    // C2 (25-11): the row reads as this copy has it; what the last import set and this copy no longer has is taken away. A field that no longer holds what the last import set, or that the
    // importer lists as touched by an event of our own (`native`), is left alone.
    const pin = s.pinned, samePin = L.pin && pin && pin.owner === null && pin.reason === (L.pin.reason ?? "") && pin.by === (L.pin.by ?? null);      // a second import of the same pin or hold keeps its time (Lang 25-11)
    const ps = L.pin ? L.pin.stage ?? L.stage : null, shown = ps === L.stage ? mapped : ps === 7 ? 6 : ps === 8 ? 7 : ps === 6 ? 5 : ps;                // a pin's old stage id is shown as the row's is
    const copy = { owner: L.owner ? String(L.owner).toLowerCase() : null, release: L.release || null, ledger_pr: L.pr === undefined || L.pr === "" ? null : L.pr, size_reason: L.size_reason || null,
      disposition: L.disposition || null, verdict: L.verdict || null,
      pinned: L.pin ? { owner: null, reason: L.pin.reason ?? "", expires: null, by: L.pin.by ?? null, stage: shown, ts: L.pin.ts ?? (samePin ? pin.ts : ts) } : null,
      held: L.hold ? (s.held && s.held.reason === String(L.hold) ? s.held : { reason: String(L.hold), since: ts }) : null };
    const own = Array.isArray(e.native) ? e.native : [], same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
    for (const [k, v] of Object.entries(copy)) {
      if (v === null && (own.includes(k) || !set || !same(s[k], set[k]))) continue;      // nothing a signed event of our own set is taken away (and no `set`, stored before 25-11: nothing is); a value the copy HAS is written as before: IMP on native rows is ALAN's
      if (k === "held" && s.held && !same(s.held, v)) endHold(s, ts);                          // the time it was held stays out of the clocks, as when a hold is cleared
      s[k] = v;
      s.imported.set[k] = structuredClone(v);
    }
    if (Number.isInteger(s.hold_stage)) s.hold_stage = null;                                       // the imported stage is what the old ledger says, held or not (DR16)
  },
  MERGE_FACT_IMPORTED(s, by, e, ts) {
    // 7.1 (Wanda 13:23): an old row at old stage 7 or 8 (now 6 Merged or 7 Released) keeps it by a recorded FACT: the PR that GitHub merged. No head and no merge sha are known, so none is invented.
    need(e, "source");
    if (!s.legacy || s.legacy.stage < 6) throw new Refused("only an imported row at stage 6 (Merged) or 7 (Released) takes a merge fact");
    const unknown = e.unknown_pr === true;                                  // Wanda 13:51: a tagged Released row with no merged PR in the old row is accepted on the release.json fact; the PR is recorded as UNKNOWN
    if (unknown && s.legacy.stage !== 7) throw new Refused("only a stage 7 (Released) row may have an unknown merged PR");
    if (!unknown && !Number.isInteger(e.pr)) throw new Refused("pr must be a number");
    if (s.tag && s.tag.of !== undefined) { const { of, ...tag } = s.tag; s.tag = of === (unknown ? null : e.pr) ? tag : null; }      // the same merge keeps its tag; another one has none
    s.pr = { number: unknown ? null : e.pr, head: "", size: 0, state: "merged" };
    s.merged = { head: "", merge_sha: null, pr: unknown ? null : e.pr, imported: true, unknown_pr: unknown, source: e.source };
    if (e.final || s.legacy.stage === 6) s.legacy = null;                 // a Merged row is now carried by its evidence; a Released row waits for its release fact
  },
  RELEASE_FACT_IMPORTED(s, by, e) {
    // the tag that release.json shows for the row (an exact one): stage 8 by fact; the done-check and the tag check were done under the old system and are NOT claimed here
    need(e, "tag", "source");
    if (!s.legacy || s.legacy.stage !== 7) throw new Refused("only an imported row at stage 7 (Released) takes a release fact");
    if (!s.merged || !s.merged.imported) throw new Refused("a release fact needs the imported merge fact first");
    s.done = { head8: "", acceptance_verified_sha: null, imported: true, source: e.source };
    s.merged.release_fact = true;
    if (!ownTag(s)) s.tag = { name: e.tag, exact: EXACT_TAG.test(e.tag), verified: null, imported: true, source: e.source };
    s.legacy = null;
  },
  CUT_ALERT(s, by, e, ts) {
    const c = s.flags.cut;
    if (!c) throw new Refused("no cut started for this ticket");
    if (c.done) throw new Refused("the cut is done: nothing to alert");
    if (c.alerted) throw new Refused("the cut was already alerted");
    s.flags.cut = { ...c, alerted: ts };
  },
  // the counted facts of the loops (24-11): each is only a FACT; the counting, the cap and the hold are done by countLoop and settleLoops from the gate files
  CHASE(s, by, e, ts, rs) {
    if (s.stage !== 2) throw new Refused(`a chase is for a ticket in Building; the ticket is at ${s.stage}`);
    if (!["stalled", "queued"].includes(s.work_state)) throw new Refused(`a row that is ${s.work_state} is never chased`);      // design 10.4: hold, waiting_on and active rows are listed, not chased
    if (!rs.fold) {
      const h = needQuiet(s, ts, rs.cfg), last = s.flags.last_chase_ts;
      if (last && ts - last - (s.flags.paused_since_chase || 0) < h * 3600) throw new Refused(`less than ${h} h since the last chase (hours on hold taken off)`);      // Q13
    }
    s.flags.last_chase_ts = ts; delete s.flags.paused_since_chase;
  },
  MERGE_REFUSED(s, by, e) { openPr(s); if (s.stage !== 5) throw new Refused(`a merge refusal is for a ticket at Ready to merge; the ticket is at ${s.stage}`); },
  SHARD_FAILED(s) { if (!s.merged) throw new Refused("a shard failure is for a merged ticket"); },
  REVIEW_CHANGES(s, by, e) { if (s.stage !== 0) throw new Refused(`a ticket review correction is for a ticket in Backlog; the ticket is at ${s.stage}`); },
  LOOP_RESOLVED(s, by, e, ts, rs) {
    need(e, "stage", "reason");
    if (!rs.fold && !Number.isInteger(e.stage)) throw new Refused(`stage must be a whole number, not ${JSON.stringify(e.stage)}`);
    if (e.stage === 4 && s.flags.escalated && by === s.flags.escalated.role) {
      if (!String(e.reason).trim()) throw new Refused("a resolution needs a reason");
      s.flags.returns_resolved = [...(s.flags.returns_resolved || []), { by, reason: cut(String(e.reason).trim(), 500), ts }];
      delete s.flags.escalated; delete s.flags.back_to_4_from_5;
      return;
    }
    const st = s.loops && s.loops[e.stage];
    if (!st || !st.escalated) throw new Refused(`no loop is escalated at stage ${e.stage}: nothing to resolve`);
    if (!st.escalated.resolved_by.includes(by)) throw new Refused(`only ${JSON.stringify(st.escalated.resolved_by)} may resolve the loop at stage ${e.stage}, not ${by}`);
    if (!String(e.reason).trim()) throw new Refused("a resolution needs a reason");
    const kept = [...(st.resolved || []), { by, reason: cut(String(e.reason).trim(), 500), ts, at_attempt: st.escalated.at_attempt }];
    if (e.stage === 5) delete s.flags.back_to_4_from_5;                                        // Q8: one count, so it starts again as one
    s.loops[e.stage] = { attempts: {}, overruns: 0, escalated: null, since_ts: ts, resolved: kept };       // a fresh count; the history stays (the daily retro lists it)
  },
  // ---- item 6, the circuit breaker across rows: the machine is per ticket, so the pause is an event of the row that tripped it. While any row has an open one the scheduler sends nothing. The event carries
  // the numbers of its day: a replay never asks today's files (null = OFF there refuses a new pause only).
  SWEEP_PAUSED(s, by, e, ts, rs) {
    if (!rs.fold) {
      const b = rs.cfg.circuit_breaker;
      if (!b) throw new Refused("no circuit breaker is set in the gate files: the sweep is not paused");
      need(e, "n", "window_h", "resumed_by", "rows");
      if (e.n !== b.n || e.window_h !== b.window_h || JSON.stringify(e.resumed_by) !== JSON.stringify(b.resumed_by)) throw new Refused("the numbers of the pause are not those of the gate files");
      if (!Array.isArray(e.rows) || e.rows.some((r) => typeof r !== "string" || !r.trim()) || new Set(e.rows).size < b.n) throw new Refused(`a pause names its rows, ${b.n} or more different ones`);
      if (s.flags.sweep_pause) throw new Refused("the sweep is already paused on this row");
    }
    s.flags.sweep_pause = { ts, n: e.n, window_h: e.window_h, rows: e.rows, resumed_by: e.resumed_by };
  },
  SWEEP_RESUMED(s, by, e, ts, rs) {
    const p = s.flags.sweep_pause;
    if (!rs.fold) {
      need(e, "reason");
      if (!String(e.reason).trim()) throw new Refused("a resume needs a reason");
      if (!p) throw new Refused("the sweep is not paused on this row");
      const may = (Array.isArray(p.resumed_by) ? p.resumed_by : []).filter((r) => EVENT_SIGNERS.SWEEP_RESUMED.includes(r));      // a pause of a log that names nobody who can sign is for any signer of the resume: never one without an end
      if (may.length && !may.includes(by)) throw new Refused(`only ${JSON.stringify(may)} may resume this pause, not ${by}`);
    }
    if (!p) return;
    delete s.flags.sweep_pause;
    s.flags.sweep_resumed = { paused: p.ts, ts, by, reason: cut(String(e.reason ?? "").trim(), 500) };
  },
  CUT_DONE(s, by, e, ts) { if (!s.flags.cut) throw new Refused("no cut started for this ticket"); s.flags.cut = { ...s.flags.cut, done: ts }; },
};

// stage 5 with nothing left to wait for (the old stage 6). A part of a partial row already counts once a first part is merged (as before the fold).
function readyToMerge(s, cfg, fold) {
  if (s.loops && Object.entries(s.loops).some(([k, st]) => st.escalated && Number(k) <= 5 && holds(k, cfg) && !(fold && Number(k) === 3 && isPartial(s)))) return false;           // an escalated loop holds the row: the Head resolves it first
  const [stage, why] = deriveChain(s, cfg);                                   // the same for a PARTIAL row: its open part needs all of its own evidence (it needed none until 25-11)
  return s.stage === 5 && stage === 5 && why === null;
}

// -> true when it is about the head of the open PR. A result for another head never replaces one for this head; it is kept only when there is none (it may arrive before its head does).
// a head said by its first letters, or in other letters (a red or a skipped check counts; a green so told is no proof)
const WHOLE = 40;                                                                                // the letters of a whole head
const ofHead = (said, head) => typeof said === "string" && typeof head === "string" && said.length >= 7 && head.toLowerCase().startsWith(said.toLowerCase());
function check(s, e, result) {
  need(e, "name", "head");
  const pr = openPr(s);
  if (result !== "green" && (ofHead(e.head, pr.head) || ofHead(pr.head, e.head))) e = { ...e, head: pr.head };
  const mine = e.head === pr.head, was = s.checks[e.name];
  if (mine || !was || was.head !== pr.head) s.checks[e.name] = { head: e.head, result };
  const told = Object.assign(Object.create(null), earlyOf(s, e.name));      // by name and head: a result about another head is kept for that head (N3: no names every object has, also when one is written)
  if (mine) delete told[e.head];
  const proof = e.head.length === WHOLE && (result !== "green" || e.head === e.head.toLowerCase());      // N2, one case rule (as ofHead): only the whole head takes back what was told of it; a green told in capitals is no proof
  if (proof) for (const h of Object.keys(told)) if (h !== e.head && ofHead(h, e.head)) delete told[h];      // what was told by the first letters, or whole in other letters, before: only the whole head takes it back
  const kept = result === "green" && !proof && told[e.head] && told[e.head].result !== "green";                     // and a green by the first letters, or in capitals, takes no red back
  if ((!mine || result !== "green") && !kept) told[e.head] = { head: e.head, result, cause: e.cause ?? null, ...(mine ? { counted: true } : {}) };      // a red of this head is kept for when the head comes back (it is not a new run then)
  if (!mine || result !== "green" || (s.early_checks || {})[e.name]) s.early_checks = { ...(s.early_checks || {}), [e.name]: told };
  return mine;
}
// What CI said of this head before the row was on it (a red or skipped check, a merge state) counts as it does after the push (Lang 25-11 04:27). Nothing else is ruled: what is carried beside it stays as it was (ALAN).
// -> the reds to count in the loop, as the events they were.
const earlyOf = (s, name) => { const x = (s.early_checks || {})[name] || {}; return typeof x.result === "string" ? { [x.head]: x } : x; };      // (a row stored by 6966e1d kept one per name)
// { head: { state, n } }, n = the event's number in the row; (a row stored by 7a83c55 kept one, { head, state }; one by 0083983 kept { head: state })
// the last dirty and the last clean one told of that head (an entry stored before they were kept: by its own word)
const sawOf = (x, state, n) => ({ dirty: who(state) === "dirty" ? n : x ? x.dirty ?? (who(x.state) === "dirty" ? x.n : null) : null, clean: state === "clean" ? n : x ? x.clean ?? (x.state === "clean" ? x.n : null) : null });
function mergeTold(s) {
  const m = s.early_merge || {};
  if (typeof m.head === "string" && typeof m.state === "string") return { [m.head]: { state: m.state, n: 0 } };
  return Object.fromEntries(Object.entries(m).map(([h, v]) => [h, typeof v === "string" ? { state: v, n: 0 } : v]));
}
function earlyFacts(s, rs, ts) {
  const head = s.pr.head, reds = [];
  for (const name of Object.keys(s.early_checks || {}).sort()) {                                   // sorted: the store sorts its keys, a live row must not go another way
    const said = earlyOf(s, name), short = Object.keys(said).filter((h) => h !== head && said[h].result !== "green" && ofHead(h, head)).sort().pop(), c = short ? said[short] : Object.hasOwn(said, head) ? said[head] : undefined;      // (a whole head told later took the short one away; N3: a head is never looked up among the names every object has)
    if (!c) continue;
    s.early_checks = { ...s.early_checks, [name]: Object.fromEntries(Object.entries(said).filter(([h]) => (h !== head || c.result !== "green") && !(h !== head && ofHead(h, head)))) };
    if (c.result === "green") continue;
    s.early_checks[name] = { ...s.early_checks[name], [head]: { ...c, head, counted: true } };      // (N3: written as an own key, also for a head called __proto__)
    s.checks[name] = { head, result: c.result };
    const kind = c.result === "red" ? "CHECK_RED" : "CHECK_SKIPPED";
    redCheck(s, rs, ts, name, kind);
    if (!c.counted) reds.push({ kind, name, head, cause: c.cause });
  }
  const told = mergeTold(s), ours = ([h, x]) => h && (head.startsWith(h) || (x.state !== "clean" && ofHead(h, head))), mine = Object.entries(told).filter(ours).sort((a, b) => a[1].n - b[1].n || (a[1].state === "clean" ? -1 : 1) - (b[1].state === "clean" ? -1 : 1));      // told by the whole head or by its first letters, as at the head itself; the LAST one told (by its event, not by the order of the keys)
  if (mine.length) {
    s.early_merge = Object.fromEntries(Object.entries(told).filter((x) => !ours(x)));
    const { state } = mine[mine.length - 1][1];
    if (state !== "clean") {                                                              // a dirty state of it ends the read also when another word came after it, as at the head itself; a clean one after it: the last told stands
      const dirtyAt = Math.max(-1, ...mine.map(([, x]) => (who(x.state) === "dirty" ? x.n : x.dirty ?? -1))), cleanAt = Math.max(-1, ...mine.map(([h, x]) => (!head.startsWith(h) ? -1 : x.state === "clean" ? x.n : x.clean ?? -1)));      // (in capitals a clean one is no proof)
      notMergeable(s, rs, dirtyAt > cleanAt ? "dirty" : state, ts);
      s.merge_state = state;
    }
  }
  return reds;
}
// a required check that is red or skipped on this head: the void lines of its gate; taken while the row stands below that gate it ends the gate's approval and the read all the same
// R1b (ALAN 25-11 12:47): of the states that are not clean only 'dirty' ends the read, at 5 (the file's void line) and at a held 4; the others only wait
function notMergeable(s, rs, state, ts) {
  if (who(state) !== "dirty") return;
  applyVoid(s, rs, ["MERGEABLE_NOT_CLEAN"], ts);
  if (approvedAt4(s)) s.read = null;
}
const approvedAt4 = (s) => s.stage === 4 && !!s.read && s.read.verdict === "APPROVE";                // held there (the 06:52 reader's C4; the Head 25-11 11:31, M20730); a CHANGES read keeps its points
function redCheck(s, rs, ts, name, kind) {
  applyVoid(s, rs, [kind === "CHECK_RED" ? "REQUIRED_CHECK_RED" : "REQUIRED_CHECK_SKIPPED"], ts, { check: name }, checkGate(rs, name));
  if (rs.cfg.required_checks.includes(name)) { if (s.stage < 3) s.pt_ok = null; if (s.stage < 4 || approvedAt4(s)) s.read = null; } else if (rs.cfg.required_at_merge.includes(name) && s.stage < 5) s.read = null;
}

// a red or skipped required check, or a merge state that is not clean, told as the gate file's own event (it names no head: it is about the open PR): below its gate it ends what was given all the same
export function fileFact(s, kind) {
  if (!s.pr || s.pr.state !== "open") return;
  if (kind === "MERGEABLE_NOT_CLEAN") { s.merge_state = null; if (approvedAt4(s)) s.read = null; }      // it names no word: as dirty (READING, M21001)
  if ((kind === "REQUIRED_CHECK_RED" || kind === "REQUIRED_CHECK_SKIPPED") && s.stage < 4) Object.assign(s, { checks: {}, pt_ok: null, read: null });
  if ((kind === "REQUIRED_CHECK_RED" || kind === "REQUIRED_CHECK_SKIPPED") && approvedAt4(s)) s.read = null;
}

function read(s, e, verdict, rs) {
  const cfg = rs.cfg, same = verdict === "APPROVE" ? samePerson : names;                // R11: READ_CHANGES compares as it did
  need(e, "head", "actor");
  if (!rs.fold && verdict === "APPROVE") named(e);
  const pr = openPr(s);
  const ends = verdict === "CHANGES" && s.read && s.read.verdict === "APPROVE" && cut(e.head, 8) === cut(pr.head, 8);      // C3 (the Head 25-11 12:49, M20994): below In reads too it ends the read that stands
  if (s.new_head_at_5 && !ends) throw new Refused(`a read needs the scan and the checks first: ${s.pr && s.pr.state === "open" ? newHeadText(s, cfg) : NEW_HEAD_AT_5}`);
  if (s.stage < 4 && !ends) throw new Refused(`a read needs stage 4 (In reads); the ticket is at ${s.stage}: ${s.blocked_by}`);
  const [part, why] = deriveChain(s, cfg);                                    // a PARTIAL row shows 5: the open part stands where its own evidence puts it
  if (part < 4 && !ends) throw new Refused(`a read needs stage 4 (In reads); the open part is at ${part}: ${why}`);
  if (cut(e.head, 8) !== cut(pr.head, 8)) throw new Refused(`read for ${cut(e.head, 8)} but the PR head is ${cut(pr.head, 8)}`);
  if (!rs.fold && verdict === "APPROVE" && !pr.head.startsWith(String(e.head))) throw new Refused(`a read APPROVE names the PR head or its first letters (6.8: the exact head): ${String(e.head)} is another head than ${pr.head}`);      // new at the door only (R2): another head with the same first 8 letters; the sha8 of READ.json:7 still counts
  if (s.builder && ((!isMissingName(e.actor) && !isMissingName(s.builder.actor) && who(e.actor) === who(s.builder.actor)) || (!rs.fold && verdict === "APPROVE" && samePerson(s.builder.actor, e.actor)))) throw new Refused("the builder cannot read their own work");
  if (!rs.fold && s.author_actor && same(s.author_actor, e.actor)) throw new Refused("the author cannot read their own ticket");
  if (!rs.fold && [...(pr.builders || []), ...earlier(s)].some((x) => same(x, e.actor))) throw new Refused("a builder of this change cannot read it, also after another builder took over");
  if (s.fixers.some((x) => (!isMissingName(x) && !isMissingName(e.actor) && who(x) === who(e.actor)) || (!rs.fold && same(x, e.actor)))) throw new Refused("a reader cannot approve a change they made (a different reader reads the fix)");
  if (ends && (s.stage < 4 || part < 4 || s.new_head_at_5)) { s.read = null; return true; }
  s.read = { head8: cut(pr.head, 8), points: [...(e.points || [])].sort(), actor: e.actor, verdict, ...(s.ci_scan && s.ci_scan.before_map ? { before_map: true } : {}) };
  return false;
}
