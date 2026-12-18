"""Public evidence types for the sealed, single-calendar lab."""

from __future__ import annotations

import re
from typing import Any


def coverage(x: dict[str, Any]) -> str:
    notices = [d["text"] for d in x["papers"] if d["issuer"] == x["registrar"]]
    if len(notices) != 1:
        return "unknown"
    if notices[0] == "Roster sealed. Dispatch journal closed.":
        return "closed"
    if notices[0] == "Roster sealed. Dispatch journal partial.":
        return "fragment"
    if notices[0].startswith("Roster sealed. Copy of SELECT ") and " WHERE " in notices[0]:
        return "filtered"
    return "unknown"


def lineage(x: dict[str, Any]) -> dict[str, Any]:
    """Document why a historical query is at most a candidate."""
    history = {}
    for d in x["papers"]:
        if d["issuer"] in x["powers"][x["recipient"]] or d["issuer"] == x["registrar"]:
            continue
        query = re.fullmatch(
            r"SELECT COUNT\(DISTINCT (\w+)\) FROM (\w+) WHERE (\w+) (.+)", d["text"]
        )
        if query:
            history[d["id"]] = {
                "status": "candidate",
                "source": query[2],
                "grain": query[1],
                "filter": [query[3], query[4]],
                "authority": False,
            }
        else:
            history[d["id"]] = {"status": "advisory", "text": d["text"], "authority": False}
    for paper in x.get("unverified", []):
        history["raw/" + paper["id"]] = {
            "status": "unverified issuer",
            "authority": False,
            "text": paper["text"],
        }
    return history
