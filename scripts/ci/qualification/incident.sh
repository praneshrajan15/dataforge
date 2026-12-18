# A single deterministic operator incident. Reuse only the isolated database setup.
set -euo pipefail
sed '/^PYTHONPATH=/,$d' experiments/understanding/isolate.sh > /tmp/report-lab/setup.sh
source /tmp/report-lab/setup.sh
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'CREATE ROLE report_import LOGIN; CREATE ROLE report_reader LOGIN; CREATE ROLE report_control LOGIN;'
createdb report_upgrade
printf 'fixture root report_import\nfixture root report_reader\n' >> "$base/db/pg_ident.conf"
sed -i '1ilocal report_upgrade report_import,report_reader peer map=fixture' "$base/db/pg_hba.conf"
pg pg_ctl -D "$base/db" -m fast -w restart -l "$base/db/log"
psql -X -v ON_ERROR_STOP=1 -d report_upgrade -f dataforge/reports/receiver.sql -f tests/reports/rehearse-upgrade.sql
echo "QUALIFIED preserved PostgreSQL records and reader grants"
cd /tmp/report-lab
export PYTHONPATH="$OLDPWD/experiments/understanding:$OLDPWD/experiments/continuity"
python -B -u -c 'import trial; print("INCIDENT",trial.run("enginekeep",0,83,"linked","catalog","closed",{}))' | tee incident.log
grep '^READER ' incident.log > observed
grep '^SEALED enginekeep ledger ' incident.log > signed.txt
python -B "$OLDPWD/scripts/ci/qualification/replay.py" signed.txt
test "$(wc -l < observed)" = 11
sha256sum observed
python -B -u "$OLDPWD/scripts/ci/qualification/rejections.py"
PYTHONPATH="$OLDPWD/experiments/decision_frontier:$OLDPWD/experiments/learned_receipts:$PYTHONPATH" \
    python -B -u "$OLDPWD/experiments/registers/probe.py"
