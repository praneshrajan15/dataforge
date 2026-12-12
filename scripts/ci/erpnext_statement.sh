#!/usr/bin/env bash
# Run on an ephemeral GitHub-hosted Ubuntu runner. No production site or external mail.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] ||
    { echo 'This reproduction needs a GitHub-hosted runner.' >&2; exit 1; }

before=a7167a0bd68c81ac334f74a32c9c25f4522200c5
after=995a3c95f7b9b594bbfc6c410cd15395c8a3878e
frappe=1151074f839010762a98f96517c150ef3db0accf
payments=7411976eaefdcb69c06642932e568dbbbc58ec8b
out="$RUNNER_TEMP/statement-observations"
source "$GITHUB_WORKSPACE/scripts/ci/erpnext_site.sh"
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
