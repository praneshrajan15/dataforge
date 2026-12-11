#!/usr/bin/env bash
# Run on an ephemeral GitHub-hosted Ubuntu runner. No production site or external mail.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] ||
    { echo 'This reproduction needs a GitHub-hosted runner.' >&2; exit 1; }

before=a7167a0bd68c81ac334f74a32c9c25f4522200c5
after=995a3c95f7b9b594bbfc6c410cd15395c8a3878e
frappe=1151074f839010762a98f96517c150ef3db0accf
payments=7411976eaefdcb69c06642932e568dbbbc58ec8b
work=$(mktemp -d "$RUNNER_TEMP/statement-bench.XXXXXXXX")
out="$RUNNER_TEMP/statement-observations"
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
[[ $(git -C erpnext rev-parse HEAD^1) == "$before" ]]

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
cp "$scripts/erpnext_probe.py" apps/erpnext/erpnext/tests/test_dataforge_statement.py
module=apps/erpnext/erpnext/accounts/doctype/process_statement_of_accounts/process_statement_of_accounts.py

# One test process per version. ERPNextTestSuite rolls back each case. The grader
# checks the module bytes actually imported in that process before it accepts output.
observe() {
    STATEMENT_OBSERVATION="$out/$1.json" bench --site test_site run-tests --lightmode \
        --module erpnext.tests.test_dataforge_statement
    test -s "$out/$1.json"
}
git -C apps/erpnext switch --detach "$before"
observe historical
# Observe both proposals on the old edition before loading the upstream fix.
python "$scripts/erpnext_statement.py" --introduce-proposal "$module"
observe proposal
git -C apps/erpnext restore -- "${module#apps/erpnext/}"
python "$scripts/erpnext_statement.py" --introduce-revised-proposal "$module"
observe revised_proposal
git -C apps/erpnext restore -- "${module#apps/erpnext/}"
git -C apps/erpnext switch --detach "$after"
observe fixed
python "$scripts/erpnext_statement.py" --introduce-control "$module"
observe overbroad
python "$scripts/erpnext_statement.py" --grade "$out"
