REVOKE CREATE ON SCHEMA public FROM public;
CREATE TABLE mandate(owner text, packet jsonb, pin text);
CREATE TABLE ticks(t int, revoked bool DEFAULT false, edit int DEFAULT 0);
CREATE TABLE publications(rev int PRIMARY KEY, packet jsonb, files jsonb);
CREATE TABLE inputs(rev int, part text, line int, cells jsonb, PRIMARY KEY(rev,part,line));
CREATE TABLE catalog(id text PRIMARY KEY, pointer jsonb);
CREATE TABLE answers(task text, seq int, packet jsonb, PRIMARY KEY(task,seq));
CREATE TABLE archive(task text PRIMARY KEY, ticket jsonb, proof jsonb, files jsonb);
CREATE TABLE reader(task text, metric text, possible jsonb, PRIMARY KEY(task,metric));
CREATE TABLE observed(task text PRIMARY KEY REFERENCES archive(task), ticket jsonb);
CREATE VIEW current_report AS
    SELECT DISTINCT ON (ticket->'body'->>'key') task,ticket FROM archive
    ORDER BY ticket->'body'->>'key',(ticket->'body'->>'rev')::int DESC;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO recipient, observer, broker;
GRANT UPDATE(pin) ON mandate TO recipient;
GRANT INSERT ON archive, reader TO recipient;
GRANT INSERT ON observed TO observer;
GRANT INSERT ON answers TO broker;
CREATE TABLE vault(task text, id text, reply text, PRIMARY KEY(task,id));
GRANT SELECT ON vault TO broker;
