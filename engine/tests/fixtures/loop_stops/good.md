# Loop stop conditions (fixture: the proposed values of 28-11, a copy for the checker's tests, not the rules file)
## Rule
Every recurring job states five things: iteration cap, budget cap, circuit breaker, stop signal, where its state lives. A job missing one does not start.
## The five current jobs
Job | Iteration cap | Budget cap | Circuit breaker | Stop signal | State
--- | --- | --- | --- | --- | ---
Build check | 48 ticks/day | 20 helper spawns/day | 3 empty/errored ticks | build row at 100 or a stop from the Head | comms build status file
Team nudge | 1 round per 30 min, 16/day | 1 message per lead per round | 3 rounds with no lead reply: report once | a stop from the Head or plan rows done | comms nudge log
QA watch | 24 ticks/day | 10 helper spawns/day | 3 errored ticks | no open PR in QA or a stop from the Head | comms QA log
Half-hour report | 48/day | 3 helpers per report | 3 errored ticks | report paused by the Head or the human | reporting folder
Retro | 1 per morning | 15 helpers | 1 errored run: report once, no retry loop | retro file written | retro folder
## Loop types
/loop and /schedule are time-based; /goal is goal-based.
