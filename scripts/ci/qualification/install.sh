# Build and test outside the checkout with the network namespace already isolated.
set -euo pipefail
src=$PWD
ci="$src/scripts/ci"
q="$ci/qualification"
lab=/tmp/report-lab
mkdir -p "$HOME"/{dist,out,check} "$lab"
export DBT_SEND_ANONYMOUS_USAGE_STATS=false DO_NOT_TRACK=1 OPENBLAS_NUM_THREADS=1
env_for() {
    python -m venv "$1"
    export PATH="$1/bin:$original"
}
original=$PATH
env_for "$HOME/build"
pip install -q build setuptools wheel ruff
ruff check --isolated --no-cache --select E9,F dataforge/transactions/{pending,conservation}.py "$q"
if [[ -f "$HOME/dist/manifest.sha256" ]]; then
    (cd "$HOME/dist" && sha256sum -c manifest.sha256)
else
for project in . dataforge-mcp packages/dataforge-{dbt,agent-patterns,evals} packages/reporting-engine; do
    args=(--wheel)
    if [[ $project = . ]]; then args=(); fi
    python -I -m build --no-isolation "${args[@]}" --outdir "$HOME/dist" "$project" >"$HOME/build.log" || { tail -60 "$HOME/build.log"; exit 1; }
done
fi
cd "$HOME/dist"
test "$(ls -1 *.whl | wc -l)" = 6
archives=(*.tar.gz)
test "${#archives[@]}" = 1
test -f "${archives[0]}"
sha256sum *.whl *.tar.gz | tee "$HOME/out/sums"
cp "$HOME/out/sums" manifest.sha256
export PIP_FIND_LINKS="$PIP_FIND_LINKS $HOME/dist"
cd "$HOME/check"
cp "$q"/test_*.py .
mkdir -p tests/support
mkdir -p "$HOME/fixtures/transactions"
cp "$src"/tests/fixtures/transactions/{v1_legacy_created_applied,v2_created_applied_reverted}.jsonl "$HOME/fixtures/transactions/"
cp "$src/tests/unit/test_transaction_audit.py" .
cp "$src/tests/unit/test_duckdb_revert_integrity.py" .
cp "$src"/tests/integration/test_{approved_batch,external_agent_guardrail,guardrail_attestation}.py .
cp "$src/tests/support/tables.py" tests/support/
cp "$src"/tests/unit/test_{evidence_blanks,verify_and_apply,cli_verify_apply,cli_repair,legacy_journal_revert,transactions,engine_repair,conservation,snapshot_recoverable_gate}.py .
pids=()
for edition in dataforge-07 dataforge-07-mcp dataforge-07-dbt dataforge-07-evals dataforge-07-agent-patterns; do
    (
    echo "INSTALL $edition"
    env_for "$HOME/$edition"
    pip install -q --report "$HOME/out/$edition.json" "$edition"
    pip check
    case "$edition" in
      dataforge-07|dataforge-07-mcp|dataforge-07-dbt)
        python -I "$ci/installed_approved_batch.py" candidate "$edition" "$HOME/out/$edition.json" "$HOME/out/sums"
        ;;
    esac
    if [[ $edition == dataforge-07 ]]; then
        dataforge15 --help >/dev/null
        if [[ -d "$HOME/saved" ]]; then
            cp "$HOME/saved/out/blank.seed" "$HOME/out/blank.seed"
        else
            python -I -c 'import secrets; print(secrets.randbits(64))' > "$HOME/out/blank.seed"
        fi
        printf 'Installed blank challenge seed %s\n' "$(cat "$HOME/out/blank.seed")"
        failed=0
        seed=$(cat "$HOME/out/blank.seed")
        python -I "$q/blank_challenge.py" "$seed" "$HOME/out/blank.json" || failed=1
        python -I "$q/blank_transfer.py" "$seed" "$HOME/out/transfer.json" || failed=1
        python -I "$q/numeric_transfer.py" "$seed" "$HOME/out/numeric.json" || failed=1
        python -I "$q/blank_authority.py" "$seed" "$HOME/out/authority.json" || failed=1
        # Rerun the first two historical draws separately from fresh evidence.
        if [[ $(python -I -c 'import sys; print(sys.version_info.minor)') == 12 ]]; then
            replay=16697916358299325996
            transfer=9390535799971492979
            numeric=5428570719217831942
        else
            replay=10107243949439930094
            transfer=11494564323591077596
            numeric=1882853495723477354
        fi
        echo "REPLAY original challenge $replay"
        python -I "$q/blank_challenge.py" "$replay" "$HOME/out/replay.json" || failed=1
        python -I "$q/blank_transfer.py" "$transfer" "$HOME/out/transfer_replay.json" || failed=1
        python -I "$q/numeric_transfer.py" "$numeric" "$HOME/out/numeric_replay.json" || failed=1
        python -I "$src/docs/operator/walkthrough.py" | tee "$HOME/out/walkthrough"
        python -I "$src/docs/operator/journeys.py" --output "$HOME/out/journeys.json" --observe-dir "$HOME/out/journeys-observe"
        python -I "$src/docs/operator/journeys.py" --plant skip-repair --output "$HOME/out/journeys-red.json"
        python -I "$src/docs/operator/journeys.py" --plant-all --output "$HOME/out/journeys-red-all.json"
        python -I -c 'import runpy,sys,pathlib; runpy.run_path(sys.argv[1])["check_attestation"](pathlib.Path.cwd(), pathlib.Path("attestation").resolve())' "$ci/installed_csv_delivery.py"
        pip install -q pytest pyarrow duckdb
        python -I -m pytest -q -s "$src/tests/unit/test_numeric_roles.py" --noconftest -c /dev/null --import-mode=importlib
        python -I -m pytest -q test_*.py --junitxml="$HOME/out/result.xml"
        python -I -c 'import pytest,sys; sys.path.insert(0, "."); sys.exit(pytest.main(sys.argv[1:]))' \
            -c /dev/null --noconftest --import-mode=importlib -q "$src/tests/integration/test_surface_uniformity.py" \
            --junitxml="$HOME/out/surfaces.xml"
        if grep -Eq 'skipped="[1-9]' "$HOME/out/surfaces.xml"; then exit 1; fi
        if grep -Eq 'skipped="[1-9]' "$HOME/out/result.xml"; then exit 1; fi
        exit "$failed"
    else
        if [[ $edition == dataforge-07-dbt ]]; then
            python -I -c 'from importlib.util import find_spec; assert find_spec("sqlparse") is find_spec("dbt") is None'
            python -m venv "$HOME/compiler"
            "$HOME/compiler/bin/pip" install -q 'dbt-duckdb>=1.12,<2' 'dbt-core>=1.11.17,<1.12' 'sqlparse>=0.6.1'
            FIXTURE_DBT="$HOME/compiler/bin/dbt" python -I "$ci/installed_dbt_binding.py"
            python -I "$src/docs/operator/journeys.py" --with-dbt --output "$HOME/out/journeys-dbt.json"
        fi
        python -I "$ci/installed_package_smoke.py" --package "${edition//-/_}" --output "$HOME/out/$edition-smoke.json"
        if [[ $edition == dataforge-07-mcp ]]; then
            python -I "$src/docs/operator/journeys.py" --with-mcp --output "$HOME/out/journeys-mcp.json"
            python -I "$src/docs/operator/journeys.py" --with-mcp --plant mcp-escape --output "$HOME/out/journeys-mcp-red.json"
            pip install -q pytest pyarrow duckdb
            mkdir invoices
            cp "$src"/tests/integration/test_invoice_{reconciliation,report}.py invoices/
            DATAFORGE_RECONCILE_INSTALLED=1 python -I -m pytest -q invoices --junitxml="$HOME/out/invoices.xml"
            if grep -Eq 'skipped="[1-9]' "$HOME/out/invoices.xml"; then exit 1; fi
            mkdir clients
            cp "$src"/dataforge-mcp/tests/test_{tools,mcp_tools_mece,server_integration}.py clients/
            cp "$src/tests/unit/test_future_ready_architecture.py" clients/
            python -I -m pytest -q --import-mode=importlib -c /dev/null --noconftest \
                clients "$src/tests/unit/test_agent_geo_surface.py" --junitxml="$HOME/out/clients.xml"
            if grep -Eq 'skipped="[1-9]' "$HOME/out/clients.xml"; then exit 1; fi
        fi
    fi
    echo "QUALIFIED $edition"
    ) &
    pids+=("$!")
done
env_for "$lab/base"
pip install -q --report "$HOME/out/worker.json" 'dataforge-reporting-engine[workbook]'
pip check
python -I -c 'from importlib.util import find_spec; assert find_spec("dataforge") is None'
python -I "$src/packages/reporting-engine/tests/contracts.py"
python -I "$src/packages/reporting-engine/tests/coverage_cases.py"
PYTHONPATH="$src/experiments/continuity" python -B "$src/experiments/understanding/guards.py"
if [[ -f "$HOME/dist/manifest.sha256" && -d "$HOME/saved" ]]; then
    PYTHONPATH="$src/experiments/understanding:$src/experiments/continuity" \
        python -B "$q/replay.py" "$HOME/saved/out/signed.txt"
fi
env_for "$lab/app"
pip install -q --report "$HOME/out/host.json" 'dataforge-07[standing]' dataforge-reporting-engine
pip check
dataforge report autonomous understand --help >/dev/null
captures=("$HOME/out/dispatch-inputs.json")
if [[ -d "$HOME/saved" ]]; then
    captures+=("$HOME/saved/out/dispatch-inputs.json" "$HOME/saved/out/evidence.json")
fi
investigation=("$HOME/out/investigation.json")
if [[ -d "$HOME/saved" ]]; then
    investigation+=("$HOME/saved/out/investigation.json")
fi
python -I "$src/docs/operator/investigation.py" "${investigation[@]}"
python -IB "$src/experiments/pursuit/turnover.py" "$HOME/out/turnover.json"
python -I "$src/docs/operator/evidence.py" "${captures[@]}" | tee "$HOME/out/evidence.json"
pip install -q pytest
python -I -m pytest --noconftest -q -c /dev/null --import-mode=importlib \
    "$src/tests/unit/test_dispatch_evidence.py" --junitxml="$HOME/out/dispatch.xml"
if grep -Eq 'skipped="[1-9]' "$HOME/out/dispatch.xml"; then exit 1; fi
echo "QUALIFIED standalone and host"
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
if [[ $failed = 0 ]]; then python -I "$q/inventory.py" "$src/docs/operator/support.json"; fi
exit "$failed"
