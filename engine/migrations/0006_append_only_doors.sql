-- 25-11: the append-only doors that were still open. 0001 to 0005 are not edited. REPLACE deletes the row it collides with WITHOUT firing the delete trigger (unless recursive_triggers is on):
-- 0001 closes it for an existing seq; here for the other unique key of events (ticket, order_ref), whatever the seq, and for the id of rejected. UPDATE OR REPLACE is refused by the update triggers.
CREATE TRIGGER events_no_overwrite_by_order BEFORE INSERT ON events
WHEN EXISTS (SELECT 1 FROM events WHERE ticket = NEW.ticket AND order_ref = NEW.order_ref)
BEGIN SELECT RAISE(ABORT, 'events is append-only: an existing order of a ticket cannot be written again'); END;

CREATE TRIGGER rejected_no_overwrite BEFORE INSERT ON rejected
WHEN NEW.id IS NOT NULL AND EXISTS (SELECT 1 FROM rejected WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'rejected is append-only: an existing id cannot be written again'); END;

-- A BEFORE INSERT trigger sees -1 for a number the database is to choose: a row written at -1 would make both overwrite checks refuse every later row.
CREATE TRIGGER events_seq_from_one AFTER INSERT ON events
WHEN NEW.seq < 1
BEGIN SELECT RAISE(ABORT, 'events: seq starts at 1'); END;

CREATE TRIGGER rejected_id_from_one AFTER INSERT ON rejected
WHEN NEW.id < 1
BEGIN SELECT RAISE(ABORT, 'rejected: id starts at 1'); END;
