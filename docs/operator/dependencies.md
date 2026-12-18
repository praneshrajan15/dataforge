# Candidate dependencies

The candidate targets CPython 3.11 and 3.12 on a standard Ubuntu 24.04 hosted runner. The [3.11](../../scripts/ci/qualification/3.11.txt) and [3.12](../../scripts/ci/qualification/3.12.txt) hash lists cover acquisition for build tools, tests and all editions. Install only the selected edition and its dependencies from the verified wheelhouse. The workflow records wheel hashes, Python versions, runner image, PostgreSQL 16 and LibreOffice versions. The system image and apt package repository may change between runs.

The qualification checks every resolved runtime dependency against its pinned wheel and the active notices in the [PyPI release metadata](https://docs.pypi.org/api/json/). Runtime checks cover the core, four companion packages, the reporting worker with workbook support and the host with standing report dependencies. Each has an isolated installation. The checks exclude system packages, other optional extras, repository-wide alerts and unknown vulnerabilities.

## Compiler exception

The fixture compiler uses dbt-duckdb 1.10.1 with [dbt-core 1.12.0](https://pypi.org/pypi/dbt-core/1.12.0/json). That release requires sqlparse below 0.6.0. The acquired sqlparse 0.5.5 has active advisories, including [GHSA-f2ff-p2ww-7p4p](https://github.com/advisories/GHSA-f2ff-p2ww-7p4p) and [GHSA-cfqr-cjx5-5jcm](https://github.com/advisories/GHSA-cfqr-cjx5-5jcm). The optional adapter and development extras are excluded from the approved environment. Only the isolated fixture generator uses that compiler on bounded project-owned SQL in a disposable network-isolated job. The installed dispatcher test refuses an operator environment containing dbt or sqlparse. Do not use this fixture toolchain with external SQL or user projects.

The per-build advisory inventory lists exact acquired filenames, license expressions where supplied by package authors and advisory identifiers. Preserve upstream license files in their wheels. These records do not grant distribution permission or constitute a full license or security audit.
