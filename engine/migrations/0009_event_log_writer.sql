-- Row 2041: event_log.writer holds the writer that proved itself (roles.WRITER_ROLES keys, plus the source roles of Dum-E), not only 'Dum-E'. 0008 is not edited; the table is rebuilt with the wider CHECK.
-- Every row keeps its id and its data; the four triggers are dropped with the old table and made again. The migration runs in one transaction (db.migrate) and is recorded in schema_migrations, so it runs once.
-- The triggers are dropped first: the copy inserts rows with their old ids and numbers into an empty table, where the checks of the triggers would read the half-filled table.
DROP TRIGGER event_log_no_update;
DROP TRIGGER event_log_no_delete;
DROP TRIGGER event_log_no_overwrite;
DROP TRIGGER event_log_next_seq;

CREATE TABLE event_log_new (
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
  writer            TEXT    NOT NULL CHECK (writer IN ('Dum-E', 'Engine', 'CI', 'Mergify', 'GitHub', 'Sweep', 'Alan', 'Jarvis', 'Wanda', 'Builder', 'Reader', 'Merge specialist')),      -- row 2041: the writer that proved itself
  UNIQUE (ticket, seq),
  CHECK (event_id = source || ':' || source_id)
);

INSERT INTO event_log_new (id, ticket, seq, event_id, source, source_id, kind, body, stage, head, actor, role, ts, time_dubai, result, evidence, outside_pipeline, run_id, finished_ts, content_sha, writer) SELECT id, ticket, seq, event_id, source, source_id, kind, body, stage, head, actor, role, ts, time_dubai, result, evidence, outside_pipeline, run_id, finished_ts, content_sha, writer FROM event_log ORDER BY id;
DROP TABLE event_log;
ALTER TABLE event_log_new RENAME TO event_log;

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
