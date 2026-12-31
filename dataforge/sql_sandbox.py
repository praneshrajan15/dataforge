"""The one read-only SQL sandbox for every agent-facing SQL_QUERY surface.

Two surfaces let an untrusted model run SQL over the working table: the OpenEnv
environment (``dataforge.env.environment``) and the verified agent executor
(``dataforge.agent.executor``). Until 2026-11-10 they had separate checks, and they had
drifted: the environment parsed with sqlglot and restricted relations, while the executor
accepted anything matching ``^select`` -- so ``SELECT * FROM read_text('.env')`` returned
host file contents into the agent's observation. Measured, not inferred.

The defence is two independent layers, so a gap in either is not a breach:

1. **Static.** sqlglot must parse exactly one ``SELECT``; every relation must be ``data`` or
   a CTE defined in the same statement; known file/network/extension fragments are refused.
2. **Engine.** The DuckDB connection is opened in-memory, the table is registered, and only
   then is ``enable_external_access`` turned off and the configuration locked, so DuckDB
   itself refuses filesystem and network I/O even for a function layer 1 never heard of.

Execution also has an independent availability boundary: each query runs in a worker
that is killed on deadline, even if the engine is still planning or executing it.
"""

from __future__ import annotations

import os
import pickle
import subprocess
import sys
from typing import Any, cast

__all__ = ["run_readonly_select", "validate_readonly_sql_query"]

_SQL_TIMEOUT_SECONDS = 5
_MAX_RESPONSE_BYTES = 8 * 1024**2
_QueryResult = tuple[list[str], list[tuple[Any, ...]]]

_BLOCKED_SQL_FRAGMENTS = (
    "attach",
    "call ",
    "copy ",
    "csv_scan",
    "delta_scan",
    "detach",
    "duckdb_databases",
    "duckdb_extensions",
    "duckdb_files",
    "duckdb_secrets",
    "duckdb_settings",
    "filename",
    "from_csv_auto",
    "from_json",
    "from_parquet",
    "glob(",
    "http://",
    "https://",
    "httpfs",
    "iceberg_scan",
    "install",
    "json_scan",
    "load ",
    "mysql_scan",
    "parquet_scan",
    "postgres_scan",
    "pragma",
    "read_blob",
    "read_csv",
    "read_json",
    "read_ndjson",
    "read_parquet",
    "read_text",
    "s3://",
    "sniff_csv",
    "sqlite_scan",
)


def _rejected(reason: str, suggestion: str) -> dict[str, str]:
    return {"verdict": "rejected", "reason": reason, "suggested_constraint": suggestion}


def validate_readonly_sql_query(query: str) -> dict[str, str] | None:
    """Return ``None`` if ``query`` is a single read-only SELECT over ``data``.

    Otherwise return an error payload with ``verdict`` (``"rejected"`` for a policy refusal,
    ``"error"`` for unparseable SQL), ``reason`` and ``suggested_constraint``.
    """
    import sqlglot
    import sqlglot.expressions as exp

    stripped = query.strip()
    single = _rejected(
        "Exactly one SELECT statement is allowed.", "Use a single read-only SELECT statement."
    )
    if not stripped or ";" in stripped.rstrip(";"):
        return single
    try:
        parsed = [stmt for stmt in sqlglot.parse(stripped, read="duckdb") if stmt is not None]
    except sqlglot.errors.ParseError as exc:
        return {
            "verdict": "error",
            "reason": str(exc),
            "suggested_constraint": "Use valid SQL syntax",
        }
    if len(parsed) != 1:
        return single

    normalized = f" {stripped.lower()} "
    if any(fragment in normalized for fragment in _BLOCKED_SQL_FRAGMENTS):
        return _rejected(
            "SQL_QUERY may only read from the registered data relation.",
            "Query the in-memory data table without file, network, extension, or table functions.",
        )

    stmt = parsed[0]
    if stmt.key != "select":
        return _rejected(
            f"Only SELECT queries allowed, got {stmt.key.upper()}", "Use SELECT statements only"
        )
    allowed = {"data"} | {
        cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE) if cte.alias_or_name
    }
    for table in stmt.find_all(exp.Table):
        if not table.name or table.name.lower() not in allowed:
            return _rejected(
                "SQL_QUERY may only reference the registered data relation; "
                f"got '{table.name or table.sql()}'.",
                "Use FROM data for tabular queries.",
            )
    return None


def run_readonly_select(relation: Any, query: str, max_rows: int) -> _QueryResult:
    """Execute a validated query in a disposable Python worker.

    The worker registers the relation as ``data`` and preserves DuckDB value types.
    Engine failures and budget exhaustion surface as ``duckdb.Error``.
    """
    import duckdb

    # Both callers supply a server-created DataFrame. SQL is transported as a string
    # in our own IPC message; the caller cannot supply serialized Python objects.
    try:
        worker = subprocess.run(
            [sys.executable, "-m", "dataforge.sql_sandbox"],
            input=pickle.dumps((relation, query, max_rows), protocol=pickle.HIGHEST_PROTOCOL),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "OPENBLAS_NUM_THREADS": "1"},
            timeout=_SQL_TIMEOUT_SECONDS,
            check=True,
        )
    except subprocess.TimeoutExpired:
        # subprocess.run kills and reaps the worker before raising this exception.
        raise duckdb.Error("SQL query exceeded its execution deadline.") from None
    except (OSError, subprocess.CalledProcessError, pickle.PicklingError):
        raise duckdb.Error("SQL query worker failed or exceeded its resource limits.") from None

    error, result = pickle.loads(worker.stdout)
    if error is not None:
        raise duckdb.Error(error)
    return cast(_QueryResult, result)


def _execute(relation: Any, query: str, max_rows: int) -> _QueryResult:
    import duckdb

    connection = duckdb.connect(
        ":memory:", config={"threads": "1", "memory_limit": "128MiB", "temp_directory": ""}
    )
    try:
        connection.register("data", relation)
        connection.execute("SET enable_external_access = false")
        connection.execute("SET lock_configuration = true")
        cursor = connection.execute(query)
        columns = [c[0] for c in cursor.description] if cursor.description else []
        rows = cursor.fetchmany(max_rows)
    finally:
        connection.close()
    return columns, rows


def _worker_main() -> None:
    # The OpenEnv container runs on Linux. DuckDB's own memory limit covers its
    # buffer manager; an OS limit also covers other allocations and result conversion.
    if sys.platform == "linux":
        import resource

        # RLIMIT_AS caps virtual address space, which a normal CPython+DuckDB worker
        # exceeds at import time. Keep the CPU deadline and DuckDB's own memory_limit.
        for kind, budget in ((resource.RLIMIT_CPU, _SQL_TIMEOUT_SECONDS),):
            inherited = resource.getrlimit(kind)
            limit = min(
                (budget, *(value for value in inherited if value != resource.RLIM_INFINITY))
            )
            resource.setrlimit(kind, (limit, limit))

    import duckdb

    try:
        result = _execute(*pickle.load(sys.stdin.buffer))
        response = pickle.dumps((None, result), protocol=pickle.HIGHEST_PROTOCOL)
        if len(response) > _MAX_RESPONSE_BYTES:
            raise duckdb.Error("SQL query result exceeded its size limit.")
    except (duckdb.Error, MemoryError) as exc:
        reason = str(exc)[:4096] or "SQL query worker exhausted its memory budget."
        response = pickle.dumps((reason, None), protocol=pickle.HIGHEST_PROTOCOL)
    sys.stdout.buffer.write(response)


if __name__ == "__main__":
    _worker_main()
