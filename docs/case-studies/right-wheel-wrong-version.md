# The right wheel, the wrong version

DataForge's public `0.1.3` wheel installed successfully and `dataforge --version` printed `dataforge 0.1.2`. The historical smoke recorded the wheel digest, the exact output and a zero exit code. It marked the run successful because it never compared the output with the intended version. During incident triage, this could send an operator to the guidance for a different writer. [PyPI files](https://pypi.org/project/dataforge-07/0.1.3/#files) · [Historical smoke receipt](https://github.com/praneshrajan15/dataforge/blob/60d7df5b92a72b633c0489835e64aac34b3a7894/docs/evidence/pypi/dataforge_07-pypi-0.1.3-smoke.json)

## What the gate checks

The maintainer supplies the intended version. A single hosted build records the wheel's SHA-256. The same bytes go to Ubuntu and Windows, each on Python 3.11 and 3.12. Each job checks the digest before pip installs into a fresh environment, then records pip's install report, distribution metadata, the importable version and the exact output from the environment's console executable. The final job compares those observations with the release input and wheel digest. It also checks that each receipt belongs to the current commit and workflow attempt.

The version correction was already present in the candidate branch. This gate reuses its installed attestation and keyed-correction probes. The verifier reopens the delivered attestation and compares its producer version with the intended release. It reads the edited CSV through Python's standard-library reader and checks the complete fixture. Invoice `004` must change from `100` to `90` and invoice `4` must stay at `1000`. The supported undo must restore the starting bytes. [Existing version correction](https://github.com/praneshrajan15/dataforge/commit/65527bd721c1d7455545bf8ca551e2ccfd3059ed)

## What ran

The historical job downloaded the PyPI wheel with SHA-256 `95b12a1805ed76e94c2ecff246ceaa03dcb2a514e0ebc6e456b6934433ee3dbc`. The original smoke passed. Installed metadata showed `0.1.3`, while the package import and CLI both reported `0.1.2`. The stricter check rejected both version readings.

The [first hosted attempt](https://github.com/praneshrajan15/dataforge/actions/runs/48558341688/attempts/1) qualified candidate wheel SHA-256 `091a1f71de475a8c45ba8d2326f34323faf92d00786e05ed9fa0a8ee746d894b`. All four candidates reported `0.1.3` through metadata, import, CLI and attestation. Each delivered the expected rows and restored the original bytes. The full run took 1 minute 58 seconds from start to completion. The installed probes took 3.4–3.5 seconds on Ubuntu and 5.8–6.2 seconds on Windows, after dependencies were installed.

A [full replay](https://github.com/praneshrajan15/dataforge/actions/runs/48558341688/attempts/2) passed in 1 minute 48 seconds. The same source produced a different wheel digest on replay. Each verdict names the wheel tested in its own attempt.

The verdict exercises six controls against each candidate receipt. The original version step accepts all six because it only reads the CLI exit code. Direct checks of the runtime version and delivered output catch the stale CLI, stale attestation, wrong invoice and missing attestation. Binding the result to the wheel digest and current workflow attempt also catches a substituted wheel with the same version and evidence from an earlier attempt. The wrong-invoice control comes from an actual successful apply in a second disposable fixture. The other controls alter copies of the recorded observations. The historical reproduction runs the full original smoke as well as the stricter version check.

## Reproduce the decision

Open the [qualification run](https://github.com/praneshrajan15/dataforge/actions/runs/48558341688) and download the verdict, wheel and observation artifacts for the same attempt. Artifact names include the attempt number. In `release-gate.json`, compare `target.sha256` with the four candidate install digests and compare `target.version` with each candidate's `distribution_version`, `runtime_version`, `cli.stdout` and `attestation_version`. The observation artifacts contain the pip reports and delivered attestation. Each negative control records the expected and observed failure codes.

A maintainer with Actions access can repeat the job set with `gh run rerun 48558341688 --repo praneshrajan15/dataforge`. Rerun all jobs so every receipt is produced in the same attempt. For a new candidate, use the workflow's `version` input once the workflow is available for manual dispatch on the default branch. Use `Release gate verdict` as the sign-off. A subsequent public release needs a separate installation from the registry and readback of the delivered outputs.

The recorded qualification covers the core wheel and the synthetic CLI fixtures. The tested candidate and the PyPI wheel share a version string and have different digests. PyPI 0.1.3 is the historical artifact reproduced here.
