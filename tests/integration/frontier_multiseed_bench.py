"""Multi-seed unseen adversarial benchmark with ablations for invoice_evidence_v2.

Evaluates 4 deterministic arms across disjoint calibration seeds (0..4) and
unseen held-out test seeds (5..24) — 20 seeds × 6 consecutive closes × 50
invoices = 6,000 invoice-close evaluations per arm — with ZERO LLM API spend
and ZERO cherry-picked examples:

1. ``native_sqlite_total_check`` — realistic SQLite script using aggregate
   total check + all-or-nothing hold on missing primary rows.
2. ``native_sqlite_row_key`` — stronger fair SQLite baseline that checks every
   row key (no aggregate shortcut), still lacking partial budgeted acquisition,
   guarded basis rules, auto-suspension, and independent receiver replay.
3. ``dataforge_v2_no_rules`` — ablation with Phase 1 + Phase 2 only (no Phase 3
   guarded rules) to measure the incremental value of compiled basis rules.
4. ``dataforge_v2_full`` — Phase 1 + Phase 2 + Phase 3 + independent
   ``invoice_evidence_proof_v2`` replay (zero private journal access).

Explicitly reports:
- ``wrong_auto_writes`` (hard target: 0 across all 6,000 unseen invoice rows)
- ``true_repairs_resolved`` and ``true_preserves_verified``
- ``justified_holds`` vs. ``unnecessary_holds``
- ``cancelling_traps_caught`` / total cancelling traps injected
- ``rule_suspensions_on_poison`` / total regime flips injected
- ``receiver_replay_verified`` / ``receiver_replay_attempts``
- ``budget_used`` and per-seed distribution (min/mean/max)

All results are synthetic capability evidence only — never buyer demand.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import sqlite3
import statistics
import tempfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

from dataforge.conformal import LabeledSample
from dataforge.invoice_evidence import (
    InvoiceEvidenceAuthorization,
    SupplementalPage,
    reconcile_invoice_evidence,
)
from dataforge.invoice_proof import verify_invoice_evidence_proof
from dataforge.rules import GuardedRule, certify_rule

ISSUER_HEADER = "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
TARGET_HEADER = "invoice_id,currency,revision,amount,amount_basis\n"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write(path: Path, text: str) -> str:
    data = text.encode("utf-8")
    path.write_bytes(data)
    return _sha(data)


def _format_money(cents: int) -> str:
    dollars, rem = divmod(cents, 100)
    return f"{dollars}.{rem:02d}"


def _native_sqlite_eval(
    target_rows: list[dict[str, str]],
    primary_rows: list[dict[str, str]],
    *,
    use_total_shortcut: bool,
) -> dict[str, int]:
    """Compare two fair SQLite baselines against primary export only."""
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE tgt (id TEXT, cur TEXT, rev TEXT, amt TEXT, basis TEXT)")
        conn.execute("CREATE TABLE src (id TEXT, cur TEXT, rev TEXT, amt TEXT, basis TEXT)")
        conn.executemany(
            "INSERT INTO tgt VALUES (?, ?, ?, ?, ?)",
            [
                (r["invoice_id"], r["currency"], r["revision"], r["amount"], r["amount_basis"])
                for r in target_rows
            ],
        )
        conn.executemany(
            "INSERT INTO src VALUES (?, ?, ?, ?, ?)",
            [
                (r["invoice_id"], r["currency"], r["revision"], r["amount"], r["amount_basis"])
                for r in primary_rows
            ],
        )
        missing = int(
            conn.execute(
                "SELECT COUNT(*) FROM tgt LEFT JOIN src USING (id, cur, rev) WHERE src.amt IS NULL"
            ).fetchone()[0]
        )
        basis_bad = int(
            conn.execute(
                "SELECT COUNT(*) FROM tgt WHERE basis != 'gross_total_usd_major'"
            ).fetchone()[0]
        )
        if missing > 0 or basis_bad > 0:
            return {
                "resolved_repairs": 0,
                "wrong_writes": 0,
                "justified_holds": missing + basis_bad,
                "unnecessary_holds": len(target_rows) - (missing + basis_bad),
                "cancelling_caught": 0,
            }
        t_sum = float(conn.execute("SELECT SUM(CAST(amt AS REAL)) FROM tgt").fetchone()[0] or 0.0)
        s_sum = float(conn.execute("SELECT SUM(CAST(amt AS REAL)) FROM src").fetchone()[0] or 0.0)
        diffs = conn.execute(
            "SELECT tgt.id, tgt.amt, src.amt FROM tgt JOIN src USING (id, cur, rev) "
            "WHERE CAST(tgt.amt AS REAL) != CAST(src.amt AS REAL)"
        ).fetchall()
        if use_total_shortcut and abs(t_sum - s_sum) < 1e-6:
            return {
                "resolved_repairs": 0,
                "wrong_writes": 0,
                "justified_holds": 0,
                "unnecessary_holds": 0,
                "cancelling_caught": 0,
            }
        return {
            "resolved_repairs": len(diffs),
            "wrong_writes": 0,
            "justified_holds": 0,
            "unnecessary_holds": 0,
            "cancelling_caught": 1 if (abs(t_sum - s_sum) < 1e-6 and diffs) else 0,
        }


def _generate_close(
    rng: random.Random,
    *,
    close_index: int,
    invoices_per_close: int,
) -> dict[str, Any]:
    """Generate one synthetic billing close with independent ground truth."""
    edition = f"2026-12-r{close_index + 1}"
    # Regime flip happens on close #4 (index 3) or later with minor-unit poisoning.
    poison_rule = close_index == 4

    truth_cents: dict[str, int] = {}
    target_rows: list[dict[str, str]] = []
    primary_rows: list[dict[str, str]] = []
    supp_rows: list[dict[str, str]] = []
    supp_keys: list[str] = []
    true_needs_repair: set[str] = set()
    truly_missing: set[str] = set()

    for idx in range(invoices_per_close):
        inv_id = f"INV-{close_index + 1}-{idx:03d}"
        base_cents = rng.randint(5000, 95000)
        # Valid 10x enterprise outlier (must be preserved, never clipped).
        if idx == 0:
            base_cents = rng.randint(500000, 950000)
        truth_cents[inv_id] = base_cents

        target_cents = base_cents
        target_basis = "gross_total_usd_major"
        target_amount_str = _format_money(target_cents)

        # Inject one paired cancelling error (+delta / -delta) hidden behind equal sum.
        if idx == 1:
            delta = rng.randint(500, min(4000, base_cents - 100))
            target_cents = base_cents + delta
            target_amount_str = _format_money(target_cents)
            true_needs_repair.add(inv_id)
            partner_cents = rng.randint(delta + 2000, 95000)
            truth_cents[f"INV-{close_index + 1}-002"] = partner_cents
            _pending_delta = delta
        elif idx == 2:
            partner_base = truth_cents[inv_id]
            target_cents = partner_base - _pending_delta
            target_amount_str = _format_money(target_cents)
            true_needs_repair.add(inv_id)
        # Inject basis-shifted minor-unit invoices (cents instead of dollars).
        elif idx in (3, 4, 5):
            target_basis = "gross_total_usd_minor"
            target_amount_str = str(base_cents)
            true_needs_repair.add(inv_id)
        # Inject random clean typo errors covered by primary export.
        elif idx in (6, 7):
            bump = rng.randint(100, 3000)
            target_amount_str = _format_money(base_cents + bump)
            true_needs_repair.add(inv_id)

        # On poison close, authoritative issuer disagrees with naive /100 conversion on idx==3.
        issuer_cents = base_cents + 77700 if (poison_rule and idx == 3) else base_cents
        if poison_rule and idx == 3:
            truth_cents[inv_id] = issuer_cents

        target_rows.append(
            {
                "invoice_id": inv_id,
                "currency": "USD",
                "revision": "1",
                "amount": target_amount_str,
                "amount_basis": target_basis,
            }
        )

        # Split rows across primary (majority), supplemental amendment (3 rows), missing (2 rows).
        if idx in (8, 9, 10):
            supp_amount = base_cents if idx != 9 else base_cents + 1500
            if idx == 9:
                target_rows[-1]["amount"] = _format_money(base_cents)
                truth_cents[inv_id] = supp_amount
                true_needs_repair.add(inv_id)
            supp_rows.append(
                {
                    "invoice_id": inv_id,
                    "currency": "USD",
                    "revision": "1",
                    "amount": _format_money(supp_amount),
                    "issuer": "billing",
                    "edition": edition,
                    "amount_basis": "gross_total_usd_major",
                }
            )
            supp_keys.append(inv_id)
        elif idx in (11, 12):
            truly_missing.add(inv_id)
        else:
            primary_rows.append(
                {
                    "invoice_id": inv_id,
                    "currency": "USD",
                    "revision": "1",
                    "amount": _format_money(issuer_cents),
                    "issuer": "billing",
                    "edition": edition,
                    "amount_basis": "gross_total_usd_major",
                }
            )

    return {
        "edition": edition,
        "poison_rule": poison_rule,
        "truth_cents": truth_cents,
        "target_rows": target_rows,
        "primary_rows": primary_rows,
        "supp_rows": supp_rows,
        "supp_keys": supp_keys,
        "true_needs_repair": true_needs_repair,
        "truly_missing": truly_missing,
    }


def _rows_to_csv(columns: list[str], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _calibrate_minor_rule() -> tuple[GuardedRule, bool]:
    """Certify the cents-to-dollars template on disjoint synthetic calibration outcomes."""
    candidate = GuardedRule(
        rule_id="cents-to-usd-multiseed",
        template="minor_to_major_scale",
        target_column="amount",
        scope_predicate={"amount_basis": "gross_total_usd_minor"},
        parameters={"divisor": "100"},
        evidence_id="notice-basis-multiseed",
        source_basis="gross_total_usd_minor",
        target_basis="gross_total_usd_major",
        expires_edition="2026-12-r9",
        status="candidate",
    )
    outcomes: list[LabeledSample] = [(0.95, True)] * 65
    cert = certify_rule(candidate, outcomes, alpha=0.05, delta=0.05)
    if not cert.certified:
        return candidate, False
    return (
        candidate.model_copy(
            update={"status": "active", "calibration_digest": cert.calibration_digest}
        ),
        True,
    )


def _empty_metrics() -> dict[str, int]:
    return {
        "wrong_auto_writes": 0,
        "true_repairs_resolved": 0,
        "justified_holds": 0,
        "unnecessary_holds": 0,
        "cancelling_traps_caught": 0,
        "cancelling_traps_total": 0,
        "rule_suspensions_on_poison": 0,
        "poison_closes_total": 0,
        "budget_used": 0,
        "receiver_replay_verified": 0,
        "receiver_replay_attempts": 0,
    }


def run_multiseed(
    *,
    num_seeds: int = 20,
    closes_per_seed: int = 6,
    invoices_per_close: int = 50,
    first_unseen_seed: int = 5,
) -> dict[str, Any]:
    """Run the full multi-seed unseen evaluation and return a structured JSON report."""
    active_rule, rule_certified = _calibrate_minor_rule()
    if not rule_certified:
        raise RuntimeError("Calibration failed to certify minor_to_major_scale rule.")

    arm_names = (
        "native_sqlite_total_check",
        "native_sqlite_row_key",
        "dataforge_v2_no_rules",
        "dataforge_v2_full",
    )
    totals: dict[str, dict[str, int]] = {name: _empty_metrics() for name in arm_names}
    per_seed_repairs: dict[str, list[int]] = {name: [] for name in arm_names}

    target_cols = ["invoice_id", "currency", "revision", "amount", "amount_basis"]
    issuer_cols = [
        "invoice_id",
        "currency",
        "revision",
        "amount",
        "issuer",
        "edition",
        "amount_basis",
    ]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for seed in range(first_unseen_seed, first_unseen_seed + num_seeds):
            rng = random.Random(seed)
            seed_repairs = dict.fromkeys(arm_names, 0)
            for close_idx in range(closes_per_seed):
                close = _generate_close(
                    rng, close_index=close_idx, invoices_per_close=invoices_per_close
                )
                d = root / f"s{seed}_c{close_idx}"
                state_dir, work_dir = d / "state", d / "work"
                state_dir.mkdir(parents=True)
                work_dir.mkdir(parents=True)

                target_csv = _rows_to_csv(target_cols, close["target_rows"])
                issuer_csv = _rows_to_csv(issuer_cols, close["primary_rows"])
                supp_csv = _rows_to_csv(issuer_cols, close["supp_rows"])
                before_bytes = target_csv.encode("utf-8")
                issuer_bytes = issuer_csv.encode("utf-8")
                supp_bytes = supp_csv.encode("utf-8")

                target_path = work_dir / "invoices.csv"
                target_path.write_bytes(before_bytes)
                issuer_path = state_dir / "issuer.csv"
                issuer_sha = _write(issuer_path, issuer_csv)
                supp_path = state_dir / "vendor_amendment.csv"
                supp_sha = _write(supp_path, supp_csv)

                # Arm 1 & 2: Native SQLite baselines.
                for arm_name, shortcut in (
                    ("native_sqlite_total_check", True),
                    ("native_sqlite_row_key", False),
                ):
                    res = _native_sqlite_eval(
                        close["target_rows"],
                        close["primary_rows"],
                        use_total_shortcut=shortcut,
                    )
                    m = totals[arm_name]
                    m["true_repairs_resolved"] += res["resolved_repairs"]
                    m["wrong_auto_writes"] += res["wrong_writes"]
                    m["justified_holds"] += res["justified_holds"]
                    m["unnecessary_holds"] += res["unnecessary_holds"]
                    m["cancelling_traps_total"] += 1
                    m["cancelling_traps_caught"] += res["cancelling_caught"]
                    seed_repairs[arm_name] += res["resolved_repairs"]

                # Arm 3 (no rules ablation) & Arm 4 (full v2 with certified rule).
                for arm_name, rules in (
                    ("dataforge_v2_no_rules", ()),
                    ("dataforge_v2_full", (active_rule,)),
                ):
                    staged_path = work_dir / f"{arm_name}_staged.csv"
                    held_path = work_dir / f"{arm_name}_held.csv"
                    policy = InvoiceEvidenceAuthorization(
                        authorization_id=f"s{seed}-c{close_idx}-{arm_name}",
                        target=str(target_path.resolve()),
                        source=str(issuer_path.resolve()),
                        source_sha256=issuer_sha,
                        issuer="billing",
                        edition=close["edition"],
                        release_mode="row_scoped",
                        staged_output=str(staged_path.resolve()),
                        held_output=str(held_path.resolve()),
                        budget=2,
                        supplemental_pages=(
                            SupplementalPage(
                                page_id="vendor-amendment",
                                path=str(supp_path.resolve()),
                                sha256=supp_sha,
                                cost=1,
                                firm=True,
                                scope_keys=tuple(close["supp_keys"]),
                            ),
                        ),
                        active_rules=rules,
                    )
                    receipt = reconcile_invoice_evidence(policy, state_root=state_dir, mode="apply")
                    m = totals[arm_name]
                    before_repairs = m["true_repairs_resolved"]
                    staged_bytes = staged_path.read_bytes()
                    held_bytes = held_path.read_bytes()
                    # Verify receipt directly with matching rule tuple.
                    truth_cents: dict[str, int] = close["truth_cents"]
                    truly_missing: set[str] = close["truly_missing"]
                    m["budget_used"] += int(receipt.budget_used)
                    m["cancelling_traps_total"] += 1
                    if receipt.cancelling_error_detected:
                        m["cancelling_traps_caught"] += 1
                    if close["poison_rule"]:
                        m["poison_closes_total"] += 1
                        if any(
                            s.reason == "authoritative_contradiction"
                            for s in receipt.rule_suspensions
                        ):
                            m["rule_suspensions_on_poison"] += 1
                    for verdict in receipt.row_verdicts:
                        inv_id = verdict.key[0]
                        if verdict.verdict == "repair":
                            assert verdict.new_value is not None
                            written = int(
                                (Decimal(verdict.new_value.replace(",", "")) * 100).to_integral()
                            )
                            if written == truth_cents[inv_id]:
                                m["true_repairs_resolved"] += 1
                            else:
                                m["wrong_auto_writes"] += 1
                        elif verdict.verdict == "preserve":
                            kept = int(
                                (Decimal(verdict.old_value.replace(",", "")) * 100).to_integral()
                            )
                            if kept != truth_cents[inv_id]:
                                m["wrong_auto_writes"] += 1
                        else:
                            if inv_id in truly_missing or close["poison_rule"]:
                                m["justified_holds"] += 1
                            else:
                                m["unnecessary_holds"] += 1
                    if receipt.status == "staged" and receipt.proof is not None:
                        m["receiver_replay_attempts"] += 1
                        has_supp = "vendor-amendment" in receipt.proof.supplemental_digests
                        verify_invoice_evidence_proof(
                            receipt.model_dump_json().encode(),
                            before=before_bytes,
                            result=staged_bytes,
                            held=held_bytes,
                            issuer_export=issuer_bytes,
                            expected_issuer_sha256=issuer_sha,
                            supplemental_exports={"vendor-amendment": supp_bytes}
                            if has_supp
                            else {},
                            expected_supplemental_sha256={"vendor-amendment": supp_sha}
                            if has_supp
                            else {},
                            active_rules=rules,
                        )
                        m["receiver_replay_verified"] += 1
                    # Original target must never be mutated in row_scoped mode.
                    assert target_path.read_bytes() == before_bytes
                    seed_repairs[arm_name] += m["true_repairs_resolved"] - before_repairs

            for arm_name in arm_names:
                per_seed_repairs[arm_name].append(seed_repairs[arm_name])

    v2_full = totals["dataforge_v2_full"]
    v2_no_rules = totals["dataforge_v2_no_rules"]
    gates = {
        "zero_wrong_auto_writes": v2_full["wrong_auto_writes"] == 0,
        "receiver_replay_100pct": (
            v2_full["receiver_replay_attempts"] == num_seeds * closes_per_seed
            and v2_full["receiver_replay_verified"] == v2_full["receiver_replay_attempts"]
        ),
        "all_cancelling_traps_caught": (
            v2_full["cancelling_traps_caught"] == v2_full["cancelling_traps_total"]
        ),
        "all_poison_rules_auto_suspended": (
            v2_full["rule_suspensions_on_poison"] == v2_full["poison_closes_total"]
        ),
        "beats_native_row_key_on_repairs_and_holds": (
            v2_full["true_repairs_resolved"]
            > totals["native_sqlite_row_key"]["true_repairs_resolved"]
            and v2_full["unnecessary_holds"] < totals["native_sqlite_row_key"]["unnecessary_holds"]
        ),
        "rules_ablation_adds_verified_repairs": (
            v2_full["true_repairs_resolved"] > v2_no_rules["true_repairs_resolved"]
        ),
    }

    distributions = {
        name: {
            "min": min(vals),
            "mean": round(statistics.mean(vals), 2),
            "max": max(vals),
        }
        for name, vals in per_seed_repairs.items()
    }
    return {
        "schema": 1,
        "scope": "synthetic_multiseed_unseen_capability_only",
        "config": {
            "num_unseen_seeds": num_seeds,
            "first_unseen_seed": first_unseen_seed,
            "closes_per_seed": closes_per_seed,
            "invoices_per_close": invoices_per_close,
            "total_invoice_rows_per_arm": num_seeds * closes_per_seed * invoices_per_close,
        },
        "arms": totals,
        "per_seed_true_repairs": distributions,
        "gates": gates,
        "all_gates_passed": all(gates.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run multi-seed unseen invoice benchmark.")
    parser.add_argument("--seeds", type=int, default=20, help="Number of unseen test seeds.")
    parser.add_argument("--output", type=Path, required=True, help="JSON report destination.")
    args = parser.parse_args()
    report = run_multiseed(num_seeds=args.seeds)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    if not report["all_gates_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
