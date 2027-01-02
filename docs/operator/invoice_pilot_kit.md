# Two-Close External Operator Pilot Kit (`invoice_evidence_v2`)

Use this runbook to run the demand gate in [PRODUCT.md §12](../../PRODUCT.md#12-flagship-focus-and-pre-registered-frontier-gate-2026-12-31):
one real recurring invoice/financial CSV close workflow across **two consecutive
closes** with an independent receiver check and explicit human sign-off.

> **Privacy & authority boundary:** Keep real operational CSVs, authorization
> files, and receipts strictly inside the operator's private environment. Do
> not commit pilot inputs or outputs to GitHub. Start in `row_scoped` mode so
> the original target CSV is never overwritten during the pilot.

## Before Close #1 (Setup Checklist)

1. Identify:
   - **Operator:** owns the close and reviews `held.csv`.
   - **Receiver:** consumes `staged.csv` independently of the operator's state dir.
   - **Authoritative source:** the issuer export (and optional supplemental vendor amendments) whose SHA-256 the operator confirms out of band.
2. Create two separate directories:
   - `$STATE` — private operator directory (`auth.json`, `issuer.csv`, optional supplemental CSVs).
   - `$WORK` — working directory containing the copy of the target CSV (`invoices.csv`), plus outputs `staged.csv` and `held.csv`.
3. Compute exact lowercase SHA-256 digests for `issuer.csv` (and any supplemental pages):
   ```sh
   python -c "import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())" "$STATE/issuer.csv"
   ```
4. Save `$STATE/auth_close1.json`:
   ```json
   {
     "version": "invoice_evidence_v2",
     "authorization_id": "pilot-close-1",
     "target": "/abs/path/work/invoices.csv",
     "source": "/abs/path/state/issuer.csv",
     "source_sha256": "<64-hex-issuer-sha256>",
     "issuer": "<issuer-name>",
     "edition": "<close-1-edition>",
     "amount_basis": "gross_total_usd_major",
     "release_mode": "row_scoped",
     "staged_output": "/abs/path/work/staged.csv",
     "held_output": "/abs/path/work/held.csv",
     "budget": 2,
     "supplemental_pages": []
   }
   ```

## Close #1 — Preview, Stage, Verify Independently

```sh
# 1. Preview (writes nothing; check cancelling_error_detected and row_verdicts)
dataforge reconcile-csv "$STATE/auth_close1.json" --state-root "$STATE" > close1_preview.json

# 2. Stage (original invoices.csv stays byte-identical in row_scoped mode)
dataforge reconcile-csv "$STATE/auth_close1.json" --state-root "$STATE" --apply > close1_receipt.json

# 3. Independent receiver check (no access to $STATE journal required)
dataforge attest verify-invoice close1_receipt.json \
  --before "$WORK/invoices.csv" \
  --data "$WORK/staged.csv" \
  --held "$WORK/held.csv" \
  --issuer-export "$STATE/issuer.csv" \
  --expect-issuer-sha256 "<64-hex-issuer-sha256>"

When a close applied guarded rules, the receipt proof carries those executable
rules. Replay uses them automatically. A receiver who wants to supply the
authorized rules independently may pass `--rules rules.json`.
```

If an operator used `all_or_nothing` mode and needs to roll back:
```sh
dataforge undo-batch "<approved-digest>" --state-root "$STATE"
```

## Close #2 — Compounding & Retention Test

Repeat the exact 3 commands with a fresh `authorization_id` (`pilot-close-2`),
new `edition`, and fresh `source_sha256`. Where Close #1 surfaced a recurring
basis conversion or vendor alias backed by a signed notice, evaluate certifying
a typed rule (`guarded_repair_rule_v1`) on a disjoint held-out slice before
Close #2 — never on Close #2 itself.

## Honest Scorecard (Fill Out After Each Close)

| Metric | Close #1 (Baseline) | Close #1 (DataForge v2) | Close #2 (DataForge v2) |
| --- | --- | --- | --- |
| Total rows processed | | | |
| True repairs resolved | | | |
| Wrong auto-writes (must be `0`) | | | |
| Justified holds (`held.csv`) | | | |
| Unnecessary holds | | | |
| Cancelling-total traps caught | | | |
| Independent receiver replay passed? | | | |
| Active operator minutes (incl. review) | | | |
| Would operator voluntarily run Close #2 / #3? | N/A | | |

## Pilot Exit Criteria

- **Stop & fix immediately** if any wrong auto-write occurs or receiver replay disagrees with the delivered bytes.
- **Demand signal earned** only if the operator voluntarily uses DataForge for Close #2 (and chooses to continue instead of reverting to SQL/Excel).
- **Keep `0.2.0` capability vs. demand claims separate:** report synthetic benchmark metrics strictly as capability evidence, never as willingness to pay.
