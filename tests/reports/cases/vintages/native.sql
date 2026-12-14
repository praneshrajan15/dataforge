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
    bridge boolean NOT NULL DEFAULT false,
    retired boolean NOT NULL DEFAULT false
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

-- Separately supplied ordinary approvals and the replacement release. The last
-- two decisions exercise a synthetic later change and a selective reversal.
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
    ('ces',4,'SMU53426609092161101','2026-05',49.7),
    ('ces',5,'SMU53426609092161101','2026-04',48.1);

CREATE VIEW vintage.archive AS SELECT * FROM vintage.input;
CREATE VIEW vintage.current AS
SELECT i.feed,i.series,i.period,i.amount
FROM vintage.head h JOIN vintage.input i USING (feed,edition)
WHERE NOT h.bridge OR NOT EXISTS (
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
    unchanged boolean;
    mask boolean;
    retire boolean;
BEGIN
    SELECT * INTO STRICT prior FROM vintage.head WHERE feed=f FOR UPDATE;
    IF e <> prior.edition+1 OR p < prior.policy OR p > prior.policy+1
        OR p < 1 OR p > (CASE WHEN f='ces' THEN 5 ELSE 3 END)
        OR NOT EXISTS (SELECT FROM vintage.input WHERE feed=f AND edition=e)
    THEN RETURN NULL; END IF;

    -- Match the full raw input with the baseline plus approved changes. During
    -- the temporary bridge the supplier is still repeating that baseline.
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
        ) versions ORDER BY series,period,revision DESC
    ), incoming AS (
        SELECT series,period,amount FROM vintage.input WHERE feed=f AND edition=e
    )
    SELECT NOT EXISTS (
        (TABLE wanted EXCEPT TABLE incoming) UNION ALL (TABLE incoming EXCEPT TABLE wanted)
    ), NOT EXISTS (
        (TABLE baseline EXCEPT TABLE incoming) UNION ALL (TABLE incoming EXCEPT TABLE baseline)
    ) INTO valid, unchanged;
    mask := p=2 AND unchanged AND NOT valid AND NOT prior.retired;
    IF NOT valid AND NOT mask THEN RETURN NULL; END IF;
    retire := prior.bridge AND valid;
    UPDATE vintage.head SET edition=e,policy=p,bridge=mask,retired=retired OR retire
    WHERE feed=f;
    RETURN CASE WHEN mask THEN 'masked' WHEN retire THEN 'retired' ELSE 'direct' END;
END $$;
GRANT SELECT,INSERT ON vintage.input TO report_import;
GRANT SELECT,UPDATE ON vintage.head TO report_import;
GRANT SELECT ON vintage.approved,vintage.withdrawal TO report_import;
GRANT SELECT ON vintage.archive,vintage.current,vintage.energy_change TO report_reader;
