set -euo pipefail
base=/tmp/report-lab
export PGHOST=$base/socket
for role in engine incumbent recipient observer broker; do
  useradd -M -U "$role"
  install -d -m 700 -o "$role" "$base/$role"
done
install -m 444 experiments/continuity/incumbent.py "$base/incumbent/"
install -m 444 experiments/understanding/maintained.py "$base/incumbent/"
install -m 444 experiments/decision_frontier/rival.py "$base/incumbent/"
install -m 444 experiments/registers/warehouse.py "$base/incumbent/"
chmod 700 "$PWD"
chown root:engine "$base/app"
chmod 750 "$base/app"
for site in "$base/base"/lib/python*/site-packages/reporting_engine; do
  for f in "$site"/{continuity,discovery,derive_text}.py "$site"/__pycache__/{continuity,discovery,derive_text}*.pyc; do
    if test -f "$f"; then chown root:engine "$f"; chmod 640 "$f"; fi
  done
  for f in "$site"/{certify,registry}.py "$site"/__pycache__/{certify,registry}*.pyc; do
    if test -f "$f"; then chmod 600 "$f"; chown root "$f"; fi
  done
  for f in "$site"/understanding/{discover,investigation,search}.py "$site"/understanding/__pycache__/{discover,investigation,search}*.pyc; do
    if test -f "$f"; then chown root:engine "$f"; chmod 640 "$f"; fi
  done
  # Share only the independent service implementation between peer services.
  groupadd readers
  for role in recipient observer broker; do usermod -aG readers "$role"; done
  chown root:readers "$site"/{certify,registry}.py
  chmod 640 "$site"/{certify,registry}.py
  for f in "$site"/understanding/{admission,receiver,registers}.py "$site"/understanding/__pycache__/{admission,receiver,registers}*.pyc; do
    if test -f "$f"; then chown root:readers "$f"; chmod 640 "$f"; fi
  done
done
install -d -o postgres -m 700 "$base/db"
install -d -o postgres -m 755 "$PGHOST"
pg() { (cd /tmp && setpriv --reuid=postgres --regid=postgres --clear-groups "$@"); }
pg initdb -U root -D "$base/db" --auth-local=peer --auth-host=reject >/dev/null
pg pg_ctl -D "$base/db" -l "$base/db/log" -o "-k $PGHOST -h ''" -w start
trap 'pg pg_ctl -D "$base/db" -m fast -w stop' EXIT
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'CREATE ROLE observer LOGIN; CREATE ROLE recipient LOGIN; CREATE ROLE broker LOGIN;'
export PYTHONPATH=experiments/decision_frontier:experiments/learned_receipts:experiments/understanding:experiments/continuity
if [ "$1" = probe ]; then
  python -B -u experiments/registers/probe.py
  set -- practice 2 csv catalog interrupted
fi
python -B -u experiments/registers/lab.py "$@"
