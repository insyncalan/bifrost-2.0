-- Items 1.2 and 1.3 (AI lead). Adds to the scaffold of 0001 (events and tickets stay as the FDE wrote them; the tests load every file in name order).
-- Offline scratch build: nothing here touches a live system. The database is SQLite (Human 24-11); the engine is still called "the Ledger".

-- 1.3: the row fields the design needs. Columns have defaults, so the scaffold's INSERT and the rebuild keep working.
-- Triggers on `tickets` would be lost when the rebuild drops the table, so the rules are CHECK constraints (they live in the table definition).
ALTER TABLE tickets ADD COLUMN partial INTEGER NOT NULL DEFAULT 0 CHECK (partial IN (0, 1));
ALTER TABLE tickets ADD COLUMN part_x INTEGER CHECK (part_x IS NULL OR part_x >= 1);
ALTER TABLE tickets ADD COLUMN part_y INTEGER CHECK (part_y IS NULL OR (part_x IS NOT NULL AND part_x <= part_y));
ALTER TABLE tickets ADD COLUMN follow_up_id TEXT;
ALTER TABLE tickets ADD COLUMN points_version TEXT;
ALTER TABLE tickets ADD COLUMN ticket_hash TEXT;
ALTER TABLE tickets ADD COLUMN blocked_by TEXT;
ALTER TABLE tickets ADD COLUMN merged_in_pr TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(merged_in_pr));              -- per point: {"AP1": "2194"}
ALTER TABLE tickets ADD COLUMN acceptance_verified_sha TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(acceptance_verified_sha));  -- per point: {"AP1": "<head sha>"}

-- 1.6 / 1.7 at the database door: a writer that is not a role, or an event with no order, is refused even if the code is bypassed.
CREATE TRIGGER events_signer_is_a_role BEFORE INSERT ON events
WHEN NEW.signed_by NOT IN ('FDE', 'Product Manager', 'Head', 'Human', 'CI')
BEGIN SELECT RAISE(ABORT, 'events: signed_by must be a role (FDE, Product Manager, Head, Human, CI), never a name'); END;

CREATE TRIGGER events_order_is_present BEFORE INSERT ON events
WHEN NEW.order_ref IS NULL OR length(trim(NEW.order_ref)) = 0
BEGIN SELECT RAISE(ABORT, 'events: order_ref is required (no order, no write)'); END;

-- Everything that was refused, kept (never silent). Append-only like events.
CREATE TABLE rejected (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  ts         INTEGER NOT NULL,
  ticket     TEXT,
  signed_by  TEXT,
  reason     TEXT    NOT NULL,
  payload    TEXT    NOT NULL CHECK (json_valid(payload))
);
CREATE TRIGGER rejected_no_update BEFORE UPDATE ON rejected BEGIN SELECT RAISE(ABORT, 'rejected is append-only: UPDATE refused'); END;
CREATE TRIGGER rejected_no_delete BEFORE DELETE ON rejected BEGIN SELECT RAISE(ABORT, 'rejected is append-only: DELETE refused'); END;

-- Writes to GitHub and messages that must go out, drained later by Dum-E (item 5.3, not built here). Same key twice = same op.
CREATE TABLE outbox (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket      TEXT    NOT NULL,
  kind        TEXT    NOT NULL,
  payload     TEXT    NOT NULL CHECK (json_valid(payload)),
  idem_key    TEXT    NOT NULL UNIQUE,
  status      TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
  attempts    INTEGER NOT NULL DEFAULT 0,
  created_ts  INTEGER NOT NULL,
  updated_ts  INTEGER NOT NULL
);
CREATE INDEX outbox_status ON outbox (status, id);

-- One row per ruleset version: what was approved, by whom, with its hash. The body is the JSON file in rulesets/.
CREATE TABLE rulesets (
  gate         TEXT    NOT NULL,
  version      INTEGER NOT NULL CHECK (version >= 1),
  hash         TEXT    NOT NULL,
  body         TEXT    NOT NULL CHECK (json_valid(body)),
  approved_by  TEXT    NOT NULL CHECK (approved_by IN ('Human')),   -- the Human approves rulesets (design principle: rulesets per gate)
  approved_ts  INTEGER NOT NULL,
  PRIMARY KEY (gate, version)
);

-- A pin is state: owner, reason, expiry. It shows on every report.
CREATE TABLE pins (
  ticket      TEXT    PRIMARY KEY,
  owner_role  TEXT    NOT NULL CHECK (owner_role IN ('FDE', 'Product Manager', 'Head', 'Human', 'CI')),
  reason      TEXT    NOT NULL CHECK (length(trim(reason)) > 0),
  expires_ts  INTEGER NOT NULL,
  created_ts  INTEGER NOT NULL
);

-- What GitHub (and CI) said, with the time it was seen. A failed look is stored as 'not checked' with no value, never as "no change".
CREATE TABLE gh_facts (
  fact_key     TEXT    NOT NULL,                   -- e.g. 'pr/2194/head', 'pr/2194/check/Tests passed'
  value        TEXT,
  observed_ts  INTEGER NOT NULL,
  status       TEXT    NOT NULL CHECK (status IN ('observed', 'not checked')),
  CHECK (status = 'not checked' OR value IS NOT NULL),
  CHECK (status = 'observed' OR value IS NULL),
  PRIMARY KEY (fact_key, observed_ts)
);
