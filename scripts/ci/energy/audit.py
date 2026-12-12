"""Count independent FERC-EIA cases on an isolated hosted runner. Never export rows."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

REV = "35fb1c92c7c25c31dcdd459bd8673cd142c6c673"
SOURCE = (
    f"https://raw.githubusercontent.com/catalyst-cooperative/pudl/{REV}/src/pudl/package_data/glue/"
)
BUCKET = "https://s3.us-west-2.amazonaws.com/pudl.catalyst.coop/v2026.12.0/"
LABELS = {
    "train": "91ba354541967511aabd6d7383173ad5013f1452",
    "one_to_many": "1bdc27c6f9c27db48f8ae269d2b85372d984be5c",
    "null": "3dd9eed605094dd5fc1e6c3cbbf2e3d83c1277cb",
}
TABLES = {
    "ferc": ("out_ferc1__yearly_all_plants", "7aecbd2b3ccdf562b6830658d460bd65"),
    "parts": ("out_eia__yearly_plant_parts", "2ebf991cb1338c3450534242ece15f5f-3"),
    "owner": ("out_eia__yearly_generators_by_ownership", "d426f824ee521f7927a3d4db4993b8e3"),
}


def download(url, path, *, blob=None, etag=None):
    sha = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=90) as src, path.open("wb") as out:
        if etag and src.headers.get("ETag", "").strip('"') != etag:
            raise ValueError(f"Unexpected version for {path.name}")
        while chunk := src.read(1024 * 1024):
            sha.update(chunk)
            out.write(chunk)
    size = path.stat().st_size
    if blob:
        header = f"blob {size}\0".encode()
        if hashlib.sha1(header + path.read_bytes(), usedforsecurity=False).hexdigest() != blob:
            raise ValueError(f"Unexpected Git blob for {path.name}")
    return {"sha256": sha.hexdigest(), "bytes": size}


class Families:
    """Transitive closure over typed identifiers. Years never split an entity."""

    def __init__(self):
        self.parent = {}

    def find(self, x):
        p = self.parent
        p.setdefault(x, x)
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def connect(self, keys):
        first, *others = keys
        for x in others:
            self.parent[self.find(x)] = self.find(first)


def family_counts(cases, ids):
    graph = Families()
    for keys in ids.values():
        graph.connect(keys)
    size = Counter()
    strata = defaultdict(set)
    for case, label in cases.items():
        family = graph.find(ids[case][0])
        size[family] += 1
        strata[label].add(family)
    return {
        "families": len(size),
        "largest": max(size.values(), default=0),
        "families_per_stratum": {k: len(v) for k, v in sorted(strata.items())},
        "effective_if_row_weighted": round(
            sum(size.values()) ** 2 / max(1, sum(v * v for v in size.values())), 2
        ),
    }


def inventory(con, folder):
    files = {}
    for name, blob in LABELS.items():
        path = folder / f"{name}.csv"
        files[name] = download(SOURCE + f"eia_ferc1_{name}.csv", path, blob=blob)
        con.read_csv(str(path), header=True, all_varchar=True).create_view("labels_" + name)
    for name, (table, etag) in TABLES.items():
        path = folder / f"{name}.parquet"
        files[name] = download(BUCKET + table + ".parquet", path, etag=etag)
        con.read_parquet(str(path)).create_view(name)
    return files


def audit(con):
    from .membership import check_membership

    def rows(q):
        return con.execute(q).fetchall()

    def scalar(q):
        return rows(q)[0][0]

    stats = {}
    edges = defaultdict(lambda: defaultdict(set))
    for name in LABELS:
        field = "NULL" if name == "null" else "record_id_eia"
        records = rows(f"select record_id_ferc1, {field} from labels_{name}")
        for f, e in records:
            if not f:
                raise ValueError("Missing FERC key")
            edges[name][f].add(re.sub(r"\s+", "_", e.strip().lower()) if e else None)
        stats[name] = {
            "rows": len(records),
            "records": len(edges[name]),
            "distinct_pairs": sum(map(len, edges[name].values())),
        }
    covered = set().union(*edges.values())
    con.execute("""create temp table reviewed as
        select record_id_ferc1 as f from labels_train union
        select record_id_ferc1 from labels_one_to_many union
        select record_id_ferc1 from labels_null""")
    ferc = defaultdict(list)
    for f, *values in rows("""select record_id, utility_id_ferc1, plant_id_pudl,
            utility_id_pudl, report_year from ferc join reviewed on record_id=f"""):
        ferc[f].append(values)
    con.execute(r"""create temp table targets as
        select distinct regexp_replace(lower(trim(record_id_eia)), '\s+', '_','g') as e
        from (select record_id_eia from labels_train union all
              select record_id_eia from labels_one_to_many)""")
    parts = defaultdict(list)
    for e, *values in rows("""select record_id_eia, plant_id_eia, utility_id_eia,
            year(report_date), plant_part from parts join targets on record_id_eia=e"""):
        parts[e].append(values)
    excluded = Counter()
    cases, ids, raw = {}, {}, {}
    for f in sorted(covered):
        if len(ferc[f]) != 1:
            excluded["duplicate_filing" if ferc[f] else "unresolved_filing"] += 1
            continue
        utility, plant, company, year = ferc[f][0]
        if utility is None:
            excluded["missing_respondent"] += 1
            continue
        raw[f] = [("respondent", utility)]
        ids[f] = raw[f].copy()
        if plant is not None:
            ids[f].append(("pudl_plant", plant))
        if company is not None:
            ids[f].append(("pudl_utility", company))
        group = f in edges["one_to_many"]
        negative = f in edges["null"]
        targets = edges["one_to_many" if group else "train"].get(f, set())
        problem = None
        for e in targets:
            if len(parts[e]) != 1:
                problem = "unresolved_or_duplicate_part"
                continue
            ep, eu, ey, kind = parts[e][0]
            if ey != year or ep is None or eu is None or kind == "plant_match_ferc1":
                problem = "invalid_or_derived_part"
                continue
            ids[f].extend([("eia_plant", ep), ("eia_utility", eu)])
        if negative and targets:
            problem = "contradictory_negative"
        elif group and (len(targets) < 2 or f not in edges["train"]):
            problem = "incomplete_group"
        elif not group and not negative and len(targets) != 1:
            problem = "multiple_single_labels"
        if problem:
            excluded[problem] += 1
            continue
        cases[f] = "no_match" if negative else "group" if group else "single"
    assert len(cases) + sum(excluded.values()) == len(covered)
    strict = family_counts(cases, ids)
    membership, resolved = check_membership(con, cases, edges)
    independent = rows("""
        select count(distinct utility_id_ferc1), count(distinct record_id)
        from ferc where record_id in (
          select record_id_ferc1 from labels_null union all
          select record_id_ferc1 from labels_train union all
          select record_id_ferc1 from labels_one_to_many)""")[0]
    if independent != (len({v[0] for v in raw.values()}), len(raw)):
        raise ValueError("Independent respondent count differs")
    return {
        "membership": membership,
        "after_membership": family_counts(resolved, ids),
        "sql_distinct_respondents": independent[0],
        "sql_distinct_resolved_filing_keys": independent[1],
        "inputs": stats,
        "reviewed_union": len(covered),
        "filings_in_release": scalar("select count(*) from ferc"),
        "unreviewed_filing_rows": scalar(
            "select count(*) from ferc anti join reviewed on record_id=f"
        ),
        "label_derived_part_rows": scalar(
            "select count(*) from parts where plant_part='plant_match_ferc1'"
        ),
        "id_resolved": dict(Counter(cases.values())),
        "excluded": dict(excluded),
        "all_linked": strict,
        "respondent_only": family_counts(cases, raw),
        "max_distinct_respondents_before_exclusions": len({v[0] for v in raw.values()}),
        "status": "insufficient" if strict["families"] <= 100 else "needs_membership_audit",
    }


def main():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Hosted runner required")
    import duckdb

    from .crosswalk import audit_crosswalk

    with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:
        con.execute("set threads=2")
        con.execute("set memory_limit='3GB'")
        files = inventory(con, Path(tmp))
        report = {
            "source": "Catalyst Cooperative PUDL v2026.12.0, CC BY 4.0",
            "doi": "10.5281/zenodo.25027267",
            "upstream": REV,
            "candidate": os.environ["GITHUB_SHA"],
            "run": os.environ["GITHUB_RUN_ID"],
            "files": files,
            "counts": audit(con),
        }
        print(json.dumps(report["counts"], sort_keys=True))
        report["alternate"] = audit_crosswalk(con, Path(tmp))
        print(
            json.dumps(
                {k: v for k, v in report["alternate"].items() if k != "files"}, sort_keys=True
            )
        )
        Path("audit.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
