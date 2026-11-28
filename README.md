# Bifrost 2.0

Ticket-to-release pipeline for the clark team: state engine, ledger (single source of truth) and Dum-E (the only gateway to the ledger and GitHub). Formerly designed as "Bifrost Lite" (26-11-2026); the earlier engine is in ../Bifrost Archive and ../.archive/.

- Design: docs/Bifrost 2.0 Framework Design.md
- Implementation plan: docs/implementation-plan.md
- Reuse map of the old engine: docs/reuse-map.md; every copied file and its origin: docs/copied-files.tsv

## Layout

| Path | What |
|---|---|
| `docs/` | design, plan, reuse map, earlier proposal and reviews |
| `engine/bifrost/` | Python store and engine adapter (SQLite, standard library): db, envelope, roles, replay, ledger, rulesets, scheduler, lint, cli, importer, readapi |
| `engine/migrations/` | SQL migrations, applied in name order (append-only triggers) |
| `engine/xstate/` | XState v5.33.4 machine, generator, worker, route test, diagram; `npm ci --ignore-scripts` installs it (node_modules not committed) |
| `engine/rulesets/` | the old 8 gate files: baseline only, replaced by `rules/` in P2/P3 |
| `engine/diagrams/` | generated stage diagrams |
| `engine/tests/` | unittest suite of the copied engine (`python3 engine/run_tests.py`) |
| `engine/tower/` | copies of the tower's Dum-E, done_check, ticket_lint, daily_cut and view tools (+ Dum-E tests); reference for P1, P8, P9, P10 |
| `engine/release/` | `check_release_assets.py` and its test, from clark origin/main |
| `rules/` | (P2/P3) `transitions.json` and `sweep.json`: the one rules file and the transition list |

## Run

    cd engine/xstate && npm ci --ignore-scripts --no-audit --no-fund
    cd engine && python3 run_tests.py

## Test baseline (26-11-2026, macOS, Python 3.14.8, node 26.8.2, xstate 5.33.4)

The builder runs the full engine suite once before the PR; otherwise it runs in Bifrost CI. Agents run only named modules via loadgate -p 70; no other hand-runs of the full suite.

`python3 engine/run_tests.py`: 3045 ran, 3000 ok, 2 expected failures, 17 skipped, 26 not passing:
- 15 `test_smoke_14`: smoke.sh and the old CHECKLIST.md/STATE.md (not copied; fixed in P0);
- 2 asserts that `archive/rulesets-24-11/DERIVED_5.json` exists (`test_fold_stage5_24_11`, `test_rulesets_1_9_2`; archive not copied);
- 9 macOS file-system limits (non-UTF-8 and over-long file names, link loops): `test_lang_x2_one_source_26_11e` (6), `test_cli_importer_25_11`, `test_reader_0743_25_11`, and `test_9_4_26_11` (its nested sample includes the importer case). Not checked on Linux here.

`engine/release/test_release_assets.py`: 52 ran OK in a clean export of clark origin/main 31104fa5c; NOT RUN inside this repo (needs the `clark` package).
`engine/tower/tests/` (26 files): NOT RUN (need the tower's `~/wo` modules, NATS and its state folder).

## Mac: Node 24.22.1

Before engine runs on a Mac: `source bifrost-env.sh` (puts `~/.local/opt/node-v<.nvmrc version>/bin` first in PATH for that shell only; prints the node version and path, or one line and returns 1 if it is missing or the version differs from `.nvmrc`).

Install: download the tarball from nodejs.org, verify it against `SHASUMS256.txt`, unpack it to `~/.local/opt` (giving `~/.local/opt/node-v24.22.1`). It sits beside, and does not replace, any other node.
