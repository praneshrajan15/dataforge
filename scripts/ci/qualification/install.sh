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
for project in . dataforge-mcp packages/dataforge-{dbt,agent-patterns,evals} packages/reporting-engine; do
    args=(--wheel)
    if [[ $project = . ]]; then args=(); fi
    python -I -m build --no-isolation "${args[@]}" --outdir "$HOME/dist" "$project" >"$HOME/build.log" || { tail -60 "$HOME/build.log"; exit 1; }
done
cd "$HOME/dist"
test "$(ls -1 *.whl | wc -l)" = 6
test -f dataforge_07-0.1.5.tar.gz
sha256sum *.whl *.tar.gz | tee "$HOME/out/sums"
export PIP_FIND_LINKS="$PIP_FIND_LINKS $HOME/dist"
cd "$HOME/check"
cp "$q"/test_*.py .
mkdir -p tests/support
cp "$src/tests/support/tables.py" tests/support/
cp "$src"/tests/unit/test_{verify_and_apply,cli_verify_apply,legacy_journal_revert,transactions,engine_repair,conservation,snapshot_recoverable_gate}.py .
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
        python -I -c 'import runpy,sys,pathlib; runpy.run_path(sys.argv[1])["check_attestation"](pathlib.Path.cwd(), pathlib.Path("attestation").resolve())' "$ci/installed_csv_delivery.py"
        pip install -q pytest pyarrow
        python -I -m pytest -q --junitxml="$HOME/out/result.xml"
        if grep -Eq 'skipped="[1-9]' "$HOME/out/result.xml"; then exit 1; fi
    else
        if [[ $edition == dataforge-07-dbt ]]; then python -I "$ci/installed_dbt_binding.py"; fi
        python -I "$ci/installed_package_smoke.py" --package "${edition//-/_}" --output "$HOME/out/$edition-smoke.json"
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
env_for "$lab/app"
pip install -q --report "$HOME/out/host.json" 'dataforge-07[standing]' dataforge-reporting-engine
pip check
dataforge report autonomous understand --help >/dev/null
echo "QUALIFIED standalone and host"
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
exit "$failed"
