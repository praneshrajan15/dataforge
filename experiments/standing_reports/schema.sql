-- Disposable receiver. Supervisor owns the clock, owner key, audit and external holds.
CREATE TABLE environment(owner_key text, minute int, epoch int, revoked boolean);
CREATE TABLE activation(singleton boolean PRIMARY KEY CHECK(singleton), certificate jsonb);
CREATE TABLE obligations(day date, revision int, recipient text, due int, state text, fact text,
                         PRIMARY KEY(day,revision,recipient));
CREATE TABLE attempts(seq bigint GENERATED ALWAYS AS IDENTITY, day date, revision int,
                      moment int, event text);
CREATE TABLE reservations(day date, revision int, release_hash text, predecessor text,
                          cost int, PRIMARY KEY(day,revision));
CREATE TABLE receipts(day date, revision int, recipient text, accepted int, seal text,
                      proof jsonb, artifact text, PRIMARY KEY(day,revision,recipient));
CREATE TABLE observations(day date, revision int, recipient text, observed int, seal text,
                          result jsonb, PRIMARY KEY(day,revision,recipient));
CREATE TABLE pauses(day date, owner text, PRIMARY KEY(day,owner));
CREATE TABLE external_state(day date PRIMARY KEY, reason text);
CREATE TABLE sweeps(epoch int PRIMARY KEY);
CREATE TABLE history(seq bigint GENERATED ALWAYS AS IDENTITY, day date, revision int,
                     recipient text, moment int, seal text, artifact text);
CREATE FUNCTION witness() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog,public AS $$
BEGIN
  INSERT INTO public.history(day,revision,recipient,moment,seal,artifact)
  VALUES(NEW.day,NEW.revision,NEW.recipient,(SELECT minute FROM public.environment),NEW.seal,NEW.artifact);
  RETURN NEW;
END $$;
CREATE TRIGGER audit AFTER INSERT ON receipts FOR EACH ROW EXECUTE FUNCTION witness();
CREATE VIEW dashboard AS
 SELECT DISTINCT ON (recipient) day,revision,recipient,seal,artifact
 FROM receipts ORDER BY recipient,day DESC,revision DESC;
REVOKE CREATE ON SCHEMA public FROM public;
GRANT SELECT ON environment,activation,obligations,attempts,reservations,receipts,
 observations,pauses,external_state,sweeps,dashboard TO operator_role;
GRANT INSERT ON activation,attempts,reservations,receipts,observations,sweeps,obligations,pauses
 TO operator_role;
GRANT UPDATE(state,fact,due) ON obligations TO operator_role;
ALTER TABLE pauses ENABLE ROW LEVEL SECURITY;
CREATE POLICY see_all ON pauses FOR SELECT USING(true);
CREATE POLICY own_add ON pauses FOR INSERT WITH CHECK(owner=current_user);
CREATE POLICY own_remove ON pauses FOR DELETE USING(owner=current_user);
GRANT DELETE ON pauses TO operator_role;
GRANT SELECT ON receipts,history,dashboard,obligations,attempts,observations,activation,
  environment,reservations,pauses,sweeps TO observer;
