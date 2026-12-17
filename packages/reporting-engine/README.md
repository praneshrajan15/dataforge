# DataForge reporting engine

This development package runs only in the disposable synthetic reporting lab.
Build it from this directory with Python 3.11 or 3.12. Install the workbook
extra for XLSX. The lab supplies PostgreSQL, LibreOffice Calc, Python UNO,
signed fixtures and a separate local account for each service.

`reporting-engine activate /tmp/report-lab/demoengine` records one signed
mandate before publication. Use `follow` with the same workspace to reconcile
and process new editions. Use `--once` for a single pass. Read-only commands
include `discover`, `explain`, `impact`, `coverage`, `status` and `verify`.
The DataForge host exposes the same actions under `dataforge report autonomous`
when this package is installed.

The supported family uses two chronologically ordered dates, integral amounts
in units or hundredths, one effective date and a possible exemption. Reports
include ranges when permitted interpretations disagree. A range does not
authorize treating either endpoint as a settled amount. A complete reader
history may include such ranges and overdue observations.

See the rule discovery workflow for the isolated setup and independent reader
checks. The experiment does not accept live service endpoints or customer data.
