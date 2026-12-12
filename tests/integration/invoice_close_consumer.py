"""Read the disposable receiver's persisted table independently of the repairer."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

Key = tuple[str, str, str]
Row = tuple[str, str, str, int]
_CURRENCY = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
_FIELDS = {"invoice_id", "currency", "revision", "amount", "issuer", "edition", "amount_basis"}


class ReceiverChangedError(ValueError):
    """The stored import no longer matches the snapshot approved for replacement."""


@dataclass(frozen=True)
class Snapshot:
    """The consumer's source digest, data and review queue."""

    digest: str
    rows: tuple[Row, ...]
    queue: tuple[Key, ...]


class Consumer:
    """Import a separately delivered CSV and query the rows that actually landed."""

    def __init__(self, contract: Path, database: Path) -> None:
        self.policy = json.loads(contract.read_bytes())
        self.path = Path(self.policy["recipient"])
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS imported (digest TEXT NOT NULL)")
            db.execute(
                """CREATE TABLE IF NOT EXISTS invoices (
                    invoice_id TEXT, currency TEXT, revision TEXT, cents INTEGER NOT NULL,
                    PRIMARY KEY (invoice_id, currency, revision)
                )"""
            )

    def _read_rows(self, payload: bytes) -> tuple[Row, ...]:
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
        columns = reader.fieldnames or []
        if len(columns) != len(set(columns)) or not set(columns) >= _FIELDS:
            raise ValueError("The receiving import requires the invoice columns once each.")
        rows = {}
        try:
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError("The receiving CSV has an invalid row width.")
                if (
                    row["issuer"] != self.policy["issuer"]
                    or row["edition"] != self.policy["edition"]
                    or row["amount_basis"] != self.policy["amount_basis"]
                ):
                    raise ValueError(
                        "The receiving CSV has an unexpected issuer, edition or basis."
                    )
                key = row["invoice_id"], row["currency"], row["revision"]
                if key in rows or not all(part.strip() for part in key) or key[1] != "USD":
                    raise ValueError("The receiving CSV requires unique, complete USD identities.")
                raw = row["amount"]
                if not _CURRENCY.fullmatch(raw):
                    raise ValueError("The receiving CSV requires exact dollar amounts.")
                dollars, _, fraction = raw.replace(",", "").partition(".")
                cents = int(dollars) * 100 + int(fraction.ljust(2, "0"))
                if cents >= 2**63:
                    raise ValueError("Invoice amount exceeds the SQLite storage range.")
                rows[key] = cents
        except csv.Error as exc:
            raise ValueError("The receiving CSV is malformed.") from exc
        return tuple((*key, amount) for key, amount in sorted(rows.items()))

    def approved(self, payload: bytes) -> Snapshot:
        """Check expected bytes against the operator's frozen roster and issuer amounts."""
        register = Path(self.policy["register"]).read_bytes()
        source = Path(self.policy["source"]).read_bytes()
        for data, name in ((register, "register"), (source, "source")):
            if hashlib.sha256(data).hexdigest() != self.policy[f"{name}_sha256"]:
                raise ValueError(f"The {name} differs from the operator's evidence.")
        expected = {
            (r["invoice_id"], r["currency"], r["revision"]) for r in json.loads(register)["members"]
        }
        amounts = {row[:3]: row[3] for row in self._read_rows(source)}
        rows = self._read_rows(payload)
        if {row[:3] for row in rows} != expected:
            raise ValueError("The expected view differs from the register.")
        if any(amounts.get(row[:3]) != row[3] for row in rows):
            raise ValueError("The expected view disagrees with issuer amounts.")
        queue = tuple(row[:3] for row in rows if Decimal(row[3]) >= 100_000)
        return Snapshot(hashlib.sha256(payload).hexdigest(), rows, queue)

    @staticmethod
    def _stored(db: sqlite3.Connection) -> Snapshot | None:
        witness = db.execute("SELECT digest FROM imported").fetchone()
        if witness is None:
            return None
        projection = "SELECT invoice_id, currency, revision"
        rows = db.execute(f"{projection}, cents FROM invoices ORDER BY 1, 2, 3").fetchall()
        queue = db.execute(
            f"{projection} FROM invoices WHERE cents >= 100000 ORDER BY 1, 2, 3"
        ).fetchall()
        return Snapshot(witness[0], tuple(rows), tuple(queue))

    def observe(self) -> Snapshot | None:
        """Reopen SQLite and read metadata and the queue from a single snapshot."""
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("BEGIN")
            return self._stored(db)

    def refresh(self, *, replacing: Snapshot | None = None) -> None:
        """Import the actual receiver bytes. A guarded refresh preserves later edits."""
        payload = self.path.read_bytes()
        rows = self._read_rows(payload)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if replacing is not None and self._stored(db) != replacing:
                raise ReceiverChangedError("The consumer changed since the checked import.")
            db.execute("DELETE FROM invoices")
            db.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?)", rows)
            db.execute("DELETE FROM imported")
            db.execute("INSERT INTO imported VALUES (?)", (hashlib.sha256(payload).hexdigest(),))

    def consumed(self, expected: Snapshot, *, delivered: bool) -> bool:
        """Require current delivery and the expected rows in the receiving database."""
        return (
            delivered
            and hashlib.sha256(self.path.read_bytes()).hexdigest() == expected.digest
            and self.observe() == expected
        )
