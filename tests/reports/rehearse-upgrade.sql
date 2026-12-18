-- Use the dedicated, disposable PostgreSQL database in the report workflow.
\set ON_ERROR_STOP on
DO $test$
BEGIN
    IF current_database() <> 'report_upgrade' THEN
        RAISE EXCEPTION 'Use an empty disposable report_upgrade database';
    END IF;
END
$test$;

-- This fixture is services/reports/coordination.sql from d7b22df14d1a609614306695cb7f9369ab95edc3.
\ir coordination-before-follow.sql

SET ROLE report_import;
INSERT INTO report.imports(feed,edition,operation,digest) VALUES ('weekly','v1','seed','first');
INSERT INTO report.data VALUES ('weekly','v1','cases','2026-09-05',206000);
INSERT INTO report.head VALUES ('weekly','v1');
RESET ROLE;

SET ROLE report_control;
SELECT gen_random_uuid() AS tenant, gen_random_uuid() AS scope, gen_random_uuid() AS request \gset
INSERT INTO coordination.org(tenant) VALUES (:'tenant');
INSERT INTO coordination.binding(tenant,scope,runner,client,cadence,alias,revoked) VALUES
    (:'tenant',:'scope',gen_random_uuid(),gen_random_uuid(),60,'scheduled',false),
    (:'tenant',gen_random_uuid(),gen_random_uuid(),gen_random_uuid(),NULL,'former',true);
INSERT INTO coordination.task(tenant,scope,request,action,result,finished)
    VALUES (:'tenant',:'scope',:'request','reconcile','delivered',now());
INSERT INTO coordination.task(tenant,scope,request,action,lease,deadline,attempts)
    VALUES (:'tenant',:'scope',gen_random_uuid(),'verify',gen_random_uuid(),now() - interval '1 hour',2);
INSERT INTO coordination.event(tenant,actor,action,scope,request)
    VALUES (:'tenant',gen_random_uuid(),'delivered',:'scope',:'request');

-- Exclude only fields that the upgrade adds. Compare both directions, including duplicates.
CREATE TEMP VIEW legacy_rows AS
    SELECT 'org' AS kind, to_jsonb(o) AS payload FROM coordination.org o
    UNION ALL SELECT 'binding', to_jsonb(b) - 'automatic' FROM coordination.binding b
    UNION ALL SELECT 'task', to_jsonb(t) - 'progress' FROM coordination.task t
    UNION ALL SELECT 'event', to_jsonb(e) FROM coordination.event e;
CREATE TEMP TABLE before_upgrade AS SELECT * FROM legacy_rows;
RESET ROLE;

\ir ../../services/reports/upgrade-follow.sql

SET ROLE report_control;
DO $test$
DECLARE
    org_id uuid := (SELECT tenant FROM coordination.org);
    fresh uuid := gen_random_uuid();
BEGIN
    IF EXISTS (
        (SELECT * FROM before_upgrade EXCEPT ALL SELECT * FROM legacy_rows)
        UNION ALL
        (SELECT * FROM legacy_rows EXCEPT ALL SELECT * FROM before_upgrade)
    ) THEN
        RAISE EXCEPTION 'Upgrade lost or changed enrollment, pause, lease, history or audit data';
    END IF;
    IF EXISTS (SELECT FROM coordination.binding WHERE automatic IS DISTINCT FROM false)
        OR EXISTS (SELECT FROM coordination.task WHERE progress IS NOT NULL) THEN
        RAISE EXCEPTION 'Upgrade changed a standing permission or invented progress';
    END IF;
    IF has_column_privilege('coordination.binding','automatic','UPDATE')
        OR has_column_privilege('coordination.task','action','UPDATE') THEN
        RAISE EXCEPTION 'A service login could rewrite approval or queued intent';
    END IF;
    BEGIN
        INSERT INTO coordination.binding(tenant,scope,runner,client,alias,automatic)
            VALUES (org_id,fresh,gen_random_uuid(),gen_random_uuid(),'continuous',true);
        RAISE EXCEPTION 'Automatic processing accepted without cadence';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO coordination.binding(tenant,scope,runner,client,alias,cadence,automatic)
        VALUES (org_id,fresh,gen_random_uuid(),gen_random_uuid(),'continuous',60,true);
    BEGIN
        INSERT INTO coordination.task(tenant,scope,request,action)
            VALUES (org_id,fresh,gen_random_uuid(),'publish');
        RAISE EXCEPTION 'Unknown action accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO coordination.task(tenant,scope,request,action)
        VALUES (org_id,fresh,gen_random_uuid(),'follow');
    UPDATE coordination.task
        SET progress = '{"sequence":1,"remaining":4,"releases":2,"pending":false,"valid_until":null}',
            result = 'unchanged', finished = now()
        WHERE tenant = org_id AND scope = fresh AND action = 'follow';
    IF NOT EXISTS (SELECT FROM coordination.task WHERE scope = fresh AND progress->>'sequence' = '1') THEN
        RAISE EXCEPTION 'Restricted service could not persist progress';
    END IF;
END
$test$;
RESET ROLE;

-- Disable coordination in the disposable database, then use independent login sessions.
REVOKE USAGE ON SCHEMA coordination FROM report_control;
\connect - report_import
BEGIN;
INSERT INTO report.imports(feed,edition,operation,predecessor,digest)
    VALUES ('weekly','v2','normal_refresh','v1','second');
INSERT INTO report.data VALUES ('weekly','v2','cases','2026-09-05',207000);
UPDATE report.head SET edition = 'v2' WHERE feed = 'weekly' AND edition = 'v1';
COMMIT;
\connect - report_reader
DO $test$
BEGIN
    IF has_schema_privilege('report_control','coordination','USAGE')
        OR has_schema_privilege('coordination','USAGE')
        OR NOT EXISTS (
            SELECT FROM report.current WHERE feed = 'weekly' AND edition = 'v2'
                AND series = 'cases' AND period = '2026-09-05' AND value = 207000
        ) THEN
        RAISE EXCEPTION 'Ordinary subscriber refresh failed while coordination was disabled';
    END IF;
END
$test$;
