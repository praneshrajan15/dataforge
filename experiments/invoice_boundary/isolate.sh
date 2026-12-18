set -euo pipefail
# Keep the original peer-only PostgreSQL installation and service identities.
# The supervisor, fault injector and database are disposable.
shopt -s nullglob # no embedded application in this probe
mkdir -p /tmp/report-lab/app
setup=experiments/rule_discovery/isolate.sh
test "$(tail -n 1 "$setup")" = 'python -u experiments/rule_discovery/trial.py "$@"'
source <(head -n -1 "$setup")
install -m 644 experiments/invoice_boundary/submit.py "$base/engine/"
python -u experiments/invoice_boundary/probe.py "$@"
