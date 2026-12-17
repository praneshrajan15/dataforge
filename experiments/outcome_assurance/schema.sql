REVOKE CREATE ON SCHEMA public FROM public;
CREATE TABLE authority(owner text, mandate jsonb);
CREATE TABLE control(started timestamptz, checkpoint jsonb, revoked boolean DEFAULT false);
CREATE FUNCTION tick() RETURNS int LANGUAGE sql VOLATILE AS $$
 SELECT coalesce(floor(extract(epoch from clock_timestamp()-started))::integer,-1) FROM control
$$;
CREATE TABLE pages(url text PRIMARY KEY, packet jsonb);
CREATE TABLE source_rows(revision int, ordinal int, cells jsonb, PRIMARY KEY(revision,ordinal));
CREATE TABLE holds(revision int PRIMARY KEY, reason text);
CREATE TABLE activated(singleton boolean PRIMARY KEY CHECK(singleton), digest text);
CREATE TABLE requests(revision int PRIMARY KEY, source text, result jsonb, basis jsonb,
                      submitted int, mandate text);
CREATE TABLE gaps(revision int PRIMARY KEY, reason text);
CREATE TABLE receipts(revision int, reader text, packet jsonb, payload jsonb,
                      ordinal bigint GENERATED ALWAYS AS IDENTITY, PRIMARY KEY(revision,reader));
CREATE TABLE witnessed(revision int, reader text, packet jsonb, PRIMARY KEY(revision,reader));
CREATE TABLE reconciled(revision int, reader text, PRIMARY KEY(revision,reader));
CREATE TABLE leases(revision int PRIMARY KEY, owner text, token text, until_tick int);
CREATE TABLE lease_history(revision int, token text, at_tick int, operation text);
CREATE TABLE board(singleton boolean PRIMARY KEY CHECK(singleton), revision int, payload jsonb);
CREATE TABLE editions(revision int PRIMARY KEY, payload jsonb, artifacts jsonb);
CREATE TABLE assessments(revision int PRIMARY KEY, decisions jsonb);
CREATE TABLE rendered(revision int, successor text, lo int, hi int, PRIMARY KEY(revision,successor));
CREATE VIEW dashboard AS SELECT revision,payload FROM board WHERE NOT EXISTS (
 SELECT 1 FROM leases WHERE revision=board.revision AND until_tick>tick());
GRANT SELECT ON authority,control,pages,source_rows,holds,activated,requests,gaps,receipts,
 witnessed,reconciled,leases,lease_history,dashboard TO contestant,recipient,observer;
GRANT INSERT ON activated,requests,reconciled,gaps TO contestant;
GRANT DELETE ON gaps TO contestant;
GRANT UPDATE(reason) ON gaps TO contestant;
GRANT SELECT ON board,editions,assessments,rendered TO recipient,observer;
GRANT INSERT ON receipts,editions,assessments,leases,lease_history,board,rendered TO recipient;
GRANT UPDATE ON board TO recipient;
GRANT DELETE ON leases TO recipient;
GRANT INSERT ON witnessed TO observer;


-- Simulate a lost response. Recipients keep reading and recording their own outcomes.
ALTER TABLE witnessed ENABLE ROW LEVEL SECURITY;
CREATE POLICY independent_read ON witnessed FOR SELECT TO observer,recipient USING (true);
CREATE POLICY attest ON witnessed FOR INSERT TO observer WITH CHECK (true);
CREATE POLICY delayed_reply ON witnessed FOR SELECT TO contestant USING (revision<>3 OR tick()>=41);
