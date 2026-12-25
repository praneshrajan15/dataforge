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

## Temporary source build for development tools

The locked development and `all` environments use Pillow through plotting
and other optional dependencies. Core and `standing` do not require Pillow.
The Playground Python profile is checked for its absence. The lock uses
[Pillow's upstream correction](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08)
for [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).
It is a development snapshot with a fixed archive SHA-256. Use
`libjpeg-dev` and `zlib1g-dev` on the hosted Ubuntu runner before
`uv sync --locked`. An unconstrained pip install of optional extras
can select a different Pillow. The source pin applies to the repository
lock and the explicit requirement used by the release checks.

The PyPI audit cannot identify this snapshot. The inventory checks its
source and installed metadata and queries [OSV](https://google.github.io/osv.dev/post-v1-query/)
for both the exact commit and version. The last published version, 13.0.0,
must still reproduce the advisory in both PyPI and OSV. A new release,
changed baseline, failed query or finding on the pinned source blocks
qualification. Use a fixed PyPI release as soon as available, remove the
temporary source checks and regenerate the lock on a hosted runner.

The browser uses Papa Parse 5.7.2 or later in the 5.x series for CSV input.
The jsdom 31.3 test dependency uses parse5 8.1.1. Use the locked versions
on the project's Node 22 runner. These changes address
[the CSV parsing advisory](https://github.com/advisories/GHSA-2m3w-6mh6-8j3w)
and [the HTML parsing advisory](https://github.com/advisories/GHSA-wp8c-jm64-5g84).
The tooling lock also requires Docutils 0.23.2 or newer for the
[LaTeX](https://github.com/advisories/GHSA-c3cf-rq9c-2hg9) and
[HTML](https://github.com/advisories/GHSA-v94f-35v7-v735) writer corrections.
