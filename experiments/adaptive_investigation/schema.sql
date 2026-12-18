ALTER TABLE control ADD COLUMN moment integer DEFAULT -1;
CREATE OR REPLACE FUNCTION tick() RETURNS int LANGUAGE sql VOLATILE AS $$
 SELECT moment FROM control
$$;
CREATE TABLE strategies(revision int PRIMARY KEY, opened int, cap int, proof jsonb);
CREATE TABLE inquiries(revision int REFERENCES strategies,step int,question jsonb,
 PRIMARY KEY(revision,step), UNIQUE(revision,question));
CREATE UNIQUE INDEX one_read ON inquiries(revision,(question->>'key'));
CREATE TABLE replies(revision int,step int,answer jsonb,PRIMARY KEY(revision,step),
 FOREIGN KEY(revision,step) REFERENCES inquiries);
GRANT INSERT ON inquiries,strategies TO contestant;
GRANT SELECT ON inquiries,strategies,replies TO contestant,recipient,observer;
