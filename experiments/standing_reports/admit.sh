set -eu
ruff check --isolated dataforge/reports/autonomous experiments/standing_reports
python -u experiments/standing_reports/controls.py
if test "$1" = linked; then
  export PYTHONPATH="$PWD:$PWD/experiments/report_repair"
  export PGHOST="$RUNNER_TEMP/pgsocket" PGUSER=lab PGDATABASE=postgres
  mkdir -m 700 "$PGHOST"
  initdb -U lab -D "$RUNNER_TEMP/db" --auth-local=trust --auth-host=reject >/dev/null
  pg_ctl -D "$RUNNER_TEMP/db" -l "$RUNNER_TEMP/pg.log" -o "-k $PGHOST -h ''" -w start
  trap 'pg_ctl -D "$RUNNER_TEMP/db" -m fast -w stop' EXIT
  psql -X -v ON_ERROR_STOP=1 -c 'select version(); create role observer login; create role report_import login; create role report_reader login;'
  psql -X -v ON_ERROR_STOP=1 -f dataforge/reports/receiver.sql
  python -u experiments/report_repair/suite.py
fi
