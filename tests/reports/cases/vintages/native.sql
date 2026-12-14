-- Disposable PostgreSQL reference. Two fixed reports, one trusted loader, one reader.
-- The loader accepts the first complete edition as the reviewed baseline. Subsequent
-- permissions come from the owner tables, never from a diff of the incoming file.
CREATE SCHEMA vintage;
GRANT USAGE ON SCHEMA vintage TO report_import, report_reader;
CREATE TABLE vintage.input (
    feed text NOT NULL CHECK (feed IN ('ces','cpi')),
    edition integer NOT NULL,
    series text NOT NULL,
    period text NOT NULL,
    amount numeric NOT NULL,
    PRIMARY KEY (feed,edition,series,period)
);
CREATE TABLE vintage.head (
    feed text PRIMARY KEY,
    edition integer NOT NULL DEFAULT 0,
    policy integer NOT NULL DEFAULT 0,
    mode text NOT NULL DEFAULT 'direct' CHECK (mode IN ('direct','masked','restored'))
);
INSERT INTO vintage.head(feed) VALUES ('ces'),('cpi');

-- The CPI slice covers the August endpoint only until October is published.
-- The employment notice includes annual observations in the same calendar years.
CREATE TABLE vintage.withdrawal (
    feed text, series text, starts text, ends text,
    PRIMARY KEY(feed,series,starts)
);
INSERT INTO vintage.withdrawal VALUES
    ('ces','SMU11479000500000002','2007-01','2010-A'),
    ('ces','SMU11479000500000003','2007-01','2010-A'),
    ('ces','SMU11479000500000011','2007-01','2010-A'),
    ('ces','SMU53426609092161101','1990-01','1991-A'),
    ('cpi','CUURS35ESA0E','2026-08','2026-08');

-- Separately supplied ordinary approvals, the replacement release and one
-- synthetic later change to May employment.
CREATE TABLE vintage.approved (
    feed text, policy integer, series text, period text, amount numeric NOT NULL,
    PRIMARY KEY(feed,policy,series,period)
);
INSERT INTO vintage.approved VALUES
    ('ces',3,'SMU11479000500000003','2026-04',44.72),
    ('ces',3,'SMU11479000500000011','2026-04',1533.90),
    ('ces',3,'SMU53426609092161101','2026-04',48.2),
    ('ces',3,'SMU11479000500000002','2026-05',34.2),
    ('ces',3,'SMU11479000500000003','2026-05',44.92),
    ('ces',3,'SMU11479000500000011','2026-05',1536.26),
    ('ces',3,'SMU53426609092161101','2026-05',49.6),
    ('cpi',3,'CUURS35ESA0E','2026-08',350.070),
    ('cpi',3,'CUURS35ESA0E','2026-10',351.046),
    ('ces',4,'SMU53426609092161101','2026-05',49.7);

-- The owner reinstates one business key from a named archive, without supplying
-- a repaired input or authorizing a rollback of other keys in the same series.
CREATE VIEW vintage.reinstated AS
SELECT feed,5 AS policy,series,period,amount FROM vintage.input
WHERE feed='ces' AND edition=1 AND series='SMU53426609092161101' AND period='2026-04';

CREATE VIEW vintage.archive AS SELECT * FROM vintage.input;
CREATE VIEW vintage.current AS
SELECT i.feed,i.series,i.period,coalesce(r.amount,i.amount) AS amount
FROM vintage.head h JOIN vintage.input i USING (feed,edition)
LEFT JOIN vintage.reinstated r ON h.mode='restored' AND r.policy=h.policy
    AND (r.feed,r.series,r.period)=(i.feed,i.series,i.period)
WHERE h.mode<>'masked' OR NOT EXISTS (
    SELECT FROM vintage.withdrawal w
    WHERE w.feed=i.feed AND w.series=i.series
      AND i.period COLLATE "C" BETWEEN w.starts AND w.ends
);
CREATE VIEW vintage.energy_change AS
SELECT round(100*(max(amount) FILTER (WHERE period='2026-10')
    / nullif(max(amount) FILTER (WHERE period='2026-08'),0)-1),1) AS pct
FROM vintage.current WHERE feed='cpi' AND series='CUURS35ESA0E';

-- The function runs as the invoking loader. Serialize the release switch. The
-- caller rolls back the entire load on NULL. Old editions stay queryable but
-- replaying one as current still has to pass the latest owner decisions.
CREATE FUNCTION vintage.refresh(f text, e integer, p integer)
RETURNS text LANGUAGE plpgsql AS $$
DECLARE
    prior vintage.head%ROWTYPE;
    valid boolean;
    repeated boolean;
    next_mode text := 'direct';
BEGIN
    SELECT * INTO STRICT prior FROM vintage.head WHERE feed=f FOR UPDATE;
    IF e <> prior.edition+1 OR p < prior.policy OR p > prior.policy+1
        OR p < 1 OR p > (CASE WHEN f='ces' THEN 5 ELSE 3 END)
        OR NOT EXISTS (SELECT FROM vintage.input WHERE feed=f AND edition=e)
        OR (p=5 AND NOT EXISTS (SELECT FROM vintage.reinstated WHERE feed=f AND policy=p))
    THEN RETURN NULL; END IF;

    -- Test the raw edition first. Only allow a temporary intervention on
    -- an exact repeat of the last input, including all unaffected rows.
    WITH baseline AS (
        SELECT series,period,amount FROM vintage.input WHERE feed=f AND edition=1
    ), wanted AS (
        SELECT DISTINCT ON (series,period) series,period,amount
        FROM (
            SELECT series,period,amount,1 AS revision FROM baseline i
            WHERE p=1 OR NOT EXISTS (
                SELECT FROM vintage.withdrawal w WHERE w.feed=f AND w.series=i.series
                AND i.period COLLATE "C" BETWEEN w.starts AND w.ends
            )
            UNION ALL
            SELECT series,period,amount,policy FROM vintage.approved
            WHERE feed=f AND policy<=p
            UNION ALL
            SELECT series,period,amount,policy FROM vintage.reinstated
            WHERE feed=f AND policy<=p
        ) versions ORDER BY series,period,revision DESC
    ), incoming AS (
        SELECT series,period,amount FROM vintage.input WHERE feed=f AND edition=e
    ), previous_input AS (
        SELECT series,period,amount FROM vintage.input WHERE feed=f AND edition=prior.edition
    )
    SELECT NOT EXISTS (
        (TABLE wanted EXCEPT TABLE incoming) UNION ALL (TABLE incoming EXCEPT TABLE wanted)
    ), NOT EXISTS (
        (TABLE previous_input EXCEPT TABLE incoming) UNION ALL (TABLE incoming EXCEPT TABLE previous_input)
    ) INTO valid, repeated;
    IF NOT valid THEN
        IF NOT repeated OR (prior.policy=p AND prior.mode='direct') THEN RETURN NULL; END IF;
        IF p=2 THEN next_mode := 'masked';
        ELSIF p=5 THEN next_mode := 'restored';
        ELSE RETURN NULL;
        END IF;
    END IF;
    UPDATE vintage.head SET edition=e,policy=p,mode=next_mode WHERE feed=f;
    RETURN CASE WHEN valid AND prior.mode<>'direct' THEN 'retired' ELSE next_mode END;
END $$;
GRANT SELECT,INSERT ON vintage.input TO report_import;
GRANT SELECT,UPDATE ON vintage.head TO report_import;
GRANT SELECT ON vintage.approved,vintage.withdrawal,vintage.reinstated TO report_import;
GRANT SELECT ON vintage.archive,vintage.current,vintage.energy_change TO report_reader;
