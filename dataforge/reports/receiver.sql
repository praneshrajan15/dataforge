-- Install once as the database owner. No credentials, dynamic SQL or client DDL.
CREATE SCHEMA report;
REVOKE ALL ON SCHEMA report FROM PUBLIC;
CREATE TABLE report.imports (
    feed text NOT NULL,
    edition text NOT NULL,
    operation text NOT NULL,
    predecessor text,
    digest text NOT NULL,
    received timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(feed,edition),
    UNIQUE(feed,operation),
    FOREIGN KEY(feed,predecessor) REFERENCES report.imports(feed,edition)
);
CREATE TABLE report.data (
    feed text NOT NULL,
    edition text NOT NULL,
    series text NOT NULL,
    period date NOT NULL,
    value bigint NOT NULL CHECK(value >= 0),
    PRIMARY KEY(feed,edition,series,period),
    FOREIGN KEY(feed,edition) REFERENCES report.imports(feed,edition)
);
CREATE TABLE report.head (
    feed text PRIMARY KEY,
    edition text NOT NULL,
    FOREIGN KEY(feed,edition) REFERENCES report.imports(feed,edition)
);
CREATE VIEW report.current AS
SELECT d.feed,d.edition,d.series,d.period,d.value
FROM report.head h JOIN report.data d USING(feed,edition);
GRANT USAGE ON SCHEMA report TO report_reader, report_import;
GRANT SELECT ON report.current TO report_reader;
GRANT SELECT,INSERT ON report.imports,report.data TO report_import;
GRANT SELECT,INSERT,UPDATE ON report.head TO report_import;
