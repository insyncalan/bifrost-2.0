-- Ruling 25-11 00:35 (Wanda, WO-M18754): the role 'wanda' (Specialist: Technical Architect and Tooling), the escalation target of stages 0 and 4. 0001 to 0004 are not edited.
-- The 0003 trigger names the six roles in its WHEN clause; it is replaced by one that also allows wanda. 'Wanda', the name, is still refused.
DROP TRIGGER IF EXISTS events_signer_is_a_role;
CREATE TRIGGER events_signer_is_a_role BEFORE INSERT ON events
WHEN NEW.signed_by NOT IN ('FDE', 'Product Manager', 'Head', 'Human', 'CI', 'Scheduler', 'wanda')
BEGIN SELECT RAISE(ABORT, 'events: signed_by must be a role (FDE, Product Manager, Head, Human, CI, Scheduler, wanda), never a name'); END;
