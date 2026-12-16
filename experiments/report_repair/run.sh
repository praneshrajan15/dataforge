set -euo pipefail
test "$GITHUB_ACTIONS" = true
python -V
pip list --disable-pip-version-check
export PYTHONPATH="$PWD:$PWD/experiments/report_repair"
python -u experiments/report_repair/suite.py
