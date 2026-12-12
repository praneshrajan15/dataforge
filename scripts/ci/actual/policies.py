"""One process for the two frozen decision functions. Inputs come from synthetic clients."""

import json
import sys

from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.ordinary import ordinary


def evaluate(payload):
    record = parse(payload)
    native, changes = ordinary(record.model_dump())
    return {"dataforge": decide(record), "ordinary": {"decision": native, "proposal": changes}}


def match(snapshot):
    result = evaluate(json.dumps(snapshot).encode())
    candidate = result["dataforge"]
    if (
        # The bulk adapter only deletes equivalent, unedited v1 parents.
        # It cannot apply a payee reassignment.
        snapshot["version"] != "actual_pair_v1"
        or candidate["decision"] != "repair"
        or result["ordinary"]["proposal"] != candidate["proposal"]
        or any(row["notes"] or row["splits"] or row["category"] for row in snapshot["rows"])
    ):
        raise ValueError("Expected unedited, independently matched imports")
    return candidate["proposal"]["drop"]


if __name__ == "__main__":
    if sys.argv[1:] == ["batch"]:
        snapshots = json.loads(sys.stdin.buffer.read(4_000_000))
        if len(snapshots) not in (1, 26, 100, 1000):
            raise ValueError("Unknown fixture size")
        print(json.dumps([match(s) for s in snapshots]))
    else:
        print(json.dumps(evaluate(sys.stdin.buffer.read(262145))))
