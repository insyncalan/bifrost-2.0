-- 25-11, D4 (ruled): there is no id 8, at the entry AND in SQL. 0001 to 0006 are not edited. Rows already written keep what they hold (an old file reads as it did); nothing new may hold another id.
-- ledger.rebuild makes the tickets table again and puts these triggers back.
CREATE TRIGGER tickets_stage_insert BEFORE INSERT ON tickets
WHEN typeof(NEW.stage) <> 'integer' OR NEW.stage NOT BETWEEN 0 AND 7
BEGIN SELECT RAISE(ABORT, 'a stage is a whole number 0 to 7'); END;

CREATE TRIGGER tickets_stage_update BEFORE UPDATE OF stage ON tickets
WHEN typeof(NEW.stage) <> 'integer' OR NEW.stage NOT BETWEEN 0 AND 7
BEGIN SELECT RAISE(ABORT, 'a stage is a whole number 0 to 7'); END;

CREATE TRIGGER events_states BEFORE INSERT ON events
WHEN (NEW.from_state IS NOT NULL AND NEW.from_state NOT IN ('S0','S1','S2','S3','S4','S5','S6','S7')) OR (NEW.to_state IS NOT NULL AND NEW.to_state NOT IN ('S0','S1','S2','S3','S4','S5','S6','S7'))
BEGIN SELECT RAISE(ABORT, 'a state is S0 to S7'); END;
