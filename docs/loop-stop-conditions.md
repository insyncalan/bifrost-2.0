# Loop stop conditions (W10-1; the numbers are proposed and the tower lead may amend)

Source: the development-principles items on layered stops (iteration cap, budget cap covering subagents, stated completion signal, circuit breaker; no unlimited loops), on an own attempt limit for any Stop hook (it has no built-in guard) and on hard rules in hooks and gates; the loops notes on max_turns / max_budget_usd and on loop types. NOT CHECKED: those source documents were not on the box that wrote this.

## Rule
Every recurring job states five things: iteration cap, budget cap, circuit breaker, stop signal, where its state lives. A job missing one does not start.
Circuit breaker default: 3 consecutive empty or errored ticks stop the loop and report once (an errored tick is "not checked", never "no change").
A "helper spawn" cap counts only the spawns this loop job makes. It is separate from the lead's running-agent floor and ceiling (min 10, target 15, max 20 running): the floor counts agents running now, the cap counts spawns the job may start in a day.

## The five jobs (all values proposed)
Budget cap is RECORDED only, not enforced: each job writes its spawn count to its state file, but the cap is never enforced and never reported (the budget cap rule, R7, is parked): nothing stops a spawn or raises an alert at the cap. The iteration cap and the circuit breaker are the stops that act.
State files live in `~/wo/state/loops/<job>.log` (one line per tick: time, result, count).
| Job | Iteration cap | Budget cap (recorded only) | Circuit breaker | Stop signal | State lives in |
|---|---|---|---|---|---|
| Build check | 48 ticks per day | 20 helper spawns per day | 3 empty/errored ticks | every row of plan-v2.0.md is Done on project 3, or a stop from the Head | `~/wo/state/loops/build.log` |
| Team nudge | 1 round per 30 min inside an 8-hour window = at most 16 rounds per day (not 48) | 1 message per lead per round | 3 rounds with no lead reply: report once | a stop from the Head, or no open plan row for any lead | `~/wo/state/loops/nudge.log` |
| QA watch | 24 ticks per day | 10 helper spawns per day | 3 errored ticks | no open PR in QA, or a stop from the Head | `~/wo/state/loops/qa.log` |
| Half-hour report | 48 per day | 3 helpers per report | 3 errored ticks | the report is paused by the Head or by the human | `~/wo/state/loops/report.log` |
| Retro | 1 per morning | 15 helpers | 1 errored run: report once, no retry loop (deliberately 1, not the default 3: a retro that failed is read by a person, not retried) | the retro file is written | `~/wo/state/loops/retro.log` |

## Loop types
- /loop and /schedule are time-based; /goal is goal-based ("until the goal is met or a number of turns you define").
- Builders get a goal with a checkable end where supported. Checked on one builder box: `claude --version` = 2.1.325 (Claude Code); /goal not tried there. NOT CHECKED: the other boxes.
- NOT CHECKED: the actual current caps of the five jobs; the numbers above are proposals, not measured.
