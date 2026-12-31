# Contributing To DataForge

Thank you for considering a contribution to DataForge. This document explains
the process and standards for the current alpha repository.

## Before You Start

For product choices, start with the constitution. Identify the recurring
repair, who owns the outcome, what a free platform feature would cover, and
what evidence would justify choosing DataForge. Scope evidence to the decision and its risk. Routine maintenance can use
existing contracts and focused regressions.
[Product decisions](PRODUCT.md#product-decisions)

Use [project instructions](AGENTS.md) for task scope and local constraints.
For changes to behavior, consult the relevant contract in `specs/` and any
applicable open questions in [QUESTIONS.md](specs/QUESTIONS.md). Resolve
material uncertainty before relying on it or extending write authority.

## Workflow

1. Work on a focused branch from the correct base. Check which revision
   contains the affected caller and preserve unrelated work.
2. For a behavior change, reproduce the failure in a test first. Make the
   smallest change that satisfies the contract. Preserve meaningful coverage.
   When the contract itself is wrong, update its spec, test and rationale together.
3. Keep public interfaces, examples and their specs in sync. For guidance-only
   changes, check the actual instructions, links and affected examples.
4. Select checks by the surface changed. The [Makefile](Makefile) defines
   lint, type, mapped tests (`make test-mapped FILE=path/to/module.py`), and
   regression targets. Include the independent receiver or recovery check for
   write paths. On the owner's laptop, keep local runs to targeted checks on
   changed files and offload full test suites, coverage, mutation gates, and
   builds to GitHub-hosted Actions. Inspect trigger paths and the tested
   revision; report pending checks.
5. Inspect the outgoing diff and commits. Use a concise imperative subject
   with a Conventional Commit prefix, for example `fix(mcp): describe staging writes`.

Hosting changes require authorization and the existing Azure subscription.
Use the [deployment runbook](playground/web/DEPLOY.md) for rollout or rollback.

### Adding a CLI Command

1. Add the Typer module under `dataforge/cli/` and register it lazily in
   `dataforge/cli/__init__.py` (`_LAZY_COMMANDS` or `_LAZY_GROUPS`).
2. Add the command to the matching effect in
   [docs/operator/support.json](docs/operator/support.json).
3. Regenerate CLI/detector/authority tables with
   `python scripts/ci/generate_docs_reference.py --write`.
4. Run targeted checks: `python scripts/ci/doc_hygiene.py --check`,
   `python scripts/ci/readme_truth.py --candidate`, and
   `make test-mapped FILE=dataforge/cli/<module>.py`.
5. Keep full test suites, coverage, mutation gates, and wheel builds in
   GitHub-hosted Actions (especially on constrained owner laptops).

## Code Standards

- Python 3.11 / 3.12 (`requires-python = ">=3.11,<3.13"`).
- Type hints on every public parameter and return value.
- Useful Google-style docstrings for public functions, classes, and modules.
- `dataforge/` is the canonical core package. Keep adapters separately scoped.
- Do not make the repository root importable, and do not add loose root-level `.py`
  modules. The `data_quality_env` compatibility package that used to live here was
  deleted on 2026-08-27; both rules are now enforced by
  `tests/regression/test_env.py`.
- Use `logging` in libraries. Reserve `rich` for human-facing CLI output and keep machine output parseable.
- No global mutable state and no silent catch-all exceptions.
- Track unresolved safety issues with a named owner and a testable exit condition.

## Documentation Standards

- The constitution governs mission and product choices across all docs.
  Use the README and versioned evidence for shipped behavior.
  [Product constitution](PRODUCT.md) · [Release guidance](README.md)
- Do not claim unshipped integrations, hosted domains, or model-quality wins.
- Generated Hugging Face staging mirrors are deployment artifacts, not canonical
  docs.
- Metrics must point to a committed script, result artifact, or verifier output.

## Adding A Dependency

Record the consuming edition, compatibility range, security implications and
reason for adding a dependency. Document architectural changes in
`ARCHITECTURE.md`. Keep optional adapters out of the core installation.

Generate locks on a hosted runner. Review changed names, origins and hashes,
then require `uv lock --check`, locked installation, both npm audits and
the Python inventory. The fixture compiler has a separate installation.
See [operator dependencies](docs/operator/dependencies.md).

For changes to the test population, inspect every lost case, added assertion
and changed mutation target before refreshing the manifest. Preserve the
original failure. Main qualification requires passing CI, installed package
checks and recovery. A skipped check cannot prove a capability.

## Reporting Bugs

When authorized to file an issue, remove sensitive data and include the following.

1. What you expected.
2. What happened, including the traceback.
3. The command and version (`dataforge --version`).
4. A minimal reproducer if possible.

## Conduct

Be respectful, constructive, and specific. The standard is a useful code review
at work: direct, kind, and grounded in evidence.
