#!/usr/bin/env bash
# Sourced by the two pinned ERPNext integrations. Leave the caller in the bench directory.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] ||
    { echo 'This reproduction needs a GitHub-hosted runner.' >&2; exit 1; }
work=$(mktemp -d "$RUNNER_TEMP/erpnext-bench.XXXXXXXX")
scripts="$GITHUB_WORKSPACE/scripts/ci"
mkdir "$out"
cd "$work"

fetch_app() {
    local name=$1 revision=$2
    git init -q "$name"
    git -C "$name" remote add origin "https://github.com/frappe/$name.git"
    git -C "$name" fetch --no-tags --depth=2 origin "$revision"
    git -C "$name" switch -c develop "$revision"
}
fetch_app frappe "$frappe"
fetch_app payments "$payments"
fetch_app erpnext "$after"
if [[ -n ${before:-} ]]; then
    [[ $(git -C erpnext rev-parse HEAD^1) == "$before" ]]
fi

export MARIADB_ROOT_PASSWORD
MARIADB_ROOT_PASSWORD=$(openssl rand -hex 24)
echo "::add-mask::$MARIADB_ROOT_PASSWORD"
database=$(docker run --rm -d --publish 127.0.0.1:3307:3306 \
    --env MARIADB_ROOT_PASSWORD mariadb:11.8 \
    --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci)
trap 'docker stop "$database" >/dev/null' EXIT
for attempt in {1..60}; do
    if docker exec "$database" healthcheck.sh --connect --innodb_initialized; then break; fi
    sleep 2
done
docker exec "$database" healthcheck.sh --connect --innodb_initialized

bench init --skip-assets --frappe-path "$work/frappe" --python "$(command -v python)" frappe-bench
cd frappe-bench
bench get-app --skip-assets --soft-link "$work/payments"
bench get-app --skip-assets --soft-link "$work/erpnext"
[[ $(git -C apps/frappe rev-parse HEAD) == "$frappe" ]]
[[ $(git -C apps/payments rev-parse HEAD) == "$payments" ]]
[[ $(git -C apps/erpnext rev-parse HEAD) == "$after" ]]
bench setup requirements --python --dev
bench pip install -e 'apps/frappe[test]'
redis-server config/redis_cache.conf --daemonize yes
redis-server config/redis_queue.conf --daemonize yes
# Frappe's test-record bootstrap renders internal email templates even when
# outbound delivery is muted. Use the same Frappe asset build as upstream CI.
CI=Yes bench build --app frappe
bench new-site test_site --db-host 127.0.0.1 --db-port 3307 \
    --mariadb-user-host-login-scope '%' --db-root-password "$MARIADB_ROOT_PASSWORD" \
    --admin-password "$(openssl rand -hex 24)" --install-app payments --install-app erpnext
unset MARIADB_ROOT_PASSWORD
bench --site test_site set-config mute_emails true --parse
bench --site test_site run-tests --lightmode --module erpnext.tests.bootstrap_test_data
