-- Provision as a migration owner with an existing report_control login.
BEGIN;
CREATE SCHEMA coordination;
REVOKE ALL ON SCHEMA coordination FROM PUBLIC;
GRANT USAGE ON SCHEMA coordination TO report_control;
CREATE TABLE coordination.org (
    tenant uuid PRIMARY KEY,
    paused boolean NOT NULL DEFAULT true
);
CREATE TABLE coordination.binding (
    tenant uuid REFERENCES coordination.org,
    scope uuid NOT NULL,
    runner uuid NOT NULL,
    client uuid NOT NULL,
    cadence integer CHECK (cadence BETWEEN 60 AND 86400),
    automatic boolean NOT NULL DEFAULT false CHECK (NOT automatic OR cadence IS NOT NULL),
    alias text NOT NULL CHECK (alias ~ '^[a-z][a-z0-9_]{0,62}$'),
    revoked boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant,scope)
);
CREATE UNIQUE INDEX one_active_alias ON coordination.binding(tenant,alias) WHERE NOT revoked;
CREATE TABLE coordination.task (
    tenant uuid NOT NULL,
    scope uuid NOT NULL,
    request uuid NOT NULL,
    action text NOT NULL CHECK (action IN ('verify','reconcile','follow')),
    queued timestamptz NOT NULL DEFAULT clock_timestamp(),
    lease uuid,
    deadline timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    progress jsonb,
    result text CHECK (result IN ('shadow','delivered','recovered','replayed','unchanged','drift','unresolved','held','cancelled')),
    finished timestamptz,
    PRIMARY KEY (tenant,request),
    FOREIGN KEY (tenant,scope) REFERENCES coordination.binding,
    CHECK ((lease IS NULL) = (deadline IS NULL)),
    CHECK ((result IS NULL) = (finished IS NULL))
);
CREATE UNIQUE INDEX one_pending ON coordination.task(tenant,scope) WHERE result IS NULL;
CREATE INDEX latest_task ON coordination.task(tenant,scope,queued DESC);
CREATE TABLE coordination.event (
    tenant uuid NOT NULL REFERENCES coordination.org,
    actor uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    action text NOT NULL,
    scope uuid,
    request uuid,
    FOREIGN KEY (tenant,scope) REFERENCES coordination.binding,
    FOREIGN KEY (tenant,request) REFERENCES coordination.task
);
CREATE INDEX latest_event ON coordination.event(tenant,at DESC);
GRANT SELECT,INSERT ON ALL TABLES IN SCHEMA coordination TO report_control;
GRANT UPDATE(paused) ON coordination.org TO report_control;
GRANT UPDATE(revoked) ON coordination.binding TO report_control;
GRANT UPDATE(lease,deadline,attempts,result,finished,progress) ON coordination.task TO report_control;
COMMIT;
