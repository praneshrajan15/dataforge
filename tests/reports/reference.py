"""Native subscriber procedure and independently transcribed recipient expectations."""

import csv
import io
from pathlib import Path


def expected(case: Path, edition: str) -> dict[tuple[str, str], int]:
    """Read publisher observations with a dict reader independent of the importer."""
    with (case / f"{edition}.csv").open(encoding="utf8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    result = {(row["series"], row["period"]): int(row["value"]) for row in rows}
    if not result or len(rows) != len(result):
        raise ValueError("Expected a unique complete edition")
    return result


def native(case: Path, dsn: str) -> bytes:
    """Compute an edition via SQL, without access to the expected answer."""
    import psycopg

    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        for name, table in (("issued", "prior"), ("source", "facts")):
            cur.execute(
                f"CREATE TEMP TABLE {table}(series text,period date,value bigint NOT NULL,PRIMARY KEY(series,period))"
            )
            with cur.copy(f"COPY {table} FROM STDIN WITH (FORMAT csv,HEADER MATCH)") as dest:
                dest.write((case / f"{name}.csv").read_bytes())
        # Remainder test implements nearest even at a 2,400-device interval.
        cur.execute("""
            SELECT p.series, p.period,
                CASE
                WHEN p.series='mean4' AND w.n=4 AND mod(w.delta,4)=0
                    THEN p.value+(w.delta/4)::bigint
                WHEN p.series='mean4' THEN NULL
                WHEN p.series='sa' THEN p.value+f.value
                WHEN p.series='nsa' THEN f.value
                WHEN p.series='wikipedia' AND p.period=DATE '2025-02-01'
                    THEN (f.value/2400 + CASE WHEN f.value%2400>1200
                        OR (f.value%2400=1200 AND mod(f.value/2400,2)=1)
                        THEN 1 ELSE 0 END)*1000
                ELSE p.value END
            FROM prior p LEFT JOIN facts f ON f.period=p.period
                AND f.series=CASE WHEN p.series='wikipedia' THEN 'devices' ELSE p.series END
            CROSS JOIN LATERAL (
                SELECT count(*) AS n,sum(value) AS delta FROM facts
                WHERE series='sa' AND period IN (p.period,p.period-7,p.period-14,p.period-21)
            ) w ORDER BY 1,2
        """)
        rows = cur.fetchall()
        if not rows or any(v is None for _, _, v in rows):
            raise ValueError("Incomplete source")
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["series", "period", "value"])
        writer.writerows(rows)
        return out.getvalue().encode()
