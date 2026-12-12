#!/usr/bin/env bash
set -euo pipefail
test "$GITHUB_ACTIONS" = true
test "$RUNNER_ENVIRONMENT" = github-hosted
export OUT="$RUNNER_TEMP/observations"
mkdir -p "$OUT"
scripts="$GITHUB_WORKSPACE/scripts/ci/actual"
python -m pip install --quiet .
cd upstream
test "$(git rev-parse HEAD)" = "$REVISION"
corepack enable
yarn --version
yarn install --immutable > "$RUNNER_TEMP/yarn.log" 2>&1 || { tail -40 "$RUNNER_TEMP/yarn.log"; exit 1; }
yarn workspace @actual-app/web playwright install chromium --only-shell
cat "$scripts/observer.ts" >> packages/loot-core/src/server/main.ts
yarn build:browser --skip-translations > "$RUNNER_TEMP/browser.log" 2>&1 || { tail -65 "$RUNNER_TEMP/browser.log"; exit 1; }
yarn workspace @actual-app/sync-server build
export ACTUAL_DATA_DIR="$RUNNER_TEMP/actual-data" ACTUAL_HOSTNAME=127.0.0.1
export ACTUAL_WEB_ROOT="$PWD/packages/desktop-client/build" ACTUAL_PORT=5006
mkdir "$ACTUAL_DATA_DIR"
cp "$scripts/"*.mjs packages/desktop-client/
(cd packages/sync-server && exec env NODE_ENV=production node build/app.js) > "$RUNNER_TEMP/server.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for _ in {1..30}; do
  if curl -fsS http://127.0.0.1:5006/ | grep -qi '<html'; then break; fi
  sleep 1
done
tail -12 "$RUNNER_TEMP/server.log"
cd packages/desktop-client
timeout 6m node incident.mjs | tee "$RUNNER_TEMP/events.log"
head_digest=$(awk '/^Observation digest / {print $3}' "$RUNNER_TEMP/events.log")
if [[ "${PAYEE_ARM:-}" == probe ]]; then
  test -n "$head_digest"
elif [[ -n "${PAYEE_ARM:-}" ]]; then
  python "$scripts/payee_readback.py" "$OUT/incident.json" "$head_digest" | tee "$OUT/grade.json"
else
  python "$scripts/readback.py" "$OUT/incident.json" "$head_digest" | tee "$OUT/grade.json"
fi
