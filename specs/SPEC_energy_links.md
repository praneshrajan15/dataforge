# Annual generator link proposals

[Implementation](../dataforge/energy_links.py) · [Tests](../tests/integration/test_energy_links.py) · [Measurements](../tests/fixtures/bench/energy/test.json)

This experimental Python module takes one EPA emissions unit, one reporting year and a supplied set of EIA generators. The return value contains the proposed **additional** links. No installation of a database, model or service is needed to call the function. There is no live write path.

```python
from dataforge.energy_links import Generator, Observation, propose

record = Observation(
    plant=7,
    unit="CT1",
    year=2023,
    candidates=(Generator((7, "G1"), 20), Generator((7, "G2"), 20)),
    listed=(("G1", 20), ("G2", 20)),
    existing=frozenset({(7, "G1")}),
)
decision = propose(record)
assert decision.action == "repair"
assert decision.additions == {(7, "G2")}
```

Supply a complete annual inventory and the original annual links. A missing or incomplete inventory limits the meaning of every decision. The identifiers are strings. Keep significant prefixes and zeros. The optional adjacent observations use surrounding years, so this use of the module is retrospective.

* `repair` proposes a set of additions. Inspect the evidence and review the full resulting group before relying on it.
* `keep` leaves known links alone. It does not certify that the original records were correct.
* `hold` supplies a reason and, where available, alternative sets. For example, change the list above to `(("unknown", 20),)` and remove the existing link. Both generators have the same nameplate capacity. The module returns two alternatives. With two different unknown labels, a swap would yield the same two-generator set. Without corroboration that case also holds.

The search prefers literal IDs, then formatting variants, then compatible nameplate capacity. Its uniqueness claim is limited to the candidates surviving that precedence. It stops with a hold above 4,096 combinations. Other evidence includes boilers, a stable historical mapping and reversible ID conventions across a complete plant inventory. No single one-to-one assignment rule fits every plant. The module leaves a generator with an earlier recorded retirement for review, even where a historical association can be useful. A unit identifier cannot establish actual production or emissions.

## Measured behavior on 12 December 2026

The module failed the comparison. Keep proposals under review. The [prediction run](https://github.com/praneshrajan15/dataforge/actions/runs/49007269813) processed 118,117 unit-years. The [separate scoring run](https://github.com/praneshrajan15/dataforge/actions/runs/49007457603) examined 345 missing sets in 117 operator groups, 72 examples with existing coverage and 47 exclusions. No unreviewed record received correctness credit.

| Method | Verified sets of 345 | Mean within operator groups | Cases with unverified additions | Queued for review of 464 |
| --- | ---: | ---: | ---: | ---: |
| DataForge | 118 | 36.24% | 33 | 239 |
| Published PUDL relationships with ID fill | 131 | 35.22% | 51 | 198 |
| Python rules | 203 | 60.01% | 50 | 129 |
| Strict source agreement | 60 | 15.26% | 18 | 312 |
| SciPy assignment | 203 | 59.29% | 57 | 120 |
| Python with shared search | 202 | 59.76% | 63 | 116 |
| Python with retirement checks | 133 | 40.97% | 28 | 228 |

The simple rules also edited two covered examples. DataForge and Python with retirement checks left all controls intact. Unverified additions are extra links outside the reviewed set. Their physical correctness is unknown. The review count includes unresolved exclusions and any explicit DataForge hold. It does not measure human time.

Of the 345 reference additions, 146 sets contained at least one generator recorded as retired before the selected year. A method deferring every such case could reach at most 60.56% by operator group. Of 65 sets with no expected edge in the provided current or neighboring facility lists, native links, crosswalk history or boiler evidence, DataForge verified two. These are historical source comparisons. The test answers were withheld from the predictor, although public evidence can repeat the same underlying associations.

## Reading the files

[Audit](../tests/fixtures/bench/energy/audit.json) reports source coverage. [Development](../tests/fixtures/bench/energy/dev.json) and [test](../tests/fixtures/bench/energy/test.json) contain the same prediction digest. Each family score is a fraction of missing-link examples in that family. A direct success requires the complete reviewed increment. A verified success also requires the same connected set of generators and combustion units after the batch is reopened. The annual replay uses PUDL's component routine with plant-year and EPA-plant namespacing. It does not run the full PUDL pipeline. The temporary SQLite database is a test receiver.

The aggregate checks need only the standard library and the archived files.

```sh
python -m unittest discover -s tests/regression -p test_annual_crosswalk_result.py -v
```

The [hosted workflow](../.github/workflows/energy-predict.yml) runs the source-dependent check. Each file version is checked on ingestion. A changed upstream file requires a new measurement. The held-out set has been used. Replaying it cannot provide a second independent test.

Data derived from [Catalyst Cooperative, PUDL v2026.12.0](https://zenodo.org/records/25027267) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), [EPA CAMPD](https://campd.epa.gov/data/bulk-data-files), the [CAMD crosswalk](https://github.com/catalyst-cooperative/camd-eia-crosswalk-latest/tree/e52a3a533f745b98b88f0556473fee0d4cbcf96d) and [Open Grid Emissions](https://github.com/singularity-energy/open-grid-emissions/tree/9b28175f2825284ef229ef46b73587967ff07339). DataForge produced the annual projections, comparisons and aggregate measurements. The native implementation comes from [PUDL's grouping code](https://github.com/catalyst-cooperative/pudl/blob/35fb1c92c7c25c31dcdd459bd8673cd142c6c673/src/pudl/dagster/assets/core/glue.py).
