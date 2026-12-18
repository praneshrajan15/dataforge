# A single deterministic operator incident. Reuse only the isolated database setup.
set -euo pipefail
sed '/^PYTHONPATH=/,$d' experiments/understanding/isolate.sh > /tmp/report-lab/setup.sh
source /tmp/report-lab/setup.sh
cd /tmp/report-lab
export PYTHONPATH="$OLDPWD/experiments/understanding:$OLDPWD/experiments/continuity"
python -B -u -c 'import trial; print("INCIDENT",trial.run("enginekeep",0,83,"linked","catalog","closed",{}))'
