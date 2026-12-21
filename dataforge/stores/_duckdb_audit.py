"""Run the read-only DuckDB journal check under process resource limits."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from dataforge.stores.base import TableStoreError

_MAX_ROWS = 1_000_000
_MAX_BYTES = 64 * 1024**2
_MEMORY_BYTES = 1024**3
_TIMEOUT_SECONDS = 30


def post_state_sha256(
    database_path: Path, relation: str, row_identity_columns: tuple[str, ...]
) -> str:
    """Return the worker's digest, or fail audit without accepting a partial result."""
    try:
        result = subprocess.run(
            [sys.executable, "-P", "-m", "dataforge.stores._duckdb_audit"],
            input=json.dumps([str(database_path), relation, row_identity_columns]).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_TIMEOUT_SECONDS,
            env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TableStoreError("DuckDB audit exceeded its time limit.") from exc

    output = result.stdout.strip()
    if result.returncode == 0 and re.fullmatch(rb"[0-9a-f]{64}", output):
        return output.decode("ascii")
    if result.returncode == 2:
        raise TableStoreError("DuckDB audit exceeded its result size limit.")
    raise TableStoreError(
        "DuckDB audit worker could not verify the relation within its resource limits."
    )


class _ResultLimitError(Exception):
    pass


def _relation_digest(database_path: Path, relation: str, keys: tuple[str, ...]) -> str:
    from dataforge.stores.duckdb import DuckDBStore

    store = DuckDBStore(database_path=database_path, relation=relation, row_identity_columns=keys)
    digest = hashlib.sha256(b"[")
    size = 2  # Opening and closing brackets.
    count = 0
    with store._connect(
        read_only=True,
        config={
            "enable_external_access": "false",
            "memory_limit": "256MiB",
            "threads": "1",
            "temp_directory": "",
        },
    ) as connection:
        # LIMIT bounds rows inside DuckDB. A sentinel row ensures a truncated
        # result can never be mistaken for the full relation.
        cursor = connection.execute(f"{store._relation_query()} LIMIT {_MAX_ROWS + 1}")
        columns = [str(item[0]) for item in cursor.description]
        while (row := cursor.fetchone()) is not None:
            if count == _MAX_ROWS:
                raise _ResultLimitError
            payload = json.dumps(
                store._snapshot_row(columns, row), sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            size += len(payload) + bool(count)
            if size > _MAX_BYTES:
                raise _ResultLimitError
            if count:
                digest.update(b",")
            digest.update(payload)
            count += 1
    digest.update(b"]")
    return digest.hexdigest()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    def _limit_memory() -> None:
        # JobObjectExtendedLimitInformation with JOB_OBJECT_LIMIT_PROCESS_MEMORY.
        # The unnamed job persists after CloseHandle while this process belongs to it.
        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", ctypes.c_ulonglong * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x100
            limits.ProcessMemoryLimit = _MEMORY_BYTES
            if not kernel.SetInformationJobObject(
                job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(job)

else:

    def _limit_memory() -> None:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = _MEMORY_BYTES if hard == resource.RLIM_INFINITY else min(hard, _MEMORY_BYTES)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _main() -> int:
    _limit_memory()
    database, relation, keys = json.load(sys.stdin)
    try:
        print(_relation_digest(Path(database), relation, tuple(keys)))
    except _ResultLimitError:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main())
