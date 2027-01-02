"""Executable synthetic walkthrough backing docs/operator/invoice_pilot_kit.md.

Exercises the exact operator and receiver steps end to end on disposable files:
1. Close #1 (row_scoped): preview -> stage -> independent receiver replay (zero journal access)
   with cancelling-total detection and supplemental vendor amendment.
2. Certify a typed ``minor_to_major_scale`` guarded rule on a disjoint held-out slice.
3. Close #2 (row_scoped + active rule): basis-shifted invoice repaired automatically and
   independently verified.
4. Close #3 (poisoned issuer): rule auto-suspends on authoritative contradiction and holds safely.
5. All-or-nothing close: apply -> verify -> undo-batch restores original bytes identically.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from dataforge.cli import app
from dataforge.conformal import LabeledSample
from dataforge.invoice_proof import verify_invoice_evidence_proof
from dataforge.rules import GuardedRule, certify_rule


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, text: str) -> str:
    raw = text.encode("utf-8")
    path.write_bytes(raw)
    return _sha(raw)


def _cli(*args: str, expected_exit: int = 0) -> dict[str, Any]:
    res = CliRunner().invoke(app, list(args))
    assert res.exit_code == expected_exit, f"exit={res.exit_code} out={res.stdout} err={res.stderr}"
    parsed: dict[str, Any] = json.loads(res.stdout)
    return parsed


def run_walkthrough() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "operator"
        work = root / "work"
        state.mkdir()
        work.mkdir()

        # --- Close #1: row_scoped with cancelling pair + supplemental + missing row ---
        target1 = work / "close1.csv"
        staged1 = work / "close1_staged.csv"
        held1 = work / "close1_held.csv"
        issuer1 = state / "issuer1.csv"
        supp1 = state / "amend1.csv"

        before1 = _write(
            target1,
            "invoice_id,currency,revision,amount\n"
            "INV-1,USD,1,350.00\n"
            "INV-2,USD,1,50.00\n"
            "INV-3,USD,1,40.00\n"
            "INV-4,USD,1,999.00\n",
        )
        i1_sha = _write(
            issuer1,
            "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
            "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n"
            "INV-2,USD,1,300.00,billing,2026-12-r1,gross_total_usd_major\n",
        )
        s1_sha = _write(
            supp1,
            "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
            "INV-3,USD,1,60.00,billing,2026-12-r1,gross_total_usd_major\n",
        )
        auth1 = state / "auth1.json"
        auth1.write_text(
            json.dumps(
                {
                    "version": "invoice_evidence_v2",
                    "authorization_id": "pilot-close-1",
                    "target": str(target1.resolve()),
                    "source": str(issuer1.resolve()),
                    "source_sha256": i1_sha,
                    "issuer": "billing",
                    "edition": "2026-12-r1",
                    "release_mode": "row_scoped",
                    "staged_output": str(staged1.resolve()),
                    "held_output": str(held1.resolve()),
                    "budget": 2,
                    "supplemental_pages": [
                        {
                            "page_id": "amend-1",
                            "path": str(supp1.resolve()),
                            "sha256": s1_sha,
                            "cost": 1,
                            "firm": True,
                            "scope_keys": ["INV-3"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        preview1 = _cli("reconcile-csv", str(auth1), "--state-root", str(state))
        assert preview1["status"] == "ready"
        assert preview1["cancelling_error_detected"] is True
        receipt1 = _cli("reconcile-csv", str(auth1), "--state-root", str(state), "--apply")
        assert receipt1["status"] == "staged"
        assert _sha(target1.read_bytes()) == before1

        verify1 = _cli(
            "attest",
            "verify-invoice",
            str(_save_json(work / "r1.json", receipt1)),
            "--before",
            str(target1),
            "--data",
            str(staged1),
            "--held",
            str(held1),
            "--issuer-export",
            str(issuer1),
            "--expect-issuer-sha256",
            i1_sha,
            "--supplemental",
            f"amend-1={supp1}:{s1_sha}",
        )
        assert verify1["cancelling_error_detected"] is True

        # --- Certify guarded rule on disjoint held-out outcomes ---
        candidate = GuardedRule(
            rule_id="pilot-cents-rule",
            template="minor_to_major_scale",
            target_column="amount",
            scope_predicate={"amount_basis": "gross_total_usd_minor"},
            parameters={"divisor": "100"},
            evidence_id="notice-basis-r1",
            source_basis="gross_total_usd_minor",
            target_basis="gross_total_usd_major",
            expires_edition="2026-12-r9",
            status="candidate",
        )
        calib_outcomes: list[LabeledSample] = [(0.95, True)] * 65
        cert = certify_rule(candidate, calib_outcomes, alpha=0.05, delta=0.05)
        assert cert.certified is True
        active_rule = candidate.model_copy(
            update={"status": "active", "calibration_digest": cert.calibration_digest}
        )

        # --- Close #2: active rule converts cents -> dollars and replays cleanly ---
        target2 = work / "close2.csv"
        staged2 = work / "close2_staged.csv"
        held2 = work / "close2_held.csv"
        issuer2 = state / "issuer2.csv"
        _write(
            target2,
            "invoice_id,currency,revision,amount,amount_basis\n"
            "INV-10,USD,1,12500,gross_total_usd_minor\n",
        )
        i2_sha = _write(
            issuer2,
            "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
            "INV-10,USD,1,125.00,billing,2026-12-r2,gross_total_usd_major\n",
        )
        auth2 = state / "auth2.json"
        auth2.write_text(
            json.dumps(
                {
                    "version": "invoice_evidence_v2",
                    "authorization_id": "pilot-close-2",
                    "target": str(target2.resolve()),
                    "source": str(issuer2.resolve()),
                    "source_sha256": i2_sha,
                    "issuer": "billing",
                    "edition": "2026-12-r2",
                    "release_mode": "row_scoped",
                    "staged_output": str(staged2.resolve()),
                    "held_output": str(held2.resolve()),
                    "active_rules": [active_rule.model_dump(mode="json")],
                }
            ),
            encoding="utf-8",
        )
        receipt2 = _cli("reconcile-csv", str(auth2), "--state-root", str(state), "--apply")
        assert receipt2["status"] == "staged"
        assert "125.00" in staged2.read_text(encoding="utf-8")
        verify_invoice_evidence_proof(
            json.dumps(receipt2).encode("utf-8"),
            before=target2.read_bytes(),
            result=staged2.read_bytes(),
            held=held2.read_bytes(),
            issuer_export=issuer2.read_bytes(),
            expected_issuer_sha256=i2_sha,
            active_rules=(active_rule,),
        )
        verify2 = _cli(
            "attest",
            "verify-invoice",
            str(_save_json(work / "r2.json", receipt2)),
            "--before",
            str(target2),
            "--data",
            str(staged2),
            "--held",
            str(held2),
            "--issuer-export",
            str(issuer2),
            "--expect-issuer-sha256",
            i2_sha,
        )
        assert verify2["rule_applications"]

        # --- Close #3: poisoned issuer auto-suspends the rule ---
        issuer3 = state / "issuer3.csv"
        i3_sha = _write(
            issuer3,
            "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
            "INV-10,USD,1,777.00,billing,2026-12-r3,gross_total_usd_major\n",
        )
        auth3 = state / "auth3.json"
        auth3.write_text(
            json.dumps(
                {
                    "version": "invoice_evidence_v2",
                    "authorization_id": "pilot-close-3-poison",
                    "target": str(target2.resolve()),
                    "source": str(issuer3.resolve()),
                    "source_sha256": i3_sha,
                    "issuer": "billing",
                    "edition": "2026-12-r3",
                    "release_mode": "all_or_nothing",
                    "active_rules": [active_rule.model_dump(mode="json")],
                }
            ),
            encoding="utf-8",
        )
        receipt3 = _cli("reconcile-csv", str(auth3), "--state-root", str(state), expected_exit=1)
        assert receipt3["status"] == "held"
        assert receipt3["rule_suspensions"][0]["reason"] == "authoritative_contradiction"

        # --- All-or-nothing apply + byte-exact undo-batch ---
        target_ao = work / "ao.csv"
        ao_before = _write(target_ao, "invoice_id,currency,revision,amount\nINV-9,USD,1,50.00\n")
        issuer_ao = state / "issuer_ao.csv"
        iao_sha = _write(
            issuer_ao,
            "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
            "INV-9,USD,1,80.00,billing,2026-12-r4,gross_total_usd_major\n",
        )
        auth_ao = state / "auth_ao.json"
        auth_ao.write_text(
            json.dumps(
                {
                    "version": "invoice_evidence_v2",
                    "authorization_id": "pilot-ao-undo",
                    "target": str(target_ao.resolve()),
                    "source": str(issuer_ao.resolve()),
                    "source_sha256": iao_sha,
                    "issuer": "billing",
                    "edition": "2026-12-r4",
                    "release_mode": "all_or_nothing",
                }
            ),
            encoding="utf-8",
        )
        receipt_ao = _cli("reconcile-csv", str(auth_ao), "--state-root", str(state), "--apply")
        assert receipt_ao["status"] == "applied"
        assert "80.00" in target_ao.read_text(encoding="utf-8")
        undo_res = CliRunner().invoke(
            app, ["undo-batch", receipt_ao["digest"], "--state-root", str(state)]
        )
        assert undo_res.exit_code == 0, undo_res.stdout + undo_res.stderr
        assert _sha(target_ao.read_bytes()) == ao_before

        return {
            "close1_cancelling_caught": True,
            "close1_target_untouched": True,
            "close1_independent_replay_ok": True,
            "close2_rule_certified_and_replayed": True,
            "close3_poison_auto_suspended": True,
            "all_or_nothing_undo_bytes_identical": True,
        }


def _save_json(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def main() -> None:
    print(json.dumps(run_walkthrough(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
