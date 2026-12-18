-- Installed only in the two notice test databases after native.sql. The trusted
-- loader may apply one fixed owner decision. Its replacement is native policy 3.
CREATE TABLE vintage.receipt (
    notice_id text PRIMARY KEY CHECK (notice_id = 'august-energy'),
    accepted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    copied_load integer
);
GRANT SELECT, INSERT ON vintage.receipt TO report_import;

CREATE FUNCTION vintage.withdraw(id text, target text, month_key text, strategy text)
RETURNS timestamptz LANGUAGE plpgsql AS $$
DECLARE
    prior vintage.head%ROWTYPE;
    accepted timestamptz;
    copied integer;
BEGIN
    -- Validate even a repeated ID before returning the original receipt.
    IF id IS DISTINCT FROM 'august-energy'
        OR strategy IS NULL OR strategy NOT IN ('cache','switch')
        OR NOT EXISTS (
            SELECT FROM vintage.withdrawal
            WHERE feed='cpi' AND series=target AND starts=month_key AND ends=month_key
        )
    THEN RETURN NULL; END IF;

    SELECT * INTO STRICT prior FROM vintage.head WHERE feed='cpi' FOR UPDATE;
    SELECT accepted_at INTO accepted FROM vintage.receipt WHERE notice_id=id;
    IF FOUND THEN RETURN accepted; END IF;
    IF prior.policy<>1 OR prior.mode<>'direct' THEN RETURN NULL; END IF;

    IF strategy='cache' THEN
        copied := prior.edition+1;
        INSERT INTO vintage.input
            SELECT feed,copied,series,period,amount FROM vintage.input
            WHERE feed='cpi' AND edition=prior.edition;
        IF vintage.refresh('cpi',copied,2) IS DISTINCT FROM 'masked' THEN
            RAISE EXCEPTION 'Cached import did not mask the endpoint';
        END IF;
    ELSE
        -- Reuse the existing serving view without competing for the next load.
        UPDATE vintage.head SET policy=2,mode='masked' WHERE feed='cpi';
    END IF;
    INSERT INTO vintage.receipt(notice_id,copied_load) VALUES (id,copied)
        RETURNING accepted_at INTO accepted;
    RETURN accepted;
END $$;

CREATE VIEW vintage.energy_status AS
SELECT h.edition,h.policy,
       CASE WHEN h.mode='masked' THEN 'withdrawn' ELSE 'current' END AS status,
       n.notice_id,n.accepted_at,n.copied_load
FROM vintage.head h LEFT JOIN vintage.receipt n ON true WHERE h.feed='cpi';
GRANT SELECT ON vintage.energy_status TO report_reader;
