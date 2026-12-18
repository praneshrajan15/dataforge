"""Exercise invoice source authority through actual CLI and MCP entry points."""

import codecs
import csv
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dataforge.cli import app

HEADER = b"invoice_id,currency,revision,amount,note\r\n"
BEFORE = (
    codecs.BOM_UTF8
    + HEADER
    + b'"I01",USD,R7,100,"protected\nmultiline"\n'
    + b'I04,USD,R7,"1,020","review, high"\r\n'
    + b"I05,USD,R7,103,final"
)
AFTER = BEFORE.replace(b',"1,020",', b",102,")


def export(amount: str = "102", revision: str = "R7") -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        ["invoice_id", "currency", "revision", "amount", "issuer", "edition", "amount_basis"]
    )
    for key, version, value in [
        ("I01", "R7", "100"),
        ("I04", revision, amount),
        ("I05", "R7", "103"),
    ]:
        writer.writerow([key, "USD", version, value, "ledger", "E2", "gross_total_usd_major"])
    return buffer.getvalue().encode()


def files(root: Path, source_bytes: bytes) -> tuple[Path, Path, Path, Path]:
    data = root / "data"
    data.mkdir()
    state = root / "operator"
    state.mkdir(mode=0o700)
    target, source, contract = data / "invoices.csv", state / "issuer.csv", state / "policy.json"
    target.write_bytes(BEFORE)
    source.write_bytes(source_bytes)
    contract.write_text(
        json.dumps(
            {
                "version": "invoice_csv_reconciliation_v1",
                "authorization_id": "review-export-E2",
                "target": str(target.resolve()),
                "source": str(source.resolve()),
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "issuer": "ledger",
                "edition": "E2",
            }
        ),
        encoding="utf-8",
    )
    return target, source, contract, state


def queue(path: Path) -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [
            row["invoice_id"]
            for row in csv.DictReader(stream)
            if Decimal(row["amount"].replace(",", "")) >= 1000
        ]


def test_existing_ambiguous_reference_cannot_change_revision(tmp_path: Path) -> None:
    target, source, _, _ = files(tmp_path, export("102", "R6"))
    source.write_bytes(
        b"invoice_id,currency,revision,amount\nI01,USD,R7,100\nI04,USD,R6,102\nI05,USD,R7,103\n"
    )
    result = CliRunner().invoke(app, ["repair", str(target), "--apply", "--gazetteer", str(source)])
    assert target.read_bytes() == BEFORE
    assert "explicit" in result.output.lower()
    assert queue(target) == ["I04"]


@pytest.mark.parametrize(
    ("reference", "status", "code"),
    [
        (export("1,020"), "confirmed", "already_matches"),
        (export("1020.00"), "confirmed", "already_matches"),
        (export(), "applied", "corrected"),
        (export(revision="R6"), "held", "stale_revision"),
        (export().replace(b"I04,", b"OTHER,"), "held", "missing_record"),
        (
            export() + b"I04,USD,R7,1020,ledger,E2,gross_total_usd_major\r\n",
            "held",
            "contradictory_source",
        ),
        (
            export().replace(b"gross_total_usd_major", b"gross_total_usd_minor"),
            "held",
            "unsupported_amount_basis",
        ),
        (export().replace(b"I01,", b"OTHER,"), "held", "missing_record"),
    ],
    # Keep the existing IDs regardless of how pytest names bytes parameters.
    ids=[
        "reference0-confirmed-already_matches",
        "reference1-confirmed-already_matches",
        "reference2-applied-corrected",
        "reference3-held-stale_revision",
        "reference4-held-missing_record",
        "reference5-held-contradictory_source",
        "reference6-held-unsupported_amount_basis",
        "reference7-held-missing_record",
    ],
)
def test_cli_reconciles_one_target_or_holds_every_record(
    tmp_path: Path,
    reference: bytes,
    status: str,
    code: str,
) -> None:
    target, source, contract, state = files(tmp_path, reference)
    result = CliRunner().invoke(
        app, ["reconcile-csv", str(contract), "--apply", "--state-root", str(state)]
    )
    assert result.stdout, result.output
    receipt = json.loads(result.stdout)
    assert (receipt["status"], receipt["code"]) == (status, code)
    assert target.read_bytes() == (AFTER if status == "applied" else BEFORE)
    assert queue(target) == ([] if status == "applied" else ["I04"])
    assert source.read_bytes() == reference
    if status == "applied":
        digest = receipt["digest"]
        assert receipt["keys"] == [["I04", "USD", "R7"]]
        again = CliRunner().invoke(
            app, ["reconcile-csv", str(contract), "--apply", "--state-root", str(state)]
        )
        assert json.loads(again.stdout)["digest"] == digest
        undo = CliRunner().invoke(app, ["undo-batch", digest, "--state-root", str(state)])
        assert json.loads(undo.stdout)["status"] == "reverted"
        assert target.read_bytes() == BEFORE
        assert queue(target) == ["I04"]


def reconcile(contract: Path, state: Path, *args: str) -> dict:
    result = CliRunner().invoke(
        app, ["reconcile-csv", str(contract), "--state-root", str(state), *args]
    )
    return json.loads(result.stdout)


def test_duplicate_authorization_key_holds_before_write(tmp_path: Path) -> None:
    target, _, contract, state = files(tmp_path, export())
    authorization = contract.read_bytes()
    contract.write_bytes(b'{"issuer": "different-seller", ' + authorization[1:])

    receipt = reconcile(contract, state, "--apply")

    assert (receipt["status"], receipt["code"]) == ("held", "invalid_authorization")
    assert target.read_bytes() == BEFORE


def test_preview_and_source_are_bound_at_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataforge import approved_batch

    target, source, contract, state = files(tmp_path, export())
    preview = reconcile(contract, state)
    assert preview["status"] == "ready"
    assert target.read_bytes() == BEFORE
    expected = ("--apply", "--expect-target-sha256", preview["target_sha256"])
    target.write_bytes(BEFORE + b"\r\n")
    assert reconcile(contract, state, *expected)["code"] == "target_changed"
    target.write_bytes(BEFORE)
    prepare = approved_batch._csv_after_edits

    def replace_source(*args, **kwargs):
        output = prepare(*args, **kwargs)
        source.write_bytes(export("1,020"))
        return output

    monkeypatch.setattr(approved_batch, "_csv_after_edits", replace_source)
    held = reconcile(contract, state, *expected)
    assert held["code"] == "source_changed"
    assert target.read_bytes() == BEFORE
    bypass = CliRunner().invoke(app, ["apply-batch", held["digest"], "--state-root", str(state)])
    assert bypass.exit_code == 1
    assert target.read_bytes() == BEFORE


def test_withdrawn_authorization_before_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataforge import approved_batch

    target, _, contract, state = files(tmp_path, export())
    prepare = approved_batch._csv_after_edits

    def withdraw(*args, **kwargs):
        result = prepare(*args, **kwargs)
        contract.rename(contract.with_suffix(".withdrawn"))
        return result

    monkeypatch.setattr(approved_batch, "_csv_after_edits", withdraw)
    assert reconcile(contract, state, "--apply")["status"] == "held"
    assert target.read_bytes() == BEFORE


def test_interruption_and_guarded_undo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataforge import approved_batch

    target, _, contract, state = files(tmp_path, export())
    atomic_write = approved_batch.atomic_write_bytes

    def lose_write_ack(path, payload):
        atomic_write(path, payload)
        if path == target:
            raise OSError("injected acknowledgement loss")

    monkeypatch.setattr(approved_batch, "atomic_write_bytes", lose_write_ack)
    interrupted = reconcile(contract, state, "--apply")
    assert interrupted["status"] == "unresolved"
    assert target.read_bytes() == AFTER
    index = json.loads(contract.read_text())
    index["authorization_id"] = "fresh-id"
    contract.write_text(json.dumps(index))
    assert reconcile(contract, state, "--apply")["digest"] == interrupted["digest"]
    details = CliRunner().invoke(
        app, ["batch-status", interrupted["digest"], "--state-root", str(state)]
    )
    observed = json.loads(details.stdout)
    assert observed["status"] == "unresolved"
    assert observed["observed_sha256"] == observed["intended_after_sha256"]


def test_undo_refuses_to_overwrite_later_edit(tmp_path: Path) -> None:
    target, _, contract, state = files(tmp_path, export())
    applied = reconcile(contract, state, "--apply")
    changed = AFTER.replace(b"final", b"later")
    target.write_bytes(changed)
    result = CliRunner().invoke(app, ["undo-batch", applied["digest"], "--state-root", str(state)])
    assert result.exit_code == 1
    assert target.read_bytes() == changed


@pytest.mark.parametrize(
    ("source_bytes", "status", "code"),
    [
        (export("1020.00"), "confirmed", "already_matches"),
        (export(), "applied", "corrected"),
        (export(revision="R6"), "held", "stale_revision"),
        (export().replace(b"I01,", b"OTHER,"), "held", "missing_record"),
        (
            export() + b"I04,USD,R7,900,ledger,E2,gross_total_usd_major\r\n",
            "held",
            "contradictory_source",
        ),
    ],
    ids=["equal", "correct", "wrong-revision", "mixed-missing", "conflict"],
)
def test_scoped_mcp_uses_same_authorized_reconciliation(
    tmp_path: Path,
    source_bytes: bytes,
    status: str,
    code: str,
) -> None:
    target, source, contract, state = files(tmp_path, source_bytes)
    receipt = stdio_call(
        target.parent,
        "dataforge_reconcile_csv",
        {"mode": "apply"},
        ["--approval-root", str(state), "--invoice-authorization", str(contract)],
    )
    assert not receipt.isError, receipt.content
    assert receipt.structuredContent is not None
    assert (receipt.structuredContent["status"], receipt.structuredContent["code"]) == (
        status,
        code,
    )
    if status == "applied":
        proof = receipt.structuredContent["invoice_proof"]
        assert proof["keys"] == [["I04", "USD", "R7"]]
        assert proof["result_sha256"] == receipt.structuredContent["result_sha256"]
    else:
        assert "invoice_proof" not in receipt.structuredContent
    assert target.read_bytes() == (AFTER if status == "applied" else BEFORE)
    assert source.read_bytes() == source_bytes
    assert queue(target) == ([] if status == "applied" else ["I04"])


def test_mcp_generic_reference_requires_explicit_mapping_for_apply(tmp_path: Path) -> None:
    target, _, _, _ = files(tmp_path, export(revision="R6"))
    source = target.parent / "stale.csv"
    source.write_bytes(
        b"invoice_id,currency,revision,amount\nI01,USD,R7,100\nI04,USD,R6,102\nI05,USD,R7,103\n"
    )
    args = {"mode": "apply", "path": str(target), "gazetteer_path": str(source)}
    held = stdio_call(target.parent, "dataforge_apply_repairs", args, ["--enable-apply"])
    assert held.isError
    assert "explicit" in str(held.content)
    assert target.read_bytes() == BEFORE
    assert queue(target) == ["I04"]
    explicit = stdio_call(
        target.parent,
        "dataforge_apply_repairs",
        {
            **args,
            "gazetteer_key": ["invoice_id", "currency", "revision"],
            "gazetteer_value": ["amount"],
        },
        ["--enable-apply"],
    )
    assert not explicit.isError
    assert target.read_bytes() == BEFORE


def stdio_call(root: Path, tool: str, inputs: dict, flags: list[str]):
    import asyncio
    import os
    import sys

    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    repo = Path(__file__).resolve().parents[2]
    env = {
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "PYTHONUTF8": "1",
    }
    if not os.environ.get("DATAFORGE_RECONCILE_INSTALLED"):
        env["PYTHONPATH"] = os.pathsep.join([str(repo), str(repo / "dataforge-mcp")])
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-m", "dataforge_mcp.server", "serve", "--allowed-root", str(root), *flags],
        env=env,
        cwd=str(root),
    )

    async def run():
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            if tool == "dataforge_reconcile_csv":
                tools = await session.list_tools()
                assert {t.name for t in tools.tools} == {
                    "dataforge_apply_approved_batch",
                    "dataforge_reconcile_csv",
                }
            return await session.call_tool(tool, inputs)

    return asyncio.run(run())


def test_same_sum_corrections_match_native_snapshot(tmp_path: Path) -> None:
    import sqlite3

    target, source, contract, state = files(tmp_path, export())
    count = 207
    baseline = [
        (f"{i:04}", "USD", "R2", value)
        for i, value in enumerate(["1020", "102", *["100"] * (count - 2)])
    ]
    expected = [(key, cur, rev, amt) for key, cur, rev, amt in baseline]
    expected[0] = (*expected[0][:3], "102")
    expected[1] = (*expected[1][:3], "1020")
    with target.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["invoice_id", "currency", "revision", "amount"])
        writer.writerows(baseline)
    with source.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            ["invoice_id", "currency", "revision", "amount", "issuer", "edition", "amount_basis"]
        )
        writer.writerows(
            [*row, "ledger", "E2", "gross_total_usd_major"] for row in reversed(expected)
        )

    policy = json.loads(contract.read_text())
    policy["source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    contract.write_text(json.dumps(policy), encoding="utf-8")
    before = target.read_bytes()
    assert queue(target) == ["0000"]

    with sqlite3.connect(":memory:") as db:
        for table, rows in (("target", baseline), ("reference", expected)):
            db.execute(
                f"CREATE TABLE {table} (id TEXT, c TEXT, r TEXT, a TEXT, PRIMARY KEY(id,c,r))"
            )
            db.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?)", rows)
        updates = db.execute(
            "SELECT r.a, t.id, t.c, t.r FROM target t JOIN reference r USING (id,c,r) WHERE r.a <> t.a"
        ).fetchall()
        db.executemany("UPDATE target SET a=? WHERE id=? AND c=? AND r=?", updates)
        native_after = db.execute("SELECT * FROM target ORDER BY id").fetchall()

    result = reconcile(contract, state, "--apply")
    assert result["status"] == "applied"
    assert result["keys"] == [["0000", "USD", "R2"], ["0001", "USD", "R2"]]
    with target.open(newline="", encoding="utf-8") as csv_file:
        actual = [tuple(row) for row in list(csv.reader(csv_file))[1:]]
    assert actual == expected == native_after
    assert queue(target) == ["0001"]
    contaminated = actual.copy()
    contaminated[-1] = (*contaminated[-1][:3], "999")
    assert contaminated != expected
    undo = CliRunner().invoke(app, ["undo-batch", result["digest"], "--state-root", str(state)])
    assert undo.exit_code == 0
    assert target.read_bytes() == before
    assert queue(target) == ["0000"]


@pytest.mark.parametrize(
    ("transform", "expected"),
    [
        (lambda raw: raw.replace(b"I04,USD", b"I04,CAD"), "missing_record"),
        (lambda raw: raw.replace(b"I04,USD", b",USD"), "blank_identity"),
        (
            lambda raw: raw + b"I04,USD,R7,102,ledger,E2,gross_total_usd_major\r\n",
            "duplicate_source",
        ),
        (lambda raw: raw.replace(b",E2,", b",E1,"), "stale_edition"),
        (lambda raw: raw.replace(b",102,ledger", b',"10,20",ledger'), "invalid_amount"),
    ],
    ids=["wrong-currency", "blank", "duplicate", "stale-edition", "bad-grouping"],
)
def test_reference_misuse_holds_the_entire_export(tmp_path: Path, transform, expected: str) -> None:
    target, _, contract, state = files(tmp_path, transform(export()))
    assert reconcile(contract, state, "--apply")["code"] == expected
    assert target.read_bytes() == BEFORE


def test_successful_write_requires_matching_target_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataforge import approved_batch

    target, _, contract, state = files(tmp_path, export())
    original_write = approved_batch.atomic_write_bytes

    def corrupt_target(path: Path, payload: bytes) -> None:
        if path == target:
            payload = payload.replace(b"final", b"collateral")
        original_write(path, payload)

    monkeypatch.setattr(approved_batch, "atomic_write_bytes", corrupt_target)
    receipt = reconcile(contract, state, "--apply")
    assert receipt["status"] == "unresolved"
    status = CliRunner().invoke(
        app, ["batch-status", receipt["digest"], "--state-root", str(state)]
    )
    observed = json.loads(status.stdout)
    assert observed["recorded_phase"] == "apply_pending"
    assert observed["observed_sha256"] != observed["intended_after_sha256"]


def test_simultaneous_invocations_share_one_transaction(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from dataforge.invoice_reconciliation import InvoiceSourceAuthorization, reconcile_invoice_csv

    target, _, contract, state = files(tmp_path, export())
    policy = InvoiceSourceAuthorization.load(contract, state_root=state)
    barrier = Barrier(2)

    def run():
        barrier.wait(timeout=5)
        return reconcile_invoice_csv(policy, state_root=state, mode="apply")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(run), pool.submit(run)
        receipts = [first.result(timeout=12), second.result(timeout=12)]
    assert {receipt.code for receipt in receipts} == {"corrected", "already_applied"}
    assert receipts[0].digest == receipts[1].digest
    assert receipts[0].result_sha256 == receipts[1].result_sha256
    assert target.read_bytes() == AFTER
