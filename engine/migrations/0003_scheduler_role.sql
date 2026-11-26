-- Item 1.7 follow-up (asked by Hawkeye, 24-11): a Scheduler role, the clock's own signer. 0001 and 0002 are not edited.
-- The 0002 trigger names the five roles in its WHEN clause; it is replaced by one that also allows Scheduler.
DROP TRIGGER IF EXISTS events_signer_is_a_role;
CREATE TRIGGER events_signer_is_a_role BEFORE INSERT ON events
WHEN NEW.signed_by NOT IN ('FDE', 'Product Manager', 'Head', 'Human', 'CI', 'Scheduler')
BEGIN SELECT RAISE(ABORT, 'events: signed_by must be a role (FDE, Product Manager, Head, Human, CI, Scheduler), never a name'); END;
