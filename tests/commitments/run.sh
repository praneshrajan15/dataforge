#!/bin/bash
set -euo pipefail
# Read interfaces in this process's namespace, independent of the host sysfs mount.
interfaces=$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/self/net/dev)
echo "Isolated interfaces: $interfaces"
test "$interfaces" = lo
test "$GITHUB_ACTIONS" = true
export PGHOST="$RUNNER_TEMP/pgsocket"
export PGDATA="$RUNNER_TEMP/db"
export RESULTS="$RUNNER_TEMP/observations"
export SYNTHETIC_CLUSTER=yes
export PYTHONDONTWRITEBYTECODE=1
mkdir -m 700 "$PGHOST" "$RESULTS"
initdb -D "$PGDATA" --locale=C --encoding=UTF8 --auth-local=trust -U fixture >/dev/null
pg_ctl -D "$PGDATA" -l "$RUNNER_TEMP/postgres.log" -o "-k $PGHOST -c listen_addresses=''" -w start
trap 'pg_ctl -D "$PGDATA" -m fast -w stop' EXIT
psql -X -U fixture -d postgres -v ON_ERROR_STOP=1 <<'SQL'
SELECT version();
CREATE ROLE staff_reader LOGIN;
CREATE ROLE scheduler LOGIN;
CREATE SEQUENCE public.ticket;
GRANT USAGE ON SEQUENCE public.ticket TO scheduler;
SQL
python --version
python -m pip list --disable-pip-version-check
for phase in judge control schedule; do
  case "$phase" in
    judge) name=test_oracle ;;
    control) name=test_early_check ;;
    schedule) name=test_schedule ;;
  esac
  python -m pytest -c /dev/null --confcutdir=. -p no:cacheprovider -v -rs --tb=short \
    "verify.py::$name" --junitxml="$RESULTS/$phase.xml"
done
python check_results.py
