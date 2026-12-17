set -euo pipefail
base=/tmp/assurance
export PGHOST=$base/socket
for role in engine incumbent recipient observer; do
  useradd -M -U "$role"
  install -d -m 700 -o "$role" "$base/$role"
done
install -m 644 experiments/outcome_assurance/native.py "$base/incumbent/native.py"
install -m 644 experiments/outcome_assurance/services.py "$base/services.py"
install -m 644 dataforge/reports/autonomous/calculate.py "$base/calculate.py"
install -m 644 experiments/adaptive_investigation/maintained.py "$base/incumbent/maintained.py"
planner=$(find "$base/env/lib" -path '*/dataforge/reports/investigation/planner.py' -print -quit)
chown engine "$planner"
chmod 400 "$planner"
for pyc in "$(dirname "$planner")"/__pycache__/planner*.pyc; do
  if test -f "$pyc"; then chmod 400 "$pyc"; fi
done
chmod 700 "$PWD"
install -d -o postgres -m 700 "$base/db"
install -d -o postgres -m 755 "$PGHOST"
pg() { (cd /tmp && setpriv --reuid=postgres --regid=postgres --clear-groups "$@"); }
pg initdb -U root -D "$base/db" --auth-local=peer --auth-host=reject >/dev/null
pg pg_ctl -D "$base/db" -l "$base/db/log" -o "-k $PGHOST -h ''" -w start
trap 'pg pg_ctl -D "$base/db" -m fast -w stop' EXIT
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'create role observer login; create role recipient login; create role contestant;
 create role engine login in role contestant; create role incumbent login in role contestant;'
python -u experiments/adaptive_investigation/trial_adaptive.py "$@"
