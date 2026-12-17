set -euo pipefail
base=/tmp/report-lab
export PGHOST=$base/socket
for role in engine incumbent integrated recipient observer broker; do
  useradd -M -U "$role"
  install -d -m 700 -o "$role" "$base/$role"
done
install -m 644 experiments/rule_discovery/maintained.py "$base/incumbent/"
install -m 644 packages/reporting-engine/src/reporting_engine/ports.py "$base/incumbent/"
chmod 700 "$PWD"
# Only the host CLI user may read the DataForge installation.
chown root:integrated "$base/app"
chmod 750 "$base/app"
for site in "$base/base"/lib/python*/site-packages/reporting_engine "$base/app"/lib/python*/site-packages/reporting_engine; do
  for f in "$site"/{discovery,derive_text}.py "$site"/__pycache__/{discovery,derive_text}*.pyc; do
    if test -e "$f"; then chown root:engine "$f"; chmod 640 "$f"; fi
  done
done
# Give only the engine users access to their own decision code.
for f in "$base/app"/lib/python*/site-packages/reporting_engine/{discovery,derive_text}.py; do
  chown root:integrated "$f"
done
install -d -o postgres -m 700 "$base/db"
install -d -o postgres -m 755 "$PGHOST"
pg() { (cd /tmp && setpriv --reuid=postgres --regid=postgres --clear-groups "$@"); }
pg initdb -U root -D "$base/db" --auth-local=peer --auth-host=reject >/dev/null
pg pg_ctl -D "$base/db" -l "$base/db/log" -o "-k $PGHOST -h ''" -w start
trap 'pg pg_ctl -D "$base/db" -m fast -w stop' EXIT
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'CREATE ROLE observer LOGIN; CREATE ROLE recipient LOGIN; CREATE ROLE broker LOGIN; CREATE ROLE contestant;
CREATE ROLE engine LOGIN IN ROLE contestant; CREATE ROLE incumbent LOGIN IN ROLE contestant; CREATE ROLE integrated LOGIN IN ROLE contestant;'
python -u experiments/rule_discovery/trial.py "$@"
