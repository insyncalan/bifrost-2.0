# Done-test runners (Jarvis, 26-11-2026)

One script per phase, running the done list of `docs/implementation-plan.md` on a PR head. They change no builder code.

    git fetch origin pull/<N>/head:pr<N>
    bash done-tests/p1.sh pr<N> [repo dir] [base ref, default origin/main]

Phases: `p0.sh`, `p1.sh`, `p4.sh`, `p9a.sh`, `p12.sh` (p12 runs on a clark checkout).

Output: one line per box, `PASS | FAIL | NOT CHECKED`, each with the head sha; `B0` is the tests-first proof (the PR's test files copied onto the base must fail there). Exit 0 all PASS, 1 any FAIL, 2 only NOT CHECKED, 3 runner could not start.

Limits (read before trusting a PASS):
- A test box picks tests by name keyword among the test files the PR adds or changes. The matched test names are printed: the reader checks they are the right ones. Override per box: `DT_KW_3="stale,seq" bash done-tests/p1.sh ...`.
- Boxes that need GitHub runs, other machines or a human are `NOT CHECKED` with the command to run. A runner never calls GitHub.
- P0 runs the suite only when this machine's Node equals the head's `.nvmrc`.
