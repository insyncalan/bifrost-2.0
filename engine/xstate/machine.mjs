// X.2/X.4: the XState v5 machine, built from the generated config. One parallel machine: a region per gate (open / approved), driven by the
// evidence in `context`. Events are the domain events plus every event name a ruleset mentions ("voided_by -> events"). A refused event changes
// nothing: the guard `refused` catches it first and the action `refuse` only writes the reason (the adapter then keeps the old snapshot).
import { setup, assign, createActor } from "xstate";
import { handlers, newContext, finish, derive, EVENT_SIGNERS, SCHEDULER_EVENTS, ROLES, Refused, GATE_ORDER, applyVoid, fileFact, landLate, noteTag, gateApproved, who, isMissingName, countLoop, EVIDENCE_EVENTS, noteEvidence, EDITS, LATE_ON_CLOSED, ABOUT_THE_SWEEP, settleWorkState, cut, lateAlarm } from "./core.mjs";
import { generateConfig, loadRulesets } from "./generate.mjs";

// What each entry refusal listed in a ruleset file means, as a test of (context, signed_by, event). The TEXT comes from the file.
// A refusal name in a file that is not here stops the build: nothing is silently ignored.
export const ENTRY_TESTS = {
  SIGNER_NOT_HEAD: { event: "BUILDER_ASSIGNED", test: (s, by) => by !== "Head" },
  STAMP_NOT_CURRENT: { event: "BUILDER_ASSIGNED", test: (s, by, e) => s.stage < 1 || (e.points_hash !== undefined && e.points_hash !== s.body_hash) },
  DONE_CHECK_NAMES_OTHER_HEAD: { event: "DONE_CHECK", test: (s, by, e) => !!s.merged && e.head8 !== undefined && e.head8 !== cut(s.merged.head, 8) },
  PARTIAL_ROW_RAISED: { event: "DONE_CHECK", test: (s, by, ev) => !!s.parts && (s.parts.merged.length < s.parts.y || (s.flags.dropped === true && ev._fold !== true)) },
  READER_IS_AUTHOR: { event: ["READ_APPROVE", "READ_CHANGES"], test: (s, by, e) => !isMissingName(e.actor) && ((!!s.builder && !isMissingName(s.builder.actor) && who(e.actor) === who(s.builder.actor)) || (!isMissingName(s.author_actor) && who(e.actor) === who(s.author_actor))) },
  SIZE_BAND_EXCEEDED: { event: null, derive: true },        // not an event: the gate does not open (core.derive reads its words from the file), so a CI fact is never thrown away
};
const LEGACY_KEEPS = new Set(["MIGRATED", "MERGE_FACT_IMPORTED", "RELEASE_FACT_IMPORTED", "OWNER_SET", "RELEASE_SET", "DISPOSED", "VERDICT", "PIN", "UNPIN", "SIZE_REASON", "HOLD", "RESUME", "SET_HOLD", "CLEAR_HOLD", "SET_WAITING_ON", "CLEAR_WAITING_ON", "STALLED", "PR_SET", "CLOSE", "REOPEN", "ISSUE_OBSERVED", "BUILD_LOG", "BUILD_NOT_CHECKED", "BUILD_KEPT", "BUILD_STAYS", "EVIDENCE_READ", "ACTIVITY", "CHASE", "ARGOS_RESULT", "NAMED_TEST_FLAKY", "NAMED_TEST_STABLE", "REVIEW_CHANGES", "MERGE_REFUSED", "SHARD_FAILED", "LOOP_RESOLVED", "HEADER_EDITED", "BY_EYE_NOTE", "STUCK_ALERT", "STUCK_CHECK", "UNASSIGNED_ALERT", "READY_ESCALATED", "BALANCE_COUNT", "DEEP_DIVE", "CUT_STARTED", "CUT_DONE", "CUT_ALERT", "PIN_EXPIRED", "HOLD_OLD", "BUILDER_RELEASED", ...ABOUT_THE_SWEEP]);
// the fields every comparison rests on: text is text, a list of points is a list of texts (checked at the door only)
const MERGED_PR_KEEPS = new Set(["REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN"]);      // N6 ruling A (Wanda 26-11 08:30, WO-M22786): their void lines keep a merged PR's read and merge_state
const TEXTS = ["head", "head8", "hash", "merge_sha", "actor", "author_actor", "builder", "fixed_by", "points_hash", "name", "cause", "state"];
const texts = (v) => Array.isArray(v) && v.every((x) => typeof x === "string" && x.trim());
const ownKind = (v) => "xstate$$type" in v || ("sessionId" in v && "send" in v);
// an event without them: a field that holds one is not there, a list is without those members
const withoutActors = (e) => Object.fromEntries(Object.entries(e).filter(([, x]) => Array.isArray(x) || !actorLike(x)).map(([k, x]) => [k, Array.isArray(x) ? x.filter((v) => !actorLike(v)) : x]));
// the events that take something away: such an event of an old log counts without the value. One that gives something does not count (a read by nobody)
const TAKES = new Set(["BODY_EDITED", "SCOPE_CHANGE", "POINTS_EDITED", "POINTS_VERSION_CHANGED", "POINT_MARKED_PROPOSAL", "NEWER_STAMP_OTHER_HASH", "READ_CHANGES", "NEW_COMMIT", "CHECK_RED", "CHECK_SKIPPED", "PR_CLOSED_UNMERGED", "PR_REVERTED", "DRIFT_DETECTED",
  "READY_CHECK_WITHDRAWN", "TEST_RENAMED_OR_REMOVED", "DONE_APPROVAL_WITHDRAWN", "BUILDER_RELEASED"]);
function actorLike(e) {
  const todo = [e];
  while (todo.length) {
    const v = todo.pop();
    if (!v || typeof v !== "object") continue;
    if (ownKind(v)) return true;
    todo.push(...Object.values(v));
  }
  return false;
}
function oddShape(kind, e) {
  for (const f of TEXTS) if (e[f] !== undefined && e[f] !== null && !(typeof e[f] === "string" && (f === "head8" || e[f].trim()))) return `${kind}: ${f} must be text`;
  if (kind !== "MAP_DRAFTED" && e.points !== undefined && e.points !== null && !texts(e.points)) return `${kind}: points must be a list of point names`;
  if (["PR_CLOSED_UNMERGED", "PR_REVERTED", "DRIFT_DETECTED"].includes(kind) && e.pr !== undefined && e.pr !== null && !((Number.isSafeInteger(e.pr) && e.pr > 0) || (typeof e.pr === "string" && /^[1-9][0-9]*$/.test(e.pr) && Number.isSafeInteger(Number(e.pr))))) return `${kind}: pr must be a PR number, not ${JSON.stringify(e.pr)}`;      // never taken as another PR's
  if (kind === "TAG_CHECK" && e.passed !== undefined && e.passed !== null && typeof e.passed !== "boolean") return `TAG_CHECK: passed must be true or false, not ${JSON.stringify(e.passed)}`;
  if (actorLike(e)) return `${kind}: a value the state machine would take for one of its own (xstate$$type, or sessionId with send)`;      // it freezes the row for good (hostile C)
  if (e.missed !== undefined && e.missed !== null && !texts(e.missed)) return `${kind}: missed must be a list of point names`;
  return null;
}
// said of the stage that is shown, held or not: a pin, the clock's own events, a build log (not in a replay: it was taken as the row would stand without the hold), the end of a wait
// in a replay a build log was taken at 2, shown or free (older code asked the one or the other), a review correction at 0, shown
const shownAt = (kind, at, fold) => (fold && kind === "BUILD_LOG" ? at === 2 : fold && kind === "REVIEW_CHANGES" ? at === 0 : SHOWN.has(kind));
const SHOWN = new Set([...SCHEDULER_EVENTS, "PIN", "BUILD_LOG", "CLEAR_WAITING_ON"]);
const ONCE_SIGNED_BY = { BUILDER_RELEASED: ["Scheduler"] };                                       // until 3.12 (25-11): in the log it still folds
const GENERIC_SIGNERS = ["CI", "Head", "Product Manager", "FDE", "Human"];

export function buildMachine(rulesets = loadRulesets()) {
  const cfg = generateConfig(rulesets);
  if (cfg.problems.length) throw new Error("rulesets: " + cfg.problems.join("; "));
  const refusals = [];                                           // [{ gate, name, event, blocked_by, test }]
  for (const g of GATE_ORDER) for (const [name, r] of Object.entries(cfg.gates[g].refusals)) {
    if (!ENTRY_TESTS[name]) throw new Error(`entry refusal ${g}/${name} has no test in machine.mjs`);
    if (ENTRY_TESTS[name].derive) continue;
    refusals.push({ gate: g, name, events: [].concat(ENTRY_TESTS[name].event), blocked_by: r.blocked_by, test: ENTRY_TESTS[name].test });
  }
  // every event: the domain events with a handler, then the ruleset's own names that have none (a void with no data, or a keep)
  const kinds = new Set([...Object.keys(handlers), ...cfg.ruleset_events]);
  const generic = [...cfg.ruleset_events].filter((n) => !handlers[n]);
  // the loops are checked here too: the machine never runs on a loop that cannot count, cannot escalate or cannot be resolved (Python's validator is not the only door, Lang 25-11)
  for (const [k, lp] of Object.entries(cfg.cfg.loops || {})) {
    const bad = [];
    for (const n of lp.counts) if (!kinds.has(n)) bad.push(`counts an event that does not exist: ${n}`);
    if (lp.cap === undefined) bad.push("cap is missing (null must be written on purpose)");
    if (lp.cap !== null && lp.cap !== undefined) {
      if (!Number.isInteger(lp.cap) || lp.cap < 1) bad.push(`cap ${JSON.stringify(lp.cap)} is not a whole number from 1`);
      if (!ROLES.includes(lp.escalate_to)) bad.push(`escalate_to ${JSON.stringify(lp.escalate_to)} is not a role`);
      if (!lp.resolved_by.length || lp.resolved_by.some((r) => !(EVENT_SIGNERS.LOOP_RESOLVED || []).includes(r))) bad.push(`resolved_by ${JSON.stringify(lp.resolved_by)}: every one must be able to sign LOOP_RESOLVED`);
    }
    if (bad.length) throw new Error(`rulesets: loop of stage ${k}: ${bad.join("; ")}`);
  }
  const rs = { gates: cfg.gates, cfg: cfg.cfg };
  const voidNames = new Set(GATE_ORDER.flatMap((g) => Object.keys(cfg.gates[g].voids)));
  const factOnly = new Set([...cfg.ruleset_events].filter((n) => !handlers[n] && !voidNames.has(n)));      // a name that is only ever a not_voided_by line, with no data of its own: a fact, not a gate event (Q18, 25-11)
  const signersOf = (k) => EVENT_SIGNERS[k] || GENERIC_SIGNERS;

  // the decision for one event on one context: -> { refusal } or { ctx }. Pure.
  // Whatever an event carries, the row is never left half way: what a handler cannot read is refused at the door; in a replay of an old log it is a fact with no effect (as it was when it was written).
  function decide(ctxIn, by, ev, ts) {
    try {
      if (!(ev._fold === true && actorLike(ev))) return decided(ctxIn, by, ev, ts);
      if (!TAKES.has(ev.type)) throw new Error("a value the state machine would take for one of its own");
      const { xstate$$type: _x, send: _s, ...rest } = ev;                                     // an old log: the event counts, a value the state machine would take for one of its own does not
      const got = decided(ctxIn, by, withoutActors(rest), ts);
      if (got.refusal) throw new Error(got.refusal);
      got.ctx.flags.unread = (got.ctx.flags.unread || 0) + 1;
      return got;
    } catch (err) {
      if (ev._fold !== true) return { refusal: `the event cannot be read: ${cut(String((err && err.message) || "no message"), 200)}` };
      const s = structuredClone(ctxIn);
      s.version_events += 1;
      s.flags.unread = (s.flags.unread || 0) + 1;                                              // ledger.rebuild lists it on the row (X4 b)
      return { ctx: s };
    }
  }
  function decided(ctxIn, by, ev, ts) {
    const kind = ev.type;
    if (!kinds.has(kind)) return { refusal: `unknown event '${kind}'` };
    if (!ROLES.includes(by)) return { refusal: `signed_by '${by}' is not a role` };
    const s = structuredClone(ctxIn), voidBefore = s.last_void;
    if (s.exists && s.held && !Number.isInteger(s.hold_stage)) s.hold_stage = Number.isInteger(s.held.stage) ? s.held.stage : derive(s, rs.cfg)[0];      // (6966e1d kept it in the hold)      // a hold from before DR16 holds at the stage the row is at
    if (s.done_withdrawn === undefined && s.merged && s.merged.imported && s.last_void && s.last_void.event === "DONE_APPROVAL_WITHDRAWN")      // and as 7a83c55 and older showed it: by its last void alone; which tag it was is not known
      s.done_withdrawn = { tag: s.tag ? s.tag.name : null };
    if (s.merged && s.merged.withdrawn === true) {                                           // a withdrawal as 0083983 and 2cd7a68 stored it
      if (!s.done_withdrawn) s.done_withdrawn = { tag: s.tag ? s.tag.name : null };
      s.merged = { ...s.merged, withdrawn: false };
    }
    const at = s.exists ? derive(s, rs.cfg)[0] : s.stage;
    if (s.exists) s.stage = s.held && !shownAt(kind, at, ev._fold === true) ? derive(s, rs.cfg, true)[0] : at;                        // on hold: a fact is asked of the row as it would stand without the hold (it counts at the clear); `at` is where it is
    // no guard trusts a stage typed into the store (Lang X3): it is derived from the evidence again
    if (!s.exists && kind !== "CREATED") return { refusal: `${kind} for a ticket that does not exist (CREATED first)` };
    if (s.exists && kind === "CREATED") return { refusal: "the ticket already exists" };
    if (s.closed && kind !== "REOPEN" && kind !== "ISSUE_OBSERVED" && !LATE_ON_CLOSED.has(kind) && !ABOUT_THE_SWEEP.has(kind)) return { refusal: `the ticket is closed (${s.closed.kind}): only REOPEN is accepted` };
    if (ev._fold !== true && (kind === "READ_APPROVE" || kind === "READ_CHANGES") && isMissingName(ev.actor)) return { refusal: "read has no reader name" };      // N4 Q2 (Jarvis 26-11 08:48): live only, before the author check (READER_IS_AUTHOR)
    for (const r of refusals) if (r.events.includes(kind) && r.test(s, by, ev)) return { refusal: `${r.blocked_by} [entry refusal ${r.gate}/${r.name}]` };    // the ruleset's own words come first
    const fold = ev._fold === true;                                                          // a replay of the log (ledger.rebuild): checks of words and signers added later are for the door only
    if (!signersOf(kind).includes(by) && !(fold && (ONCE_SIGNED_BY[kind] || []).includes(by))) return { refusal: `${kind} may be signed by ${JSON.stringify([...signersOf(kind)].sort())}, not ${by}` };
    const odd = fold ? null : oddShape(kind, ev);
    if (odd) return { refusal: odd };
    if (!fold && ev.since !== undefined && SCHEDULER_EVENTS.includes(kind)) {               // D2 (25-11): the sweep read this row and writes later: its event is for the stay it read, as stored (an event without `since`, from the code before, is taken as it was)
      if (ev.since !== s.stage_since || (ev.stage !== undefined && ev.stage !== ctxIn.stage)) return { refusal: `${kind} is for the stay at ${cut(JSON.stringify(ev.stage ?? null), 20)} since ${cut(JSON.stringify(ev.since), 20)}; the ticket is at ${ctxIn.stage} since ${s.stage_since}` };
      if (s.held) return { refusal: `${kind}: the ticket is on hold, its clocks are paused` };
    }
    if (s.closed && LATE_ON_CLOSED.has(kind)) {                                             // ruling C, 25-11 01:25: never lost, never an automatic reopen: an alarm, the Head decides
      s.stage = at;
      s.late_alarm = lateAlarm(s, kind, by, ts, ev);
      s.version_events += 1; s.last_ts = ts;
      return { ctx: s };
    }
    if (s.legacy && !LEGACY_KEEPS.has(kind) && !factOnly.has(kind) && !(kind === "PARTS_SET" && s.legacy.stage <= 5)) s.legacy = null;      // PARTS_SET is no gate event (Q18); at 6 and 7: ALAN                              // 7.1: evidence takes over from the imported stage
    const body = { kind, ...ev }; delete body.type; delete body._by; delete body._ts; delete body._fold;
    let told;                                                                               // what a handler says beside the state: false = nothing happened (no evidence, nothing counted), a list = facts to count
    try {
      if (handlers[kind]) told = handlers[kind](s, by, body, ts, fold ? { ...rs, fold } : rs);
      else if (voidNames.has(kind)) {                                                                  // a ruleset event with no data of its own: apply the void lines
        // N6 ruling A (Wanda 26-11 08:30, WO-M22786): for a MERGED PR only, the void lines of these facts do not clear its read or merge_state; the fact is filed and counted as before
        const keep = MERGED_PR_KEEPS.has(kind) && s.pr && s.pr.state === "merged" ? { read: s.read, merge_state: s.merge_state } : null;
        applyVoid(s, rs, [kind], ts); fileFact(s, kind);
        if (keep) Object.assign(s, keep);
      }
      if (ctxIn.closed && !s.closed && (kind === "REOPEN" || body.lands === "ledger")) { if (body.lands === "ledger") s.late_alarm = null; else landLate(s, ctxIn, ts, fold ? { ...rs, fold } : rs, fold && body.lands === "none"); }      // the ledger lands what was told while it was closed, in order (25-11 08:21); an old log, and a machine asked alone: here; a look lands no alarm, ruling c
      // else: a not_voided_by event: nothing to do (it voids nothing)
      noteTag(s, ctxIn.tag);
    } catch (err) {
      if (err instanceof Refused) return { refusal: err.reason };
      throw err;
    }
    if (EDITS.has(kind) && ctxIn.stage >= 6 && s.merged) s.edit_alarm = { text: `${kind} at stage ${ctxIn.stage}: what was delivered was read and checked on the earlier text`, to: "Head", since: ts };
    s.stage = at;
    s.version_events += 1;
    if (!SCHEDULER_EVENTS.includes(kind)) s.last_ts = ts;
    finish(s, ts, rs.cfg, s.last_void !== voidBefore);
    if (EVIDENCE_EVENTS.has(kind) && told !== false) { noteEvidence(s, ts); s.evidence_n = s.version_events; settleWorkState(s, ts); }       // evidence: the row is active again (work_state, 24-11)
    for (const b of Array.isArray(told) ? told : []) countLoop(s, b.kind, b, ts, rs.cfg);     // a red that came before its head is counted when the head comes
    if (told !== false) countLoop(s, kind, body, ts, rs.cfg);                                                 // the loops (24-11): a counted failure at the stage the ticket is now in
    return { ctx: s };
  }

  const regionState = (g) => ({
    initial: "open",
    states: {
      open: { always: { guard: { type: "reached", params: { gate: g, stage: cfg.gates[g].reached } }, target: "approved" } },
      approved: { always: { guard: { type: "below", params: { gate: g, stage: cfg.gates[g].reached } }, target: "open" } },
    },
  });
  const transitions = {};
  for (const k of kinds) transitions[k] = [{ guard: "refused", actions: "refuse" }, { actions: "apply" }];

  const machine = setup({
    types: { context: {}, events: {} },
    guards: {
      refused: ({ context, event }) => !!decide(context, event._by, event, event._ts).refusal,
      reached: ({ context }, p) => gateApproved(context, p.gate, rs.cfg, p.stage),      // p.stage: the config's gates[g].reached, the file's stage_to (X.2 A2)
      below: ({ context }, p) => !gateApproved(context, p.gate, rs.cfg, p.stage),
    },
    actions: {
      refuse: assign(({ context, event }) => ({ ...context, refusal: decide(context, event._by, event, event._ts).refusal })),
      apply: assign(({ context, event }) => ({ ...decide(context, event._by, event, event._ts).ctx, refusal: null })),
    },
  }).createMachine({ id: cfg.id, type: "parallel", context: { ...newContext(), refusal: null }, on: transitions, states: Object.fromEntries(GATE_ORDER.map((g) => [g, regionState(g)])) });

  return { machine, config: cfg, kinds: [...kinds].sort(), generic, decide, derive: (ctx) => derive(ctx, rs.cfg) };
}

// one event on one persisted snapshot (or none): -> { snapshot, refusal }. The snapshot is XState's own persisted form (X.4).
export function step(built, persisted, by, event, ts, fold = false) {
  if (!built.kinds.includes(event.kind)) return { snapshot: persisted, refusal: `unknown event '${event.kind}'` };       // the machine has no transition for it
  if (persisted && persisted.status === "error") return { snapshot: persisted, refusal: "the row is frozen by an older version: fold its log again (ledger.submit does)" };      // never thawed as it is: what was 'accepted' meanwhile is not in it (Lang, list 10 F1)
  const actor = createActor(built.machine, persisted ? { snapshot: persisted } : undefined);
  actor.start();
  actor.send({ ...event, type: event.kind, _by: by, _ts: ts, _fold: fold });      // after the spread: an event cannot claim to be a replay
  const snap = actor.getPersistedSnapshot();
  actor.stop();
  const refusal = snap.context.refusal;
  if (refusal) return { snapshot: persisted ?? actor_initial(built), refusal };         // a refused event changes nothing
  return { snapshot: snap, refusal: null };
}
function actor_initial(built) {
  const a = createActor(built.machine); a.start(); const s = a.getPersistedSnapshot(); a.stop(); return s;
}
