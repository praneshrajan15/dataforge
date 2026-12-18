set -euo pipefail
base=/tmp/standing
export PGHOST=$base/socket
for role in dfsearch dfnative observer; do
  useradd -M -U "$role"
  install -d -m 700 -o "$role" "$base/$role"
done
install -m 644 experiments/standing_reports/native.py "$base/dfnative/native.py"
install -m 644 experiments/standing_reports/observer.py "$base/observer.py"
install -m 644 dataforge/reports/autonomous/calculate.py "$base/calculate.py"
chmod 700 "$PWD"
install -d -o postgres -m 700 "$base/db"
install -d -o postgres -m 755 "$PGHOST"
pg() { (cd /tmp && setpriv --reuid=postgres --regid=postgres --clear-groups "$@"); }
pg initdb -U root -D "$base/db" --auth-local=peer --auth-host=reject >/dev/null
pg pg_ctl -D "$base/db" -l "$base/db/log" -o "-k $PGHOST -h ''" -w start
trap 'pg pg_ctl -D "$base/db" -m fast -w stop' EXIT
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'create role observer login; create role operator_role;
 create role dfsearch login in role operator_role; create role dfnative login in role operator_role;'
python -u experiments/standing_reports/trial.py "$@"
