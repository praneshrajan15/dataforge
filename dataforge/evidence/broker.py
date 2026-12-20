"""Read one steward-authorized offline reply in a disposable process."""

import sys
from pathlib import Path

from dataforge.evidence.authority import HEX, matches, read, require, wire
from dataforge.transactions.strict_json import decode


def fetch(sources: Path, page: str) -> bytes:
    """Only body IDs can name a page on this medium."""
    require(matches(page, HEX), "Invalid page ID.")
    path = sources.with_suffix(".replies") / (page + ".json")
    require(path.resolve() == path, "Redirected reply.")
    try:
        path.stat()
        return wire(decode(read(path)))
    except FileNotFoundError:
        return b"null"


if __name__ == "__main__":
    sys.stdout.buffer.write(fetch(Path(sys.argv[1]), sys.argv[2]))
