#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/lib/postgresql/16/bin:$PATH"
export PGHOST=127.0.0.1 PGUSER=postgres
data="$(mktemp -d)"
initdb -A trust -U postgres -D "$data" >/dev/null
mkdir -p /tmp/{standing,assurance}/socket
cp dataforge/reports/autonomous/calculate.py /tmp/assurance/calculate.py
pg_ctl -D "$data" -l "$data/server.log" -o "-k $data,/tmp/standing/socket,/tmp/assurance/socket -h 127.0.0.1" start
trap 'pg_ctl -D "$data" stop -m fast' EXIT
for role in observer contestant recipient operator_role; do createuser "$role"; done
for name in synthetic syntheticallocation inquirytest; do createdb "$name"; done
createdb replay
psql -v ON_ERROR_STOP=1 postgresql://postgres@127.0.0.1/replay \
  -c 'CREATE ROLE report_import LOGIN; CREATE ROLE report_reader LOGIN; CREATE ROLE report_control LOGIN;' \
  -f dataforge/reports/receiver.sql -f dataforge/reports/checkpoint.sql -f services/reports/coordination.sql \
  -f tests/reports/cases/vintages/native.sql
for db in notice_cache notice_switch; do
  createdb -h 127.0.0.1 -U postgres "$db"
  psql -X -v ON_ERROR_STOP=1 "postgresql://postgres@127.0.0.1/$db" \
    -f tests/reports/cases/vintages/native.sql -f tests/reports/cases/vintages/notice.sql
done
createdb report_upgrade
psql -X -v ON_ERROR_STOP=1 -d report_upgrade -f dataforge/reports/receiver.sql -f tests/reports/rehearse-upgrade.sql
export REPORT_TEST_DSN=postgresql://report_import@127.0.0.1/replay
export REPORT_READ_DSN=postgresql://report_reader@127.0.0.1/replay
export REPORT_CONTROL_DSN=postgresql://report_control@127.0.0.1/replay
export NOTICE_TEST_DSN=postgresql://report_import@127.0.0.1
export NOTICE_READ_DSN=postgresql://report_reader@127.0.0.1
export OPENBLAS_NUM_THREADS=1 GITHUB_ACTIONS=true
status=0
python -m pytest tests/ --ignore=tests/reports --ignore=tests/integration/test_openenv_core_adapter.py --ignore=tests/unit/test_model_space_contract.py -n 3 --tb=short -q -rs --cov=dataforge --cov-report= --cov-fail-under=0 --junitxml="$RUNNER_TEMP/proof/core.xml" || status=$?
"$RUNNER_TEMP/standard/bin/python" -m pytest tests/integration/test_openenv_core_adapter.py tests/unit/test_model_space_contract.py -q --tb=short -rs --cov=dataforge --cov-append --cov-report= --cov-fail-under=0 --junitxml="$RUNNER_TEMP/proof/extras.xml" || status=$?
python -m pytest tests/reports -o 'python_files=test_*.py authority_cases.py' -q --tb=short -rs --cov=dataforge --cov-append --cov-report=term:skip-covered --cov-report=xml:"$RUNNER_TEMP/proof/coverage.xml" --junitxml="$RUNNER_TEMP/proof/reports.xml"
python -m coverage report --include='dataforge/engine/repair.py,dataforge/transactions/*.py,dataforge/stores/*.py,dataforge/verifier/*.py,dataforge/http/problem.py' --fail-under=88
python - "$RUNNER_TEMP/proof" <<'PY'
import pathlib, sys, xml.etree.ElementTree as ET
for suite in ("core", "extras", "reports"):
    cases = ET.parse(pathlib.Path(sys.argv[1]) / f"{suite}.xml").findall(".//testcase")
    skipped = [case.attrib for case in cases if case.find("skipped") is not None]
    assert cases and not skipped, (suite, skipped)
    if suite == "reports":
        assert sum("authority_cases" in c.get("classname", "") for c in cases) == 3
        notices = [c for c in cases if c.get("name", "").startswith("test_notice_during_import[")]
        assert {c.get("name") for c in notices} == {
            f"test_notice_during_import[{mode}]" for mode in ("cache", "switch")
        }
        for c in notices:
            reads = c.findall("./properties/property[@name='notice']")
            assert reads
            print([read.get("value") for read in reads])
    print(suite, len(cases), "checked")
PY
exit "$status"
