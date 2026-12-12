"""Public observations only. No review files, inferred CEMS plant IDs or examiner roster."""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
import time
from collections import Counter
from pathlib import Path
from urllib.error import URLError

from .audit import BUCKET, download

TABLES = {
    "cems": ("out_epacems__yearly_operational_characteristics", "dcc19e023151611e9168b0ee781391cd"),
    "gen": ("core_eia860__scd_generators", "309f2048148f1ac981a56d9ab0eef57e"),
    "native": ("core_epa__assn_eia_epacamd", "db760f55365cc703cbd8b2c301668a0b"),
}
EXTRA = {
    "boilers": ("core_eia860__assn_boiler_generator", "49addfff40f51a4b69b00b2c97fa646a"),
    "filled": ("core_epa__assn_eia_epacamd_subplant_ids", "85f227c2768c4152aab3fe556143bef5"),
}
# EPA CAMPD facility bulk file versions, in ascending year order.
FACILITY = dict(
    enumerate(
        [
            "e9ba3b2ed53de14d611e4918844ff624-1",
            "0f43fd0400e22168cecaafa8d053e8f4-1",
            "067a3ae8a9a7c38d1c2e90983f4428bb-1",
            "3d78693adf265f807cddc61569920ec1-1",
            "4fe5ac5f6ab0000ea1c26f86a9c32aac-1",
            "d0ae621a4c6aedecee452f0bdf488e0a-1",
            "95c4e97d5a5fd5e9be42fbf205b05eea-1",
            "d430b8a626f43460940ad647dad3a843-1",
            "4aaaf53deea56e95ba10c841bcafd880-1",
            "f23373b633877f8ca9a08c14cc384c68-1",
            "25b92f74fc311ad02f98677a10c13fa0-1",
            "ee6c193859c5ce491184d8fdbb082a69-1",
            "1e2345d33df858f64652eb030000643a-1",
            "4bd7f9c69f96e92b206e18cc59ea276a-1",
            "54dcb2cb3647fa2f5b93c52f5df4da7a-1",
            "01cd34c1589880dcce1460a9f8cadc5b-1",
            "8e3af4206d92259c706de668d8f5feef-1",
            "9722ad06459e4385d2156de1b3061e4c-1",
            "e928f31c2c98d82658c201c571c7173f-1",
            "5e61b202383a7db46e0256903201e3f8-1",
            "ab2c39908b1a6e693d772f618181a8fd-1",
            "cca145450a7a66f0b23ea9da321a84e0-1",
            "f07c462c44286d3739b0aff0df78c4d0-1",
            "e89729266eb75edd2a301b3944f08f28-1",
            "3ba87f3cab8572573f51e2059bd01c8a-1",
            "4305ae32da362841717992730b87306a-1",
            "55626448153030b5a767becd99804ccf-1",
            "871ee28b148e45c9f2b57ba7ac02addc-1",
            "7bda7660b087e68149202b8b3dba47a6-1",
            "802ebe60eacc6e9630527f7f8852e4a9-1",
            "fa12b94a6e5e840f659d57f8b4620d24-1",
        ],
        1995,
    )
)
ASSOCIATIONS = "Associated Generators & Nameplate Capacity (MWe)"


def hosted():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Hosted runner required")


def load_tables(con, folder, tables):
    files = {}
    for alias, (name, tag) in tables.items():
        path = folder / f"{alias}.parquet"
        files[alias] = download(BUCKET + name + ".parquet", path, etag=tag)
        con.read_parquet(str(path)).create_view(alias)
    return files


def facilities(folder, files):
    for year, tag in FACILITY.items():
        path = folder / f"{year}.csv"
        url = f"https://api.epa.gov/easey/bulk-files/facility/facility-{year}.csv"
        for attempt in range(3):
            try:
                files[str(year)] = download(url, path, etag=tag)
                break
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if int(row["Year"]) != year:
                    raise ValueError("Wrong facility year")
                yield (
                    int(row["Facility ID"]),
                    row["Unit ID"].strip(),
                    year,
                    row[ASSOCIATIONS].strip(),
                )
        path.unlink()


def inspect():
    hosted()
    import duckdb

    with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:
        tables = TABLES | EXTRA
        files = load_tables(con, Path(tmp), tables)
        for k in tables:
            print("columns", k, con.table(k).columns, flush=True)
        masked = Counter()
        for _, _, _, value in facilities(Path(tmp), files):
            masked[re.sub("[A-Za-z]+", "L", re.sub("[0-9]+", "N", value))] += 1
        print("shapes", json.dumps(masked.most_common(12)))


if __name__ == "__main__":
    inspect()
