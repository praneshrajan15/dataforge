-- Private temporary cluster supplied by the runner. One schema per replay.
CREATE TABLE revisions (
    id text, rev integer, active boolean NOT NULL, minute integer NOT NULL,
    PRIMARY KEY(id, rev)
);
CREATE TABLE assignment (id text PRIMARY KEY, person text NOT NULL);
CREATE TABLE head (id text PRIMARY KEY, rev integer, ticket integer NOT NULL DEFAULT 0,
    delay integer NOT NULL DEFAULT 0,
    FOREIGN KEY(id,rev) REFERENCES revisions);
CREATE TABLE booking_slot (
    id text PRIMARY KEY, span int4range NOT NULL,
    EXCLUDE USING gist (span WITH &&)
);
CREATE TABLE staff (id text PRIMARY KEY, rev integer, active boolean, minute integer, person text);
CREATE TABLE jobs (id text, rev integer, eligible boolean, PRIMARY KEY(id,rev));
CREATE TABLE attempts (id text, rev integer, audience text, purpose text, body text NOT NULL,
    state text, PRIMARY KEY(id,rev,audience,purpose));
CREATE TABLE edits (seq bigint GENERATED ALWAYS AS IDENTITY, item jsonb);
CREATE VIEW source_schedule AS
    SELECT h.id,h.rev,r.active,r.minute,a.person
    FROM head h JOIN revisions r USING(id,rev) JOIN assignment a USING(id);
CREATE VIEW staff_schedule AS SELECT id,rev,active,minute,person FROM staff;
INSERT INTO revisions VALUES ('x',7,true,720),('y',1,true,900);
INSERT INTO head(id,rev) VALUES ('x',7),('y',1);
INSERT INTO assignment VALUES ('x','s1'),('y','s2');
INSERT INTO booking_slot VALUES ('x','[720,750)'),('y','[900,930)');
INSERT INTO staff SELECT * FROM source_schedule;
INSERT INTO jobs VALUES ('x',7,true),('y',1,true);
CREATE FUNCTION trace_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO edits(item) VALUES (jsonb_build_array(NEW.id,NEW.rev,NEW.active,NEW.minute,NEW.person));
    RETURN NEW;
END $$;
CREATE TRIGGER record_change AFTER INSERT OR UPDATE ON staff
    FOR EACH ROW EXECUTE FUNCTION trace_edit();
GRANT SELECT ON staff_schedule,source_schedule TO staff_reader;
GRANT SELECT ON revisions,head,assignment,jobs,source_schedule,staff,attempts,booking_slot TO scheduler;
GRANT UPDATE ON head,staff,jobs,attempts,assignment TO scheduler;
GRANT INSERT ON revisions,jobs,attempts,edits TO scheduler;
GRANT INSERT,DELETE ON booking_slot TO scheduler;
