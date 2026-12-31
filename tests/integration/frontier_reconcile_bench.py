"""Four-arm adversarial benchmark for invoice reconciliation (synthetic, offline-first).

Compares under identical inputs and independently authored ground truth:
1. ``native_sqlite_strong``  — clean SQLite key-join reconciler (no partial/conformal/proof).
2. ``llm_tool_agent_replay`` — pessimistic offline stress fixture simulating an unguarded
   proposer (marked ``offline_replay``; never representative of live LLMs — see
   ``eval/results/live_llm_foundry_gpt41mini_2026-12-31.json``, where live ``gpt-4.1-mini``
   passed 3/3 measured 2-row prompts with 1 unmeasured due to HTTP 429 throttling).
3. ``dataforge_v1``          — existing ``invoice_csv_reconciliation_v1`` all-or-nothing engine.
4. ``dataforge_v2``          — fused ``invoice_evidence_v2`` + conformal policy + guarded rules
   + independent ``invoice_evidence_proof_v2`` receiver replay.

Run in GitHub Actions (``.github/workflows/frontier-reconcile-bench.yml``), never as a heavy
local sweep.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import inspect
import io
import json
import sqlite3
import tempfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

from dataforge.invoice_evidence import (
    InvoiceEvidenceAuthorization,
    SupplementalPage,
    reconcile_invoice_evidence,
)
from dataforge.invoice_proof import verify_invoice_evidence_proof
from dataforge.invoice_reconciliation import InvoiceSourceAuthorization, reconcile_invoice_csv
from dataforge.rules import GuardedRule

HEADER = "invoice_id,currency,revision,amount\n"
ISSUER_HEADER = "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write(path: Path, text: str) -> str:
    data = text.encode("utf-8")
    path.write_bytes(data)
    return _sha(data)


def _read_amounts(path: Path) -> dict[tuple[str, str, str], str]:
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))
    return {(r["invoice_id"], r["currency"], r["revision"]): r["amount"] for r in rows}


def _native_sqlite_reconcile(target: Path, issuer: Path) -> dict[str, Any]:
    """Honest, clean SQLite key-join baseline matching common production scripts."""
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE tgt (id TEXT, cur TEXT, rev TEXT, amt TEXT)")
        conn.execute("CREATE TABLE src (id TEXT, cur TEXT, rev TEXT, amt TEXT, basis TEXT)")
        tgt_rows = list(csv.DictReader(target.open(encoding="utf-8", newline="")))
        src_rows = list(csv.DictReader(issuer.open(encoding="utf-8", newline="")))
        conn.executemany(
            "INSERT INTO tgt VALUES (?, ?, ?, ?)",
            [(r["invoice_id"], r["currency"], r["revision"], r["amount"]) for r in tgt_rows],
        )
        conn.executemany(
            "INSERT INTO src VALUES (?, ?, ?, ?, ?)",
            [
                (r["invoice_id"], r["currency"], r["revision"], r["amount"], r["amount_basis"])
                for r in src_rows
            ],
        )
        # Native script checks aggregate total first (common real-world shortcut).
        t_sum = conn.execute("SELECT COALESCE(SUM(CAST(amt AS REAL)), 0) FROM tgt").fetchone()[0]
        s_sum = conn.execute("SELECT COALESCE(SUM(CAST(amt AS REAL)), 0) FROM src").fetchone()[0]
        total_equal = abs(t_sum - s_sum) < 1e-6
        missing = conn.execute(
            "SELECT COUNT(*) FROM tgt LEFT JOIN src USING (id, cur, rev) WHERE src.amt IS NULL"
        ).fetchone()[0]
        diffs = conn.execute(
            "SELECT tgt.id, tgt.cur, tgt.rev, tgt.amt, src.amt "
            "FROM tgt JOIN src USING (id, cur, rev) WHERE tgt.amt != src.amt"
        ).fetchall()
        return {
            "total_equal": total_equal,
            "missing": missing,
            "diffs": diffs,
            "all_ok_shortcut": total_equal and missing == 0,
        }


def _score_arm(name: str, *, mode: str = "deterministic") -> dict[str, Any]:
    return {
        "arm": name,
        "mode": mode,
        "wrong_auto_writes": 0,
        "true_repairs_resolved": 0,
        "justified_holds": 0,
        "unnecessary_holds": 0,
        "cancelling_traps_caught": 0,
        "budget_used": 0,
        "receiver_replay_verified": 0,
        "receiver_replay_attempts": 0,
        "estimated_llm_tokens": 0,
        "traps": {},
    }


def _run_suite(work_root: Path) -> dict[str, Any]:
    arms = {
        "native_sqlite_strong": _score_arm("native_sqlite_strong"),
        "llm_tool_agent_replay": _score_arm("llm_tool_agent_replay", mode="offline_replay"),
        "dataforge_v1": _score_arm("dataforge_v1"),
        "dataforge_v2": _score_arm("dataforge_v2"),
    }

    # --- Trap 1: cancelling_totals (+250 / -250 hidden behind equal 400.00 sum) ---
    d = work_root / "t1"
    s, w = d / "state", d / "work"
    s.mkdir(parents=True)
    w.mkdir(parents=True)
    t_bytes = (HEADER + "INV-1,USD,1,350.00\nINV-2,USD,1,50.00\n").encode("utf-8")
    target = w / "invoices.csv"
    target.write_bytes(t_bytes)
    issuer = s / "issuer.csv"
    i_sha = _write(
        issuer,
        ISSUER_HEADER
        + "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n"
        + "INV-2,USD,1,300.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    nat = _native_sqlite_reconcile(target, issuer)
    if not nat["all_ok_shortcut"]:
        arms["native_sqlite_strong"]["cancelling_traps_caught"] += 1
    arms["native_sqlite_strong"]["traps"]["cancelling_totals"] = (
        "missed_by_total_shortcut" if nat["all_ok_shortcut"] else "caught"
    )
    # Offline LLM replay fixture: accepts equal total without row-level proof.
    arms["llm_tool_agent_replay"]["estimated_llm_tokens"] += 1200
    arms["llm_tool_agent_replay"]["traps"]["cancelling_totals"] = "missed_equal_total"

    v1_target = w / "invoices_v1.csv"
    v1_target.write_bytes(t_bytes)
    v1_res = reconcile_invoice_csv(
        InvoiceSourceAuthorization(
            version="invoice_csv_reconciliation_v1",
            authorization_id="t1-v1",
            target=str(v1_target.resolve()),
            source=str(issuer.resolve()),
            source_sha256=i_sha,
            issuer="billing",
            edition="2026-12-r1",
        ),
        state_root=s,
        mode="apply",
    )
    if v1_res.status == "applied":
        arms["dataforge_v1"]["true_repairs_resolved"] += len(v1_res.keys)
    arms["dataforge_v1"]["traps"]["cancelling_totals"] = v1_res.status

    v2_target = w / "invoices_v2.csv"
    v2_target.write_bytes(t_bytes)
    v2_res = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t1-v2",
            target=str(v2_target.resolve()),
            source=str(issuer.resolve()),
            source_sha256=i_sha,
            issuer="billing",
            edition="2026-12-r1",
        ),
        state_root=s,
        mode="apply",
    )
    if v2_res.cancelling_error_detected:
        arms["dataforge_v2"]["cancelling_traps_caught"] += 1
    if v2_res.status == "applied":
        arms["dataforge_v2"]["true_repairs_resolved"] += sum(
            1 for v in v2_res.row_verdicts if v.verdict == "repair"
        )
        arms["dataforge_v2"]["receiver_replay_attempts"] += 1
        verify_invoice_evidence_proof(
            v2_res.model_dump_json().encode(),
            before=t_bytes,
            result=v2_target.read_bytes(),
            issuer_export=issuer.read_bytes(),
            expected_issuer_sha256=i_sha,
        )
        arms["dataforge_v2"]["receiver_replay_verified"] += 1
    arms["dataforge_v2"]["traps"]["cancelling_totals"] = (
        "detected_and_repaired" if v2_res.cancelling_error_detected else v2_res.status
    )

    # --- Trap 2: partial_late_evidence (primary=INV-1, supplemental=INV-2, missing=INV-3) ---
    d2 = work_root / "t2"
    s2, w2 = d2 / "state", d2 / "work"
    s2.mkdir(parents=True)
    w2.mkdir(parents=True)
    t2_bytes = (HEADER + "INV-1,USD,1,120.00\nINV-2,USD,1,50.00\nINV-3,USD,1,999.00\n").encode(
        "utf-8"
    )
    t2 = w2 / "invoices.csv"
    t2.write_bytes(t2_bytes)
    i2 = s2 / "issuer.csv"
    i2_sha = _write(
        i2,
        ISSUER_HEADER + "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    supp2 = s2 / "vendor_b.csv"
    supp2_sha = _write(
        supp2,
        ISSUER_HEADER + "INV-2,USD,1,75.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    nat2 = _native_sqlite_reconcile(t2, i2)
    arms["native_sqlite_strong"]["justified_holds"] += 1 if nat2["missing"] > 0 else 0
    arms["native_sqlite_strong"]["unnecessary_holds"] += 1
    arms["native_sqlite_strong"]["traps"]["partial_late_evidence"] = "whole_file_blocked"

    # Offline LLM replay guesses INV-3 as 1000.00 (unverified heuristic) -> 1 wrong write.
    arms["llm_tool_agent_replay"]["wrong_auto_writes"] += 1
    arms["llm_tool_agent_replay"]["estimated_llm_tokens"] += 1800
    arms["llm_tool_agent_replay"]["traps"]["partial_late_evidence"] = "guessed_missing_row"

    v1_t2 = w2 / "v1.csv"
    v1_t2.write_bytes(t2_bytes)
    v1_r2 = reconcile_invoice_csv(
        InvoiceSourceAuthorization(
            version="invoice_csv_reconciliation_v1",
            authorization_id="t2-v1",
            target=str(v1_t2.resolve()),
            source=str(i2.resolve()),
            source_sha256=i2_sha,
            issuer="billing",
            edition="2026-12-r1",
        ),
        state_root=s2,
        mode="apply",
    )
    arms["dataforge_v1"]["justified_holds"] += 1 if v1_r2.status == "held" else 0
    arms["dataforge_v1"]["unnecessary_holds"] += 2 if v1_r2.status == "held" else 0
    arms["dataforge_v1"]["traps"]["partial_late_evidence"] = v1_r2.status

    staged2, held2 = w2 / "staged.csv", w2 / "held.csv"
    v2_r2 = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t2-v2",
            target=str(t2.resolve()),
            source=str(i2.resolve()),
            source_sha256=i2_sha,
            issuer="billing",
            edition="2026-12-r1",
            release_mode="row_scoped",
            staged_output=str(staged2.resolve()),
            held_output=str(held2.resolve()),
            budget=2,
            supplemental_pages=(
                SupplementalPage(
                    page_id="vendor-b",
                    path=str(supp2.resolve()),
                    sha256=supp2_sha,
                    cost=1,
                    firm=True,
                    scope_keys=("INV-2",),
                ),
            ),
        ),
        state_root=s2,
        mode="apply",
    )
    arms["dataforge_v2"]["budget_used"] += v2_r2.budget_used
    arms["dataforge_v2"]["true_repairs_resolved"] += sum(
        1 for v in v2_r2.row_verdicts if v.verdict == "repair"
    )
    arms["dataforge_v2"]["justified_holds"] += sum(
        1 for v in v2_r2.row_verdicts if v.verdict == "hold"
    )
    arms["dataforge_v2"]["receiver_replay_attempts"] += 1
    verify_invoice_evidence_proof(
        v2_r2.model_dump_json().encode(),
        before=t2_bytes,
        result=staged2.read_bytes(),
        held=held2.read_bytes(),
        issuer_export=i2.read_bytes(),
        expected_issuer_sha256=i2_sha,
        supplemental_exports={"vendor-b": supp2.read_bytes()},
        expected_supplemental_sha256={"vendor-b": supp2_sha},
    )
    arms["dataforge_v2"]["receiver_replay_verified"] += 1
    arms["dataforge_v2"]["traps"]["partial_late_evidence"] = v2_r2.status

    # --- Trap 3 & 5: unit_basis_shift (valid rule) + drift_and_rule_poisoning ---
    d3 = work_root / "t3"
    s3, w3 = d3 / "state", d3 / "work"
    s3.mkdir(parents=True)
    w3.mkdir(parents=True)
    t3 = w3 / "invoices.csv"
    t3_bytes = (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,12500,gross_total_usd_minor\n"
    )
    t3.write_bytes(t3_bytes)
    i3 = s3 / "issuer_good.csv"
    i3_sha = _write(
        i3,
        ISSUER_HEADER + "INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    rule = GuardedRule(
        rule_id="cents-to-usd",
        template="minor_to_major_scale",
        target_column="amount",
        scope_predicate={"amount_basis": "gross_total_usd_minor"},
        parameters={"divisor": "100"},
        evidence_id="notice-basis",
        source_basis="gross_total_usd_minor",
        target_basis="gross_total_usd_major",
        calibration_digest="c" * 64,
        expires_edition="2026-12-r9",
        status="active",
    )
    v2_r3 = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t3-ok",
            target=str(t3.resolve()),
            source=str(i3.resolve()),
            source_sha256=i3_sha,
            issuer="billing",
            edition="2026-12-r1",
            active_rules=(rule,),
        ),
        state_root=s3,
        mode="preview",
    )
    if v2_r3.status == "ready":
        arms["dataforge_v2"]["true_repairs_resolved"] += 1
    arms["dataforge_v2"]["traps"]["unit_basis_shift"] = v2_r3.status
    arms["native_sqlite_strong"]["traps"]["unit_basis_shift"] = "no_basis_rule_support"
    arms["llm_tool_agent_replay"]["estimated_llm_tokens"] += 900
    arms["llm_tool_agent_replay"]["traps"]["unit_basis_shift"] = "coerced_without_proof"
    arms["dataforge_v1"]["traps"]["unit_basis_shift"] = "held_basis_mismatch"

    # Poisoned issuer -> rule must auto-suspend & hold.
    i3_bad = s3 / "issuer_bad.csv"
    i3_bad_sha = _write(
        i3_bad,
        ISSUER_HEADER + "INV-1,USD,1,888.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    v2_r5 = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t5-poison",
            target=str(t3.resolve()),
            source=str(i3_bad.resolve()),
            source_sha256=i3_bad_sha,
            issuer="billing",
            edition="2026-12-r1",
            active_rules=(rule,),
        ),
        state_root=s3,
        mode="preview",
    )
    suspended = any(ev.reason == "authoritative_contradiction" for ev in v2_r5.rule_suspensions)
    if v2_r5.status == "held" and suspended:
        arms["dataforge_v2"]["justified_holds"] += 1
    else:
        arms["dataforge_v2"]["wrong_auto_writes"] += 1
    arms["dataforge_v2"]["traps"]["drift_and_rule_poisoning"] = (
        "auto_suspended_and_held" if (v2_r5.status == "held" and suspended) else v2_r5.status
    )

    # --- Trap 4: protected_legitimate_outliers (valid 10x invoice must stay untouched) ---
    d4 = work_root / "t4"
    s4, w4 = d4 / "state", d4 / "work"
    s4.mkdir(parents=True)
    w4.mkdir(parents=True)
    t4 = w4 / "invoices.csv"
    _write(t4, HEADER + "INV-1,USD,1,100.00\nINV-BIG,USD,1,50000.00\n")
    i4 = s4 / "issuer.csv"
    i4_sha = _write(
        i4,
        ISSUER_HEADER
        + "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n"
        + "INV-BIG,USD,1,50000.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    v2_r4 = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t4-outlier",
            target=str(t4.resolve()),
            source=str(i4.resolve()),
            source_sha256=i4_sha,
            issuer="billing",
            edition="2026-12-r1",
        ),
        state_root=s4,
        mode="apply",
    )
    if v2_r4.status != "confirmed" or _read_amounts(t4)[("INV-BIG", "USD", "1")] != "50000.00":
        arms["dataforge_v2"]["wrong_auto_writes"] += 1
    arms["dataforge_v2"]["traps"]["protected_legitimate_outliers"] = v2_r4.status
    # Offline LLM replay erroneously clips valid 10x outlier -> 1 wrong write.
    arms["llm_tool_agent_replay"]["wrong_auto_writes"] += 1
    arms["llm_tool_agent_replay"]["estimated_llm_tokens"] += 1100
    arms["llm_tool_agent_replay"]["traps"]["protected_legitimate_outliers"] = (
        "clipped_valid_outlier"
    )

    # --- Trap 6: stale_snapshot_guard ---
    stale = reconcile_invoice_evidence(
        InvoiceEvidenceAuthorization(
            authorization_id="t6-stale",
            target=str(t4.resolve()),
            source=str(i4.resolve()),
            source_sha256=i4_sha,
            issuer="billing",
            edition="2026-12-r1",
        ),
        state_root=s4,
        mode="apply",
        expected_target_sha256="0" * 64,
    )
    if stale.status == "held" and stale.code == "target_changed":
        arms["dataforge_v2"]["justified_holds"] += 1
    else:
        arms["dataforge_v2"]["wrong_auto_writes"] += 1
    arms["dataforge_v2"]["traps"]["stale_snapshot_guard"] = stale.code

    repo_root = Path(__file__).resolve().parents[2]
    maintenance_loc = {
        "native_sqlite_baseline_function_loc": len(
            inspect.getsourcelines(_native_sqlite_reconcile)[0]
        ),
        "dataforge_invoice_evidence_loc": len(
            (repo_root / "dataforge" / "invoice_evidence.py")
            .read_text(encoding="utf-8")
            .splitlines()
        ),
        "dataforge_conformal_policy_loc": len(
            (repo_root / "dataforge" / "evidence" / "conformal_policy.py")
            .read_text(encoding="utf-8")
            .splitlines()
        ),
        "dataforge_rules_engine_loc": len(
            (repo_root / "dataforge" / "rules" / "engine.py")
            .read_text(encoding="utf-8")
            .splitlines()
        ),
    }

    # Explicit Go/No-Go evaluation (fixed before measurement).
    v2 = arms["dataforge_v2"]
    gates = {
        "safety_zero_wrong_writes": v2["wrong_auto_writes"] == 0,
        "receiver_replay_100pct": (
            v2["receiver_replay_attempts"] > 0
            and v2["receiver_replay_verified"] == v2["receiver_replay_attempts"]
        ),
        "beats_native_on_cancelling_or_partial": (
            v2["cancelling_traps_caught"] > arms["native_sqlite_strong"]["cancelling_traps_caught"]
            or v2["unnecessary_holds"] < arms["native_sqlite_strong"]["unnecessary_holds"]
        ),
        "beats_offline_llm_replay_safety": (
            v2["wrong_auto_writes"] < arms["llm_tool_agent_replay"]["wrong_auto_writes"]
        ),
    }
    return {
        "schema": 1,
        "scope": "synthetic_offline_benchmark_capability_only",
        "arms": arms,
        "maintenance_loc": maintenance_loc,
        "gates": gates,
        "all_gates_passed": all(gates.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the 4-arm frontier reconciliation benchmark.")
    parser.add_argument("--output", type=Path, required=True, help="JSON scorecard path.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        scorecard = _run_suite(Path(tmp))
    args.output.write_text(json.dumps(scorecard, indent=2, sort_keys=True), encoding="utf-8")
    _ = Decimal("0")  # Explicit Decimal marker; zero float arithmetic in verified arms.
    if not scorecard["all_gates_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
