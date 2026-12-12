"""Check completeness and identity before evaluating a frozen prediction file."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from .crosswalk import audit_crosswalk
from .sources import TABLES, hosted

ARMS = ("native", "rules", "agreement", "assignment", "shared", "dataforge")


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


def development(rows, examples):
    for arm in ARMS:
        counts = Counter()
        for k, (_, expected) in examples.items():
            answers, action, reason, size, prior, ctx = rows[k]
            guess = answers[arm]
            status = (
                "exact"
                if guess == expected
                else "extra"
                if guess - expected
                else "partial"
                if guess
                else "miss"
            )
            counts[k[2] + "_" + status] += 1
            if arm == "dataforge":
                counts[reason + "_" + status] += 1
                if status != "exact":
                    p, u, _ = k

                    def marks(
                        key, p=p, u=u, ctx=ctx, answers=answers, expected=expected, guess=guess
                    ):
                        b, g = key
                        return "".join(
                            c
                            for c, t in zip(
                                "PUFHNEA",
                                [
                                    b == p,
                                    g == u,
                                    g in dict(ctx["slots"]),
                                    list(key) in ctx["prior"],
                                    key in answers["native"],
                                    key in expected,
                                    key in guess,
                                ],
                                strict=True,
                            )
                            if t
                        )

                    summary = sorted(
                        (
                            marks(tuple(key)),
                            status,
                            boiler,
                            round(mw / ctx["peak"], 1) if mw and ctx["peak"] else -1,
                        )
                        for key, mw, status, boiler in ctx["pool"]
                        if len(ctx["pool"]) < 10 or len(marks(tuple(key))) > 1
                    )
                    print("profile", reason, size, len(expected), str(summary)[:380])
        print("summary", arm, dict(sorted(counts.items())))


def main():
    hosted()
    import duckdb

    seal = json.loads(Path("seal.json").read_text())
    if seal["sha256"] != os.environ["PREDICTIONS"] or seal["candidate"] != os.environ["GITHUB_SHA"]:
        raise ValueError("Wrong predictions")
    with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:

        def examine(splits, family, recorded):
            examples = splits["dev"]
            rows = read_predictions(con, recorded, examples, seal)
            development(rows, examples)

        audit = audit_crosswalk(con, Path(tmp), examiner=examine)
        if not audit["qualified"] or any(audit["files"][k] != seal["inputs"][k] for k in TABLES):
            raise ValueError("Audit or source mismatch")


if __name__ == "__main__":
    main()
