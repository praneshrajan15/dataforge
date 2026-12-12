"""Inventory manual EPA links separately from crosswalk output. Only publish counts."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict

from openpyxl import load_workbook

from .audit import BUCKET, Families, download
from .population import partition, population, qualifies, summarize

OGE = "9b28175f2825284ef229ef46b73587967ff07339"
CAMD = "e52a3a533f745b98b88f0556473fee0d4cbcf96d"
TABLES = {
    "cems": ("out_epacems__yearly_operational_characteristics", "dcc19e023151611e9168b0ee781391cd"),
    "gen": ("core_eia860__scd_generators", "309f2048148f1ac981a56d9ab0eef57e"),
    "native": ("core_epa__assn_eia_epacamd", "db760f55365cc703cbd8b2c301668a0b"),
}


def norm(value):
    return str(value).strip() if value is not None else ""


def read_manual(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            a, b = int(row["plant_id_epa"]), int(row["plant_id_eia"])
            start = int(row["start_year"] or "0")
            end = int(row["end_year"] or "9999")
            if start > end:
                raise ValueError("Reversed validity interval")
            yield a, norm(row["emissions_unit_id_epa"]), b, norm(row["generator_id"]), start, end


def reviewed_units(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    result = {}
    for sheet, n in (("unit_manual_matches", 6), ("unit_manual_excluded", 3)):
        table = workbook[sheet].iter_rows(max_col=n, values_only=True)
        fields = list(next(table))
        expected = {"CAMD_PLANT_ID", "CAMD_UNIT_ID", "CAMD_GENERATOR_ID"}
        if n == 6:
            expected.update(["EIA_PLANT_ID", "EIA_GENERATOR_ID"])
        if not expected.issubset(fields):
            raise ValueError("unexpected CAMD schema")
        result[sheet] = [dict(zip(fields, row, strict=True)) for row in table if row[0] is not None]
    workbook.close()
    return result


def audit_crosswalk(con, folder, *, examiner=None):
    oge = folder / "corrections.csv"
    camd = folder / "manual.xlsx"
    files = {
        "source_keys": download(
            f"https://raw.githubusercontent.com/catalyst-cooperative/camd-eia-crosswalk-latest/{CAMD}/epa_eia_crosswalk.csv",
            folder / "published.csv",
            blob="fe76e41d838bdfccb8448a60ad228159b06e3638",
        ),
        "oge": download(
            f"https://raw.githubusercontent.com/singularity-energy/open-grid-emissions/{OGE}/src/oge/reference_tables/epa_eia_crosswalk_manual.csv",
            oge,
            blob="db240bc0aa4ec3dd9620163f84d504709eedd984",
        ),
        "camd": download(
            f"https://raw.githubusercontent.com/catalyst-cooperative/camd-eia-crosswalk-latest/{CAMD}/manual_matches.xlsx",
            camd,
            blob="83249746ec23fb921144cdef244b1971133bdfc3",
        ),
    }
    for alias, (name, tag) in TABLES.items():
        path = folder / f"{alias}.parquet"
        files[alias] = download(BUCKET + name + ".parquet", path, etag=tag)
        con.read_parquet(str(path)).create_view(alias)
    mapping = list(read_manual(oge))
    source = reviewed_units(camd)

    def key(row):
        return int(row["CAMD_PLANT_ID"]), norm(row["CAMD_UNIT_ID"]), norm(row["CAMD_GENERATOR_ID"])

    with (folder / "published.csv").open(encoding="utf-8-sig", newline="") as stream:
        raw_keys = {
            key(row) for row in csv.DictReader(stream) if row["CAMD_PLANT_ID"] not in ("", "NA")
        }

    exclude = {key(r) for r in source["unit_manual_excluded"]}
    positive = {key(r) for r in source["unit_manual_matches"]}
    matched = {
        (key(r)[:2], int(r["EIA_PLANT_ID"]), norm(r["EIA_GENERATOR_ID"]))
        for r in source["unit_manual_matches"]
        if r["EIA_PLANT_ID"] is not None and r["EIA_GENERATOR_ID"] is not None
    }
    active = defaultdict(set)
    for p, u, y in con.execute(
        "select plant_id_epa,emissions_unit_id_epa,report_year from cems"
    ).fetchall():
        active[p, norm(u)].add(y)
    con.execute("create temp table wanted(b bigint)")
    wanted = {p for a, _, b, *_ in mapping for p in (a, b)} | {a for a, _, _ in exclude}
    con.executemany("insert into wanted values (?)", [(p,) for p in sorted(wanted)])
    generations = defaultdict(dict)
    for p, g, y, op in con.execute("""select b,generator_id,year(report_date),utility_id_eia
        from gen join wanted on plant_id_eia=b""").fetchall():
        generations[p, norm(g)][y] = op
    recorded = {
        (p, norm(u), b, norm(g), y)
        for p, u, b, g, y in con.execute("""
        select plant_id_epa,emissions_unit_id_epa,plant_id_eia,generator_id,report_year from native""").fetchall()
    }
    by_plant = Families()
    by_company = Families()
    totals = Counter()
    eligible = set()
    never_seen = set()
    for a, u, b, g, start, end in mapping:
        by_plant.connect([("epa", a), ("eia", b)])
        by_company.connect([("epa", a), ("eia", b)])
        if (a, u) not in active:
            totals["absent_cems_key"] += 1
            continue
        years = {y for y in active[a, u] if start <= y <= end and y in generations[b, g]}
        if not years:
            totals["no_same_year_generator"] += 1
            continue
        eligible.add((a, u, b, g))
        totals["resolved_rows"] += 1
        totals["also_in_manual_workbook"] += int(((a, u), b, g) in matched)
        if not any((a, u, b, g, y) in recorded for y in years):
            never_seen.add((a, u, b, g))
        for y in years:
            op = generations[b, g][y]
            if op is not None:
                by_company.connect([("eia", b), ("operator", op)])

    def link_counts(items):
        return {
            "distinct_links": len(items),
            "epa_plants": len({p for p, *_ in items}),
            "plant_components": len({by_plant.find(("epa", p)) for p, *_ in items}),
            "with_operators": len({by_company.find(("epa", p)) for p, *_ in items}),
        }

    exams, family = population(mapping, generations, active, recorded, exclude, raw_keys)
    splits = partition(exams, family)
    counts = {k: summarize(v, family) for k, v in splits.items()}
    if examiner and qualifies(counts):
        examiner(splits, family, recorded)
    return {
        "qualified": qualifies(counts),
        "split": counts,
        "population": summarize(exams, family),
        "camd_source_keys": len(raw_keys),
        "files": files,
        "oge_revision": OGE,
        "camd_revision": CAMD,
        "oge_rows": len(mapping),
        "oge_records": dict(totals),
        "eligible": link_counts(eligible),
        "no_native_edge_in_overlap": link_counts(never_seen),
        "workbook_unit_generator_keys": len(positive),
        "workbook_exclusions": len(exclude),
        "workbook_excluded_plants": len({k[0] for k in exclude}),
        "workbook_conflicts": len(positive & exclude),
        "workbook_exclusion_grain": "CAMD plant, unit and CAMD generator",
    }
