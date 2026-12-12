"""One process for the two frozen decision functions. Inputs come from synthetic clients."""

import json
import sys

from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.ordinary import ordinary


def evaluate(payload):
    record = parse(payload)
    native, changes = ordinary(record.model_dump())
    return {"dataforge": decide(record), "ordinary": {"decision": native, "proposal": changes}}


if __name__ == "__main__":
    print(json.dumps(evaluate(sys.stdin.buffer.read(262145))))
