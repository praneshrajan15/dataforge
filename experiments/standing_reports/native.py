"""Maintained upstream projection with the same discovery and receiver infrastructure."""

import json
import sys
from pathlib import Path

from dataforge.reports.autonomous.language import Program
from dataforge.reports.autonomous.worker import operate


def project(policy, unit, pending):
    return Program("base", ("id","period","event"), "sum", unit, int(policy=="gross"),
                   "closed" if pending else "open", 1, "nearest"), 1


if __name__ == "__main__":
    for result in operate(Path(sys.argv[2]), sys.argv[1], "--once" in sys.argv, project):
        print(json.dumps(result), flush=True)
