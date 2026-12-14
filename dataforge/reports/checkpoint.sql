-- Optional, customer-owned. Apply once as the subscriber migration owner.
BEGIN;
CREATE TABLE report.checkpoint (
    stream uuid NOT NULL,
    position integer NOT NULL CHECK (position BETWEEN 1 AND 40001),
    parent text,
    checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
    recorded timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (stream, position),
    UNIQUE (stream, checksum),
    UNIQUE (stream, parent),
    CHECK ((parent IS NULL) = (position = 1)),
    CHECK (parent IS DISTINCT FROM checksum),
    FOREIGN KEY (stream, parent) REFERENCES report.checkpoint(stream, checksum)
);
GRANT SELECT, INSERT(stream,position,parent,checksum) ON report.checkpoint TO report_import;
COMMIT;
