# Candidate dependencies

The candidate targets CPython 3.11 and 3.12 on a standard Ubuntu 24.04 hosted runner. The [3.11](../../scripts/ci/qualification/3.11.txt) and [3.12](../../scripts/ci/qualification/3.12.txt) hash lists cover acquisition for build tools, tests and all editions. Install only the selected edition and its dependencies from the verified wheelhouse. The workflow records wheel hashes, Python versions, runner image, PostgreSQL 16 and LibreOffice versions. The system image and apt package repository may change between runs.

The qualification checks every resolved runtime dependency against its pinned wheel and the active notices in the [PyPI release metadata](https://docs.pypi.org/api/json/). Runtime checks cover the core, four companion packages, the reporting worker with workbook support and the host with standing report dependencies. Each has an isolated installation. The checks exclude system packages, other optional extras, repository-wide alerts and unknown vulnerabilities.

## Compiler and application boundaries

The fixture compiler pairs dbt-duckdb 1.12.0 and dbt-core 1.11.17 with
sqlparse 0.6.1. Use the hash lists above for both Python versions. The
compiler remains outside the operator environment. The fixture writer and
dispatcher must agree on the physical DuckDB format. Qualification rejects
an installed dispatcher containing dbt or sqlparse.

The CI inventory includes the complete uv lock and the dev, Playground and
standard profiles. Both web applications require clean installs and independent
npm audits. Installation of the standard `all` profile excludes training.
For dependency research only, use a disposable environment with
`UV_PROJECT_ENVIRONMENT=/tmp/isolated-research uv sync --locked --extra train`
on a separately authorized hosted machine. Do not load checkpoints.

The [Transformers trust-order fix](https://github.com/huggingface/transformers/commit/cbc1651)
is present in the selected [release source](https://github.com/huggingface/transformers/blob/v5.27.1/src/transformers/generation/utils.py).
The [Accelerate shard-path advisory](https://github.com/advisories/GHSA-4j2p-28q2-5m79)
does not establish a safe loading path. The pinned [implementation](https://github.com/huggingface/accelerate/blob/v1.16.0/src/accelerate/utils/modeling.py)
still uses index-supplied filenames. A clean package scan cannot establish
that arbitrary checkpoint data is safe.

The per-build advisory inventory lists exact acquired filenames, license expressions where supplied by package authors and advisory identifiers. Preserve upstream license files in their wheels. These records do not grant distribution permission or constitute a full license or security audit.
