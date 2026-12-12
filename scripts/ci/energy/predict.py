"""Predict the entire public CEMS universe before joining any reviews."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from dataforge.energy_links import Generator, Observation, propose

from .rivals import METHODS
from .sources import EXTRA, TABLES, facilities, hosted, load_tables


def parse(value):
    slots = set()
    if not value:
        return ()
    for entry in value.split(","):
        match = re.fullmatch(r"(.+?)\s*\((\d+(?:\.\d+)?)\)", entry.strip())
        if not match:
            return None
        slots.add((match[1].strip(), float(match[2])))
    return tuple(sorted(slots))


def observations(con, folder, files):
    files.update(load_tables(con, folder, TABLES | EXTRA))
    listed = {}
    for p, u, y, value in facilities(folder, files):
        key = p, u, y
        parsed = parse(value)
        listed[key] = parsed if listed.get(key, parsed) == parsed else None
    boiler = defaultdict(set)
    for b, g, y, k in con.execute(
        "select plant_id_eia,generator_id,year(report_date),boiler_id from boilers"
    ).fetchall():
        if k and g:
            boiler[b, g.strip(), y].add(k.strip())
    by_plant = defaultdict(dict)
    for b, g, y, mw, status, retirement in con.execute(
        """select plant_id_eia,generator_id,year(report_date),capacity_mw,
        operational_status,year(generator_retirement_date) from gen"""
    ).fetchall():
        if g:
            k = b, g.strip()
            rec = Generator(k, mw, frozenset(boiler.get((*k, y), ())), status or "", retirement)
            row = by_plant[b, y]
            if row.setdefault(k, rec) != rec:
                raise ValueError("ambiguous annual generator key")
    history = defaultdict(lambda: defaultdict(set))
    links = defaultdict(set)
    plants = defaultdict(set)
    for table in ("native", "filled"):
        year = "report_year" if table == "native" else "null"
        for p, u, b, g, y in con.execute(
            f"select plant_id_epa,emissions_unit_id_epa,plant_id_eia,generator_id,{year} from {table}"
        ).fetchall():
            if p and u and b and g:
                plants[p].add(b)
                if y is not None:
                    history[p, u.strip()][y].add((b, g.strip()))
                else:
                    links[p, u.strip()].add((b, g.strip()))
    keys = con.execute("""select plant_id_epa,trim(emissions_unit_id_epa),report_year,
      max(max_gross_load_mw) from cems group by 1,2,3 order by 1,2,3""").fetchall()
    peers = defaultdict(set)
    for p, u, y, _ in keys:
        if u:
            peers[p, y].add(u)
    for p, u, y, peak in keys:
        u = u or ""
        pool = {k: g for b in sorted(plants[p] | {p}) for k, g in by_plant.get((b, y), {}).items()}
        past = history[p, u]
        slots = listed.get((p, u, y), ())
        yield Observation(
            p,
            u,
            y,
            tuple(pool[k] for k in sorted(pool)),
            slots or (),
            frozenset(past.get(y, ())),
            frozenset(links[p, u] & pool.keys()),
            tuple((t, frozenset(v)) for t, v in sorted(past.items()) if t != y),
            peak,
            slots is None,
            tuple(
                (t, frozenset((p, label) for label, _ in neighbors))
                for t in (y - 2, y - 1, y + 1, y + 2)
                if (neighbors := listed.get((p, u, t)))
            ),
            frozenset(peers[p, y]),
        )


def decide(o, elapsed):
    answers = {}
    for name, method in METHODS.items():
        start = time.perf_counter_ns()
        answers[name] = sorted(method(o))
        elapsed[name] += time.perf_counter_ns() - start
    start = time.perf_counter_ns()
    d = propose(o)
    elapsed["dataforge"] += time.perf_counter_ns() - start
    answers["dataforge"] = sorted(d.additions)
    allowed = {g.key for g in o.candidates} - o.existing
    if any(not set(value) <= allowed for value in answers.values()):
        raise ValueError("Attempted non-increment or absent generator")
    return [
        o.plant,
        o.unit,
        o.year,
        answers,
        d.action,
        d.reason,
        [sorted(s) for s in d.alternatives],
        len(o.listed),
        [list(x) for x in sorted(o.existing)],
        {
            "slots": list(o.listed),
            "prior": sorted({k for _, s in o.history for k in s}),
            "nearby": sorted({k for _, s in o.adjacent for k in s}),
            "boiler": sorted(g.key for g in o.candidates if o.unit in g.boilers),
        },
    ]


def main():
    hosted()
    import resource

    import duckdb

    files = {}
    elapsed = Counter()
    actions = Counter()
    digest = hashlib.sha256()
    count = 0
    begin = time.monotonic()
    with (
        tempfile.TemporaryDirectory() as tmp,
        duckdb.connect() as con,
        Path("blind.jsonl").open("wb") as out,
    ):
        con.execute("set threads=2")
        for o in observations(con, Path(tmp), files):
            row = decide(o, elapsed)
            actions[row[4]] += 1
            line = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
            out.write(line)
            digest.update(line)
            count += 1
    result = {
        "candidate": os.environ["GITHUB_SHA"],
        "run": os.environ["GITHUB_RUN_ID"],
        "source": "PUDL v2026.12.0 CC BY 4.0 and EPA CAMPD 1995-2025",
        "inputs": files,
        "wall_s": round(time.monotonic() - begin, 3),
        "method_s": {k: round(v / 1e9, 5) for k, v in elapsed.items()},
        "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "rows": count,
        "actions": dict(actions),
        "sha256": digest.hexdigest(),
    }
    Path("seal.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("receipt", json.dumps({k: v for k, v in result.items() if k != "inputs"}))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as f:
        print("sha256=" + digest.hexdigest(), file=f)


if __name__ == "__main__":
    main()
