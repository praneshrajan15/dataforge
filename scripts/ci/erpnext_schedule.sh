#!/usr/bin/env bash
# Both sites use the same disposable MariaDB and Frappe provisioning procedure.
set -euo pipefail
after=0f7cd66afa9b13cc5ce9d47e5a5743527c335073
frappe=2fe11f2fbd2a596c6c275da302c5448c28e00d5f
payments=e6db79b84393893a2460eda630ad3fc04c811fb1
out="$RUNNER_TEMP/schedule-observations"
source "$GITHUB_WORKSPACE/scripts/ci/erpnext_site.sh"
export SCHEDULE_OBSERVATIONS="$out"
printf '{"erpnext":"%s","frappe":"%s","payments":"%s","candidate":"%s","run":"%s","python":"%s","db":"%s","runner":"%s"}\n' \
    "$after" "$frappe" "$payments" "$GITHUB_SHA" "$GITHUB_RUN_ID" \
    "$(env/bin/python -V)" "$(docker exec "$database" mariadbd --version)" "$ImageOS" > "$out/revisions.json"
env/bin/python - "$out/revisions.json" "$GITHUB_RUN_ATTEMPT" <<'PY'
import json,sys,uuid,pathlib
p=pathlib.Path(sys.argv[1])
p.write_text(json.dumps(dict(json.loads(p.read_text()), attempt=sys.argv[2],instance=str(uuid.uuid4()))))
PY
cp "$scripts/erpnext_schedule_adapter.py" "$scripts/payment_schedule_native.py" "$scripts/payment_schedule_readback.py" apps/erpnext/erpnext/tests/
cp "$scripts/erpnext_schedule_probe.py" apps/erpnext/erpnext/tests/test_dataforge_schedule.py
bench --site test_site run-tests --lightmode --module erpnext.tests.test_dataforge_schedule
for name in native sales purchase request reverse; do test -s "$out/$name.json"; done
cat "$out/native.json"
