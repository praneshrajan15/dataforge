"""Run inside a disposable, unprivileged directory containing only the lawful view."""

import csv
import io
import json
import os
import runpy
import sys
from pathlib import Path


def native(target, grant, sources):
    solve = runpy.run_path("control.py")["plan"]
    result = solve(target, grant, sources)
    edits = [d for d in result["decisions"] if d["action"] == "repair"]
    if edits:
        before = target.read_bytes()
        table = list(csv.reader(io.StringIO(before.decode())))
        position = table[0].index(json.loads(grant.read_bytes())["column"])
        for row, decision in zip(table[1:], result["decisions"], strict=True):
            if decision["action"] == "repair":
                row[position] = decision["new"]
        with Path("next").open("w", newline="") as out:
            csv.writer(out).writerows(table)
        Path("backup").write_bytes(before)
        if solve(target, grant, sources) != result or target.read_bytes() != before:
            raise ValueError("stale")
        os.replace("next", target)
        if list(csv.reader(io.StringIO(target.read_text()))) != table:
            raise ValueError("readback")
        Path("after").write_bytes(target.read_bytes())
    return result


def candidate(target, grant, sources):
    from dataforge import evidence

    result = evidence.plan(target, grant, sources)
    if result["write"]:
        receipt = evidence.apply(target, grant, sources, result["digest"])
        if receipt["status"] != "applied":
            raise ValueError(receipt)
        Path("receipt").write_text(json.dumps(receipt))
    return result


def prior(target):
    from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline

    result = run_repair_pipeline(RepairPipelineRequest(source_path=target))
    if result.receipt.applied:
        raise ValueError("historical preview changed the reader")
    return {"suggestions": [[s.row, s.column, s.new_value] for s in result.receipt.suggested_fixes]}


def main(method, stage):
    target = Path("trips.csv").resolve()
    inputs = target, Path("grant").resolve(), Path("desk").resolve()
    if stage == "recover":
        if method == "candidate":
            from dataforge import evidence

            receipt = json.loads(Path("receipt").read_bytes())
            if evidence.undo(target, receipt["txn_id"], receipt["head"])["status"] != "reverted":
                raise ValueError("undo")
        else:
            if target.read_bytes() != Path("after").read_bytes():
                raise ValueError("later edit")
            os.replace("backup", target)
        return
    if method == "prior":
        observed = prior(target)
    else:
        result = (native if method == "native" else candidate)(*inputs)
        observed = {"queries": result["queries"], "decisions": [
            {k: d[k] for k in ("key", "action", "new", "citations", "channels")}
            for d in result["decisions"]
        ]}
    Path("out").write_text(json.dumps(observed))


if __name__ == "__main__":
    main(*sys.argv[1:])
