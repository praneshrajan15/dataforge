#!/usr/bin/env bash
# All upstream build and browser execution stays on a networkless runner fixture.
set -euo pipefail
: "${RUNNER_TEMP:?}" "${PROBE_IMAGE:?}" "${BROWSER_IMAGE:?}"
app="$RUNNER_TEMP/dashboard"
mkdir -p "$app/src/app" "$app/probe/node_modules/playwright-core" "$app/result"
cp reference/{.npmrc,package.json,package-lock.json,jsconfig.json,next.config.js,postcss.config.js,tailwind.config.js} "$app"
cp -R reference/public "$app"
for item in reference/src/*; do
  case "$(basename "$item")" in
    app|instrumentation.js) continue ;;
  esac
  cp -R "$item" "$app/src/"
done
cp -R reference/src/app/{dashboard,packages,globals.css} "$app/src/app/"
cp scripts/ci/clickpy/{fixture,dashboard-db,dashboard-read,dashboard.test}.mjs "$app/probe/"
cp reference/scripts/create_tables.sh reference/src/utils/clickhouse.js "$app/probe/"
cp "$(command -v node)" "$app/probe/node"
cd "$app"
sha256sum --check <<'HASH'
45dcc9e1d1b376d825d555bcce4d6f332bdb2c4c8e62ea60e983aaf9b046c2d4  package-lock.json
7843dc0bd51e89f8196dbba6556347bc6122d6851d075c278776c5acd8ecfbb1  src/app/dashboard/[package_name]/page.js
538d35166e4fd7f3f44b51593e85f9b3218059452d60f8fa2caeff54e4e78ab0  src/components/Charts/Radar.jsx
a62a9a18abb19d42ba1660b2c1e4a5b56df3e3ddd73ad05d2b1190b7af8d4cc2  src/utils/clickhouse.js
HASH

# Exclude external fonts, analytics, browser pings and unrelated app routes.
cat >src/app/layout.js <<'JS'
import { ClickUIProvider } from '@/click-ui';
import './globals.css';
export default function RootLayout({children}) {
  return <html lang="en" className="h-full antialiased" data-cui-theme="dark">
    <body className="h-full"><ClickUIProvider theme="dark" persistTheme={false}>
      {children}
    </ClickUIProvider></body></html>
}
JS
echo 'export default function Ping() { return null }' >src/components/Ping.jsx
npm ci --ignore-scripts --no-fund --no-audit --loglevel=error
curl -fsS --retry 2 https://registry.npmjs.org/playwright-core/-/playwright-core-1.66.0.tgz -o core.tgz
test "$(openssl dgst -sha512 -binary core.tgz | openssl base64 -A)" = \
  'VjAtmvoI0E5oNYeas7l4sVNybr2Q0fW67YLQGdXQgYvG4YV2DivtSDRaKnVuJuRYhqE6lBs/Mbq7B0FELupSjA=='
tar -xzf core.tgz -C probe/node_modules/playwright-core --strip-components=1
docker pull "$PROBE_IMAGE"
docker pull "$BROWSER_IMAGE"
docker run --detach --name dashboard-db --network none --cpus=2 --memory=4g \
  --ulimit nofile=262144:262144 "$PROBE_IMAGE"
trap 'docker rm --force --volumes dashboard-db' EXIT
for attempt in {1..40}; do
  if docker exec dashboard-db clickhouse-client --host=127.0.0.1 --query 'SELECT 1' 2>/dev/null; then break; fi
  sleep 1
done
docker exec dashboard-db clickhouse-client --host=127.0.0.1 --query 'SELECT version()'
docker run --rm --network container:dashboard-db --cpus=3 --memory=8g --shm-size=1g \
  --user "$(id -u):$(id -g)" --mount "type=bind,source=$app,target=/work" --workdir /work \
  -e HOME=/tmp -e NEXT_TELEMETRY_DISABLED=1 -e CLICKPY_SANDBOX=1 -e PROBE_IMAGE -e BROWSER_IMAGE \
  -e CLICKHOUSE_HOST=http://127.0.0.1:8133 -e NEXT_PUBLIC_CLICKHOUSE_HOST=http://127.0.0.1:8133 \
  -e CLICKHOUSE_USERNAME=default -e TZ=UTC \
  "$BROWSER_IMAGE" bash -ec '
    export PATH=/work/probe:$PATH
    node --version
    node node_modules/next/dist/bin/next build
    node probe/dashboard.test.mjs
  '
sha256sum result/dashboard.json
