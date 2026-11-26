-- P1 (Bifrost 2.0, design "The ledger"): the one append-only event ledger, written by Dum-E alone. 0001 to 0007 are not edited; their tables serve the 8-gate door until P2 drops it.
-- New here: event_log (the ledger), ticket_state (the state computed from it), inbox (raw GitHub events waiting for a replay), watch_state (which queue alert was told).
-- The outbox (engine orders waiting for Dum-E) and rejected (everything refused, never silent) are the tables of 0002.
-- Stages: 0 Backlog, 1 Ready for Build, 2 Build, 3 QA, 4 Ready to Merge, 5 Merged, 6 Released, 7 Reverted after release (the end state the design leaves without a number).

CREATE TABLE event_log (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,              -- the order the events were written in, all tickets
  ticket            TEXT    NOT NULL CHECK (length(trim(ticket)) > 0),
  seq               INTEGER NOT NULL CHECK (seq >= 1),              -- the ticket's own sequence number (compare-and-append)
  event_id          TEXT    NOT NULL UNIQUE,                        -- source + ':' + source id: seeing an event twice changes nothing
  source            TEXT    NOT NULL,
  source_id         TEXT    NOT NULL,
  kind              TEXT    NOT NULL,                               -- the event name
  body              TEXT    NOT NULL CHECK (json_valid(body)),      -- the event as it came
  stage             INTEGER CHECK (stage IS NULL OR stage BETWEEN 0 AND 7),
  head              TEXT,                                           -- head sha, when there is a PR
  actor             TEXT    NOT NULL,                               -- the login, never typed
  role              TEXT    NOT NULL,
  ts                INTEGER NOT NULL,                               -- whole seconds, given by the writer
  time_dubai        TEXT    NOT NULL,                               -- the same time as Dubai reads it, made from ts
  result            TEXT    CHECK (result IS NULL OR result IN ('pass', 'fail', 'not checked')),
  evidence          TEXT,                                           -- command, log line or link
  outside_pipeline  INTEGER NOT NULL DEFAULT 0 CHECK (outside_pipeline IN (0, 1)),
  run_id            TEXT,                                           -- check results: the run and when it finished (the newest per head wins)
  finished_ts       INTEGER,
  content_sha       TEXT    NOT NULL,                               -- of the envelope without its number: the same id with other content is refused
  writer            TEXT    NOT NULL CHECK (writer = 'Dum-E'),      -- IR-2: one writer
  UNIQUE (ticket, seq),
  CHECK (event_id = source || ':' || source_id)
);

CREATE TRIGGER event_log_no_update BEFORE UPDATE ON event_log
BEGIN SELECT RAISE(ABORT, 'event_log is append-only: UPDATE refused'); END;

CREATE TRIGGER event_log_no_delete BEFORE DELETE ON event_log
BEGIN SELECT RAISE(ABORT, 'event_log is append-only: DELETE refused'); END;

-- REPLACE deletes the row it collides with WITHOUT firing the delete trigger: a row that would collide is refused before that can happen.
CREATE TRIGGER event_log_no_overwrite BEFORE INSERT ON event_log
WHEN EXISTS (SELECT 1 FROM event_log WHERE id = NEW.id OR event_id = NEW.event_id OR (ticket = NEW.ticket AND seq = NEW.seq))
BEGIN SELECT RAISE(ABORT, 'event_log is append-only: an event that is there cannot be written again'); END;

-- Compare-and-append at the database too: a ticket's numbers are 1, 2, 3 with no gap and no step back.
CREATE TRIGGER event_log_next_seq BEFORE INSERT ON event_log
WHEN NEW.seq <> (SELECT COALESCE(MAX(seq), 0) + 1 FROM event_log WHERE ticket = NEW.ticket)
BEGIN SELECT RAISE(ABORT, 'event_log: the sequence number is not the next one of the ticket'); END;

CREATE TABLE ticket_state (
  ticket      TEXT    PRIMARY KEY,
  seq         INTEGER NOT NULL CHECK (seq >= 1),                    -- the number of the ticket's last event
  stage       INTEGER NOT NULL CHECK (stage BETWEEN 0 AND 7),
  sub_state   TEXT,                                                 -- Rework (stage 4), done-check failed (stage 6)
  work_state  TEXT    NOT NULL CHECK (work_state IN ('active', 'hold', 'escalated')),
  state       TEXT    NOT NULL CHECK (json_valid(state)),
  since       INTEGER NOT NULL                                      -- when the ticket came to this stage
);

CREATE TABLE inbox (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,                   -- the order the events came in
  event_id     TEXT    NOT NULL UNIQUE,
  payload      TEXT    NOT NULL CHECK (json_valid(payload)),
  status       TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'rejected')),
  note         TEXT,
  received_ts  INTEGER NOT NULL,
  updated_ts   INTEGER NOT NULL
);
CREATE INDEX inbox_status ON inbox (status, id);

CREATE TABLE watch_state (
  queue    TEXT    PRIMARY KEY CHECK (queue IN ('inbox', 'outbox')),
  told_ts  INTEGER NOT NULL                                         -- the alert for this queue is out since then
);
