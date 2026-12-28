## Summary

- What changed and why:
- Affected surface / caller / edition (check [support.json](docs/operator/support.json)):

## Governance & Safety Checklist

- [ ] **Authority & safety invariant:** No new write authority, skipped safety rule, or silent fallback path.
- [ ] **Receipt truthfulness:** Detected, proposed, accepted, written, held, rejected, and recovered outcomes remain distinct.
- [ ] **Security & supply chain:** Any workflow changes pass `scripts/ci/check_workflows.py`; actions are SHA-pinned; no secrets in URLs/logs/code.
- [ ] **Contracts & docs:** Affected specs, examples, `test_map.json`, and `docs/operator/support.json` updated together where behavior changed.
- [ ] **Test population:** Any change to `eval/results/gate_population.json` reviewed for lost cases and mutation targets.
- [ ] **Recovery:** Write-path changes verified via independent reader and recovery/revert test.

## Verification

- Commands run (and exact revision):
- Skipped, unavailable, or unresolved checks (report explicitly):
