# Full Vision Gate

This command verifies a specific set of release, deployment and adoption
milestones from the original roadmap. Frontier autonomous repair also requires
evidence of correct changes in the workflow that receives them.
[Product mission](mission.md)

The original gate includes checks for a retired hosting arrangement. For
current hosted releases, use Azure and verify the deployed revision there.
[Deployment](deployment.md)

To inspect the original milestone gate, run:

```bash
dataforge release full-vision --json
```

The gate checks whether each of the following requirements holds.

- PyPI and TestPyPI publish the final distributions: `dataforge_07`,
  `dataforge_07_mcp`, `dataforge_07_evals`, `dataforge_07_dbt`, and
  `dataforge_07_agent_patterns`.
- `dataforge_07` installs the `dataforge` import namespace and `dataforge` CLI.
- Trusted Publishing, Integrity API publish attestations, and fresh-install
  smoke evidence exist for every package, with workflow URLs, wheel/sdist
  provenance URLs, downloaded artifact SHA-256 verification, expected GitHub
  publisher identity, and stored smoke logs.
- The historical hosting checks look for the original split frontend and
  backend, their CORS binding, and the release SHA.
- `dataforge_07_dbt` has a fresh Python 3.12 `dbt-duckdb` proof with no skipped
  end-to-end test, dry-run/refuse/apply/revert evidence, command logs, and an
  audit artifact.
- The design-partner criteria require consent records and sanitized evidence
  for the Marcus, Priya, Shreya and agent-user paths, including timings,
  trust signals and closure of blocking findings.
- The full Hugging Face model family has manifest-backed public model cards,
  correct upstream license metadata, verifier-passed quality evidence, real
  eval artifacts, and satisfied predecessor dependencies for every planned
  training stage.

The evidence manifests are not placeholders. Every referenced log, consent
record, dbt artifact, eval report, and verifier report must exist under
`docs/evidence/` or as an absolute file path on the verifier machine. Missing
evidence is the correct state until the external event actually happened.

Until this command passes, the project must not claim the full original
DataForge vision is achieved.
