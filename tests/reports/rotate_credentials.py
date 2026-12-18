"""Run explicitly in the isolated PostgreSQL rotation job, outside ordinary discovery."""

import os
import secrets
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import psycopg
import pytest

from dataforge.reports.contract import Hold
from tests.reports.reference import expected
from tests.reports.test_continuous import Publisher


def _dsn(path):
    return (
        "host=127.0.0.1 port=5432 dbname=rotation require_auth=scram-sha-256 "
        f"user={path.name} passfile={path} connect_timeout=5"
    )


def _rotate(path):
    # The administrative session uses the disposable container's local socket.
    # psql encrypts the password before sending SQL. Keep the secret off argv.
    role = path.name
    assert role in ("report_import", "report_reader")
    password = secrets.token_hex(32)
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            os.environ["ROTATION_POSTGRES"],
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "rotation",
            "-c",
            rf"\password {role}",
        ],
        input=f"{password}\n{password}\n",
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=15,
    )
    if path.exists():
        # The old file is still installed. Require an authentication failure specifically.
        with pytest.raises(psycopg.OperationalError, match="password authentication failed"):
            psycopg.connect(_dsn(path)).close()
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        file.write(f"127.0.0.1:5432:rotation:{role}:{password}\n")
    os.replace(file.name, path)
    assert path.stat().st_mode & 0o777 == 0o600
    with psycopg.connect(_dsn(path)) as db:
        assert db.execute("SELECT current_user").fetchone() == (role,)


def test_rotation_across_lost_publication_acknowledgement(tmp_path, monkeypatch):
    monkeypatch.delenv("PGPASSWORD", raising=False)
    with TemporaryDirectory(dir="/dev/shm") as private:
        writer, reader = Path(private) / "report_import", Path(private) / "report_reader"
        _rotate(writer)
        _rotate(reader)
        monkeypatch.setenv("REPORT_TEST_DSN", _dsn(writer))
        monkeypatch.setenv("REPORT_READ_DSN", _dsn(reader))
        source = Publisher(tmp_path, monkeypatch, budget=8)
        runner = source.enroll()
        assert runner.run() == "delivered"
        assert runner.inspect()["remaining_edits"] == 2

        updated = source.source.replace("2026-09-12,2000", "2026-09-12,3000")
        packet = source.send(2, source.first, facts=updated)
        source.store.fail = True
        with pytest.raises(TimeoutError, match="ack lost after commit"):
            runner.run()
        published = source.store.current()
        assert published.version == "v3" and source.reader.read(source.feed).version == "v2"
        assert runner.inspect()["reserved_edits"] == 2

        _rotate(writer)
        _rotate(reader)
        resumed = source.runner()
        assert resumed.identity == runner.identity and resumed.enabled()
        assert resumed.inspect()["remaining_edits"] == 0
        assert resumed.run() == "delivered" and resumed.verify() == "delivered"
        wanted = expected(source.case, "revised")
        wanted["sa", "2026-09-12"] = 199000
        wanted["mean4", "2026-09-12"] = 204250
        assert source.reader.read(source.feed).matches("v3", wanted)
        assert resumed.inspect()["latest"]["spent"] == 8
        assert resumed.inspect()["reserved_edits"] == 0
        source.send(3, packet)
        with pytest.raises(Hold, match="cumulative"):
            resumed.run()
        assert len(source.store.versions) == 3 and source.store.current() == published
