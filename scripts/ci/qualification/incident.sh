# A single deterministic operator incident. Reuse only the isolated database setup.
set -euo pipefail
sed '/^PYTHONPATH=/,$d' experiments/understanding/isolate.sh > /tmp/report-lab/setup.sh
source /tmp/report-lab/setup.sh
psql -X -v ON_ERROR_STOP=1 -d postgres -c 'CREATE ROLE report_import LOGIN; CREATE ROLE report_reader LOGIN; CREATE ROLE report_control LOGIN;'
createdb report_upgrade
psql -X -v ON_ERROR_STOP=1 -d report_upgrade -f dataforge/reports/receiver.sql -f tests/reports/rehearse-upgrade.sql
echo "QUALIFIED preserved PostgreSQL records and reader grants"
cd /tmp/report-lab
export PYTHONPATH="$OLDPWD/experiments/understanding:$OLDPWD/experiments/continuity"
python -B -u -c 'import trial; print("INCIDENT",trial.run("enginekeep",0,83,"linked","catalog","closed",{}))'
