"""Verify generator and combustor membership using PUDL and an independent closure."""

from __future__ import annotations

import ast
import collections
import itertools
from collections import defaultdict

import networkx as nx
import pandas as pd

from .audit import REV, Families, download
from .sources import EXTRA, load_tables

GLUE = "dcb48d28f575972dbd1498d87f59cdd81b59364c"


def load_pudl(folder):
    src = folder / "glue.py"
    pin = download(
        f"https://raw.githubusercontent.com/catalyst-cooperative/pudl/{REV}/src/pudl/dagster/assets/core/glue.py",
        src,
        blob=GLUE,
    )
    names = {"_prep_for_networkx", "_subplant_ids_from_prepped_crosswalk", "make_subplant_ids"}
    funcs = [
        fn
        for fn in ast.parse(src.read_bytes()).body
        if isinstance(fn, ast.FunctionDef) and fn.name in names
    ]
    if {fn.name for fn in funcs} != names:
        raise ValueError("Incomplete native routine")
    scope = {"pd": pd, "nx": nx, "repeat": itertools.repeat, "collections": collections}
    exec(compile(ast.Module(funcs, []), str(src), "exec"), scope)
    return scope["make_subplant_ids"], pin


def inventory(con, folder, seal):
    pins = load_tables(con, folder, {"boilers": EXTRA["boilers"]})
    if pins["boilers"] != seal["inputs"]["boilers"]:
        raise ValueError("Association source mismatch")
    mw = {
        (b, g.strip(), y): cap
        for b, g, y, cap in con.execute("""
          select plant_id_eia,generator_id,year(report_date),capacity_mw from gen""").fetchall()
        if g
    }
    units = {}
    for (
        b,
        g,
        y,
        unit,
    ) in con.execute("""select distinct plant_id_eia,generator_id,year(report_date),unit_id_pudl
            from boilers where generator_id is not null and unit_id_pudl is not null""").fetchall():
        if units.setdefault((b, g.strip(), y), int(unit)) != unit:
            raise ValueError("Conflicting group assignment")
    return mw, units


def scope_rows(edges, sites, mw, units):
    """One record per edge, plus each unlinked generator in each affected plant-year."""
    used = set()
    for p, u, y, b, g in sorted(edges):
        if (b, y) in sites:
            used.add((b, g, y))
            yield b, y, p, u, g, units.get((b, g, y))
    for b, g, y in sorted(mw):
        if (b, y) in sites and (b, g, y) not in used:
            yield b, y, b, None, g, units.get((b, g, y))


def reference(records):
    graph = Families()
    entities = set()
    for b, y, p, u, g, unit in records:
        gen = (b, y, "generator", g)
        members = [gen]
        if u is not None:
            members.append((b, y, "combustor", p, u))
        entities.update(members)
        if unit is not None:
            members.append((b, y, "unit", unit))
        graph.connect(members)
    groups = defaultdict(set)
    for obj in entities:
        groups[graph.find(obj)].add(obj)
    return {obj: frozenset(groups[graph.find(obj)]) for obj in entities}


def read_native(records, make):
    # PUDL groups one plant at a time. Namespace each plant by its year, and
    # each combustor by EPA plant to avoid cross-year or cross-plant aliases.
    sites = {}
    rows = []
    for b, y, p, u, g, unit in records:
        plant = sites.setdefault((b, y), len(sites))
        rows.append((plant, p, f"{p}/{u}" if u is not None else None, g, unit, b, y))
    if not rows:
        return {}
    frame = pd.DataFrame(
        rows,
        columns=[
            "plant_id_eia",
            "plant_id_epa",
            "emissions_unit_id_epa",
            "generator_id",
            "unit_id_pudl",
            "site",
            "period",
        ],
    )
    result = make(frame)
    groups = defaultdict(set)
    for row in result.itertuples(index=False):
        group = groups[row.site, row.period, row.subplant_id]
        group.add((row.site, row.period, "generator", row.generator_id))
        if pd.notna(row.emissions_unit_id_epa):
            group.add(
                (
                    row.site,
                    row.period,
                    "combustor",
                    row.plant_id_epa,
                    row.emissions_unit_id_epa.split("/", 1)[1],
                )
            )
    index = {item: frozenset(members) for members in groups.values() for item in members}
    if len(index) != sum(map(len, groups.values())):
        raise AssertionError("Multiple groups for one entity")
    return index


def signatures(index):
    units = defaultdict(set)
    for obj, members in index.items():
        if obj[2] == "combustor":
            b, y, _, p, u = obj
            units[p, u, y].update(members)
    return units


def affected_capacity(members, mw):
    """Distinct MW within a component, never summed across overlapping cases."""
    return sum(mw.get((obj[0], obj[3], obj[1])) or 0 for obj in members if obj[2] == "generator")
