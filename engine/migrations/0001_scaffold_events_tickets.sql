-- PROVISIONAL scaffold written by the FDE (Hawkeye) only so that Phase 1 items 1.4 (append-only) and 1.5 (rebuild test)
-- have something to run against. The real schema is item 1.2 (AI lead, one migration file with events, tickets, rejected,
-- outbox, rulesets, pins, gh_facts). When that file exists it replaces this one: the tests load every migrations/*.sql in
-- name order and use the tables `events` and `tickets` with the columns named below (the columns of the design, section 6
-- of bifrost-ledger-rewrite-plan-23-11.md: events = seq, ticket, event JSON, signed_by, order, ts, ruleset versions,
-- from_state, to_state; tickets = ticket, snapshot JSON, derived stage, flags, state_since, version).
-- Nothing here touches a live system.

CREATE TABLE events (
  seq          INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket       TEXT    NOT NULL,
  event        TEXT    NOT NULL CHECK (json_valid(event)),
  signed_by    TEXT    NOT NULL,
  order_ref    TEXT    NOT NULL,          -- the plan calls this field `order`; ORDER is an SQL keyword, so the column is order_ref
  ts           INTEGER NOT NULL,          -- seconds, supplied by the writer (the scheduler is the only clock; the database never reads one)
  rulesets     TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(rulesets)),
  from_state   TEXT,
  to_state     TEXT
);
CREATE INDEX events_ticket ON events (ticket, seq);
-- 4.3 idempotency (FDE): one order per ticket, so a retry of the same order can never become a second event.
CREATE UNIQUE INDEX events_order ON events (ticket, order_ref);

-- 1.4: the log is append-only at the database level.
CREATE TRIGGER events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only: UPDATE refused'); END;

CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events is append-only: DELETE refused'); END;

-- INSERT OR REPLACE / REPLACE INTO delete the old row WITHOUT firing the delete trigger (unless recursive_triggers is on),
-- so a second insert with a seq that already exists is refused here, before the replace can happen.
CREATE TRIGGER events_no_overwrite BEFORE INSERT ON events
WHEN NEW.seq IS NOT NULL AND EXISTS (SELECT 1 FROM events WHERE seq = NEW.seq)
BEGIN SELECT RAISE(ABORT, 'events is append-only: an existing seq cannot be written again'); END;

CREATE TABLE tickets (
  ticket       TEXT    PRIMARY KEY,
  snapshot     TEXT    NOT NULL CHECK (json_valid(snapshot)),
  stage        INTEGER NOT NULL,
  flags        TEXT    NOT NULL CHECK (json_valid(flags)),
  state_since  INTEGER NOT NULL,
  version      INTEGER NOT NULL
);
