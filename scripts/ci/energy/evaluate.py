"""Check completeness and identity before evaluating a frozen prediction file."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path

from .crosswalk import audit_crosswalk
from .measure import grade
from .sources import TABLES, hosted

ARMS = ("native", "rules", "agreement", "assignment", "shared", "calibrated", "dataforge")


def read_predictions(con, recorded, examples, seal):
    path = Path("blind.jsonl")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != seal["sha256"]:
            raise ValueError("Seal mismatch")
    unseen = {
        (p, (u or "").strip(), y)
        for p, u, y in con.execute(
            "select distinct plant_id_epa,emissions_unit_id_epa,report_year from cems"
        ).fetchall()
    }
    if len(unseen) != seal["rows"]:
        raise ValueError("Wrong universe size")
    selected = {(p, u, y): label for (p, u, label), (y, _) in examples.items()}
    if len(selected) != len(examples):
        raise ValueError("Duplicated example")
    known = defaultdict(set)
    for p, u, b, g, y in recorded:
        if b and g:
            known[p, u, y].add((b, g))
    rows = {}
    with path.open() as stream:
        for line in stream:
            p, u, y, answer, action, reason, alternatives, size, prior, context = json.loads(line)
            key = p, u, y
            unseen.remove(key)
            if set(answer) != set(ARMS) or sorted(known.get(key, set())) != list(map(tuple, prior)):
                raise ValueError("Baseline or arm mismatch")
            if key not in selected:
                continue
            answers = {name: frozenset(map(tuple, keys)) for name, keys in answer.items()}
            if any(keys & known[key] for keys in answers.values()):
                raise ValueError("Existing link proposed")
            rows[p, u, selected[key]] = answers, action, reason, size, bool(prior), context
    if unseen or rows.keys() != examples.keys():
        raise ValueError("Incomplete roster")
    return rows


def main():
    hosted()
    import duckdb

    seal = json.loads(Path("seal.json").read_text())
    split = os.environ.get("PARTITION", "dev")
    if split not in {"dev", "test"}:
        raise ValueError("Unrecognized partition")
    if (
        seal["sha256"] != os.environ["PREDICTIONS"]
        or seal["candidate"] != os.environ["GITHUB_SHA"]
        or seal["run"] != os.environ["GITHUB_RUN_ID"]
    ):
        raise ValueError("Wrong predictions")
    result = {}
    with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:

        def examine(splits, family, recorded):
            examples = splits[split]
            rows = read_predictions(con, recorded, examples, seal)
            result.update(grade(rows, examples, family, recorded, con, Path(tmp), seal, ARMS))

        audit = audit_crosswalk(con, Path(tmp), examiner=examine)
        if not audit["qualified"] or any(audit["files"][k] != seal["inputs"][k] for k in TABLES):
            raise ValueError("Audit or source mismatch")
    result.update({"seal": seal, "partition": split, "audit": audit})
    Path(f"{split}.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    )
    print("score", split, result["checks"])
    for name, arm in result["methods"].items():
        counts = arm["counts"]
        print(
            "summary",
            name,
            arm["mean_family"],
            {
                k: counts[k]
                for k in ("add_direct_exact", "add_verified", "unverified_cases", "review_queue")
            },
        )


if __name__ == "__main__":
    main()
