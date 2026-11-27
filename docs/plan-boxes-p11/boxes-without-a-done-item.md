# Plan boxes without a done item (P1, P3, P6, P11), 27-11-2026

A done item needs a command that a checker can run on main. These boxes have none, each for one reason. Source: docs/implementation-plan.md; each reason was read in the box text and in the code on main.

## Needs PR 8 (held until cutover)
The code the box describes is in PR 8, which stays held until cutover. On main, `importer.py` still has the old-stage mapping and writes MIGRATED events, and `cutover.py` does not exist. An item is written when PR 8 is on main.
- P11-01 importer: TICKET_CREATED only, no old-stage mapping, legacy code deleted.
- P11-03 every Active Sprint item starts at 0 Backlog.
- P11-06 Done 1: the live import gives the same row count as the Active Sprint list. It also needs the real list and the real ledger; the shadow import skips rows by design, so its count cannot equal the list.

## Live steps (no command from files)
- P11-04 switch; P11-05 old NATS ledger read-only; P11-08 Done 3, the cutover is signed. These are the live steps B1 to B7 of docs/p11-cutover/steps.md.

## Not testable
- P1-01, P3-01, P5-01, P6-01: reuse lists and notes on work in progress ("run their tests first").
- P1-10: a decision (the gateway keeps NATS or reads the SQLite outbox directly), for the head of delivery and the product owner.
- P1-12: a promise that the live gateway is not changed until P11.
- P6-06: by-eye by a fresh agent with screenshots at 1400 and 900.
