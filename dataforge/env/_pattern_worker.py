"""Run one regex scan in an isolated Python process using only the standard library."""

import json
import re
import sys


def main() -> None:
    pattern, values, expect_match, limit = json.load(sys.stdin)
    try:
        compiled = re.compile(pattern)
    except (re.error, OverflowError, RecursionError) as exc:
        json.dump({"error": f"Invalid regex: {exc}"}, sys.stdout)
        return

    indices: list[int] = []
    count = 0
    for index, value in enumerate(values):
        if bool(compiled.search(value)) == expect_match:
            count += 1
            if len(indices) < limit:
                indices.append(index)
    json.dump({"indices": indices, "total_matches": count}, sys.stdout)


if __name__ == "__main__":
    main()
