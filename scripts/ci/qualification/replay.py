"""Verify retained signed history without a publisher secret or live database."""

import base64
import copy
import json
import sys
import zlib
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from judge import audit

parts = []
for line in Path(sys.argv[1]).read_text().splitlines():
    prefix, installation, label, index, data = line.split()
    assert [prefix, installation, label, index] == [
        "SEALED",
        "enginekeep",
        "ledger",
        str(len(parts)),
    ]
    parts.append(data)
ledger = json.loads(zlib.decompress(base64.b64decode("".join(parts), validate=True)))
assert ledger["seed"] == 83 and ledger["wave"] == 0 and ledger["medium"] == "linked"
counts = audit(ledger)
assert counts["deliveries"] == 11 and counts["corrections"] == 3
assert counts["policyOpen"] == 3 and counts["avoidable"] == 0
for label in ("drop", "edit", "reorder"):
    damaged = copy.deepcopy(ledger)
    history = damaged["history"]
    if label == "drop":
        del history["Local/3/2"]
    elif label == "edit":
        history["Group/3/3"][-1]["body"]["claims"]["siteA"] = [0]
    else:
        history["Group/3/3"][-2] = history["Group/3/4"][-2]
    try:
        audit(damaged)
    except (InvalidSignature, AssertionError, ValueError):
        continue
    raise AssertionError(f"accepted altered history: {label}")
print("REPLAY signed history verified and three corruptions refused")
