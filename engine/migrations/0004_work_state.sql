-- Plan item 1.11 (Human ruling 24-11 ~19:30, ledger plan section 6a): the work-state columns beside the stage. 0001 to 0003 are not edited.
-- `stage` stays its own derived column: no rule here reads it. Defaults let the 0001 INSERT, an existing database and the rebuild keep working.
-- The rules are CHECK constraints, not triggers: the rebuild drops the table and a trigger on it would be lost (see 0002).
ALTER TABLE tickets ADD COLUMN work_state TEXT NOT NULL DEFAULT 'queued'
  CHECK (work_state IN ('queued', 'active', 'waiting_on', 'hold', 'stalled', 'done_pending_check'));
ALTER TABLE tickets ADD COLUMN work_state_since INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tickets ADD COLUMN evidence_at INTEGER;                       -- time of the last push, PR or build line on this visit to the stage
ALTER TABLE tickets ADD COLUMN hold_by TEXT CHECK (hold_by IS NULL OR hold_by IN ('Head', 'Human'));   -- a role, never a name; NULL for a hold from the old HOLD event or the import
ALTER TABLE tickets ADD COLUMN hold_why TEXT;
ALTER TABLE tickets ADD COLUMN hold_release_condition TEXT;
ALTER TABLE tickets ADD COLUMN hold_since INTEGER CHECK ((work_state = 'hold') = (hold_since IS NOT NULL));
ALTER TABLE tickets ADD COLUMN waiting_on_target TEXT;
ALTER TABLE tickets ADD COLUMN waiting_on_since INTEGER;
ALTER TABLE tickets ADD COLUMN waiting_on_set_by TEXT CHECK (work_state <> 'waiting_on' OR (waiting_on_target IS NOT NULL AND waiting_on_since IS NOT NULL AND waiting_on_set_by IS NOT NULL));
