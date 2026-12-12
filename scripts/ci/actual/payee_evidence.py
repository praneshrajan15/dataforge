"""Replay saved synthetic Actual events and derive the public account comparison."""

from __future__ import annotations

import json
from pathlib import Path

from .payee_readback import IMPORTED, NOTE, SELECTED, _index, _receiver, verify
from .readback import check, digest

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "tests/fixtures/duplicate_import/payee"
OUTPUT = ROOT / "playground/web/public/recovery/payee-results.js"
BEFORE = "48996748531"
AFTER = "48997528780"
COMMITS = {
    BEFORE: "6f1e9dd494e19890c841d7d5c11b0dcc8237643a",
    AFTER: "e623c179254999e167dad42f2207e80e1222b882",
}
BASE = "dff38379a67656f77bbd36adb255bf80c5485a68"
DECEMBER = "50f3cd0c43cf728ea6d3902bc0b71db97b7cd237"


def observe(trace, anchor):
    """Inspect only shared observations. Early captures lack the new inheritance evidence."""
    header = {k: v for k, v in trace.items() if k not in ("head", "events")}
    head = digest(dict(header, events=[]))
    for event in trace["events"]:
        head = digest([head, event])
    check(head == anchor == trace["head"], "unanchored observation")
    events = _index(trace["events"], "name")
    check(trace["events"][-1]["name"] == "incident completed", "unfinished")
    chosen = events["payee evidence"]
    check(chosen["editor"] == chosen["selected"]["name"] == SELECTED, "wrong choice")
    fresh = _index(events["fresh"]["transactions"])
    initial = chosen["initial"][0]
    check(initial["name"] == IMPORTED, "wrong initial payee")
    (annotated,) = [row for row in fresh.values() if row.get("notes") == NOTE]
    check(annotated["payee"] == chosen["selected"]["id"], "unobserved selection")
    check(_index(events["restored"]["transactions"]) == fresh, "restore drift")
    result = _index(events["apply"]["transactions"])
    directory = _index(events["apply"]["payees"])
    for action in ("reopen", "replay"):
        for client in "ABC":
            event = events[f"{client} {action}"]
            check(
                result == _index(event["transactions"]) == _receiver(event["receiver"])
                and directory == _index(event["payees"]),
                "client drift",
            )
    (parent,) = [row for row in result.values() if row["is_parent"]]
    parts = [row for row in result.values() if row["is_child"]]
    check(
        len(result) == 4
        and parent["notes"] == NOTE
        and parent["amount"] == -3000
        and sorted(row["amount"] for row in parts) == [-2000, -1000]
        and all(row["parent_id"] == parent["id"] for row in parts),
        "purchase drift",
    )
    legacy = trace["arm"] == "legacy"
    intended = initial if legacy else chosen["selected"]
    lines = initial if trace["run"] == BEFORE else intended
    check(
        directory[parent["payee"]] == intended
        and all(directory[t["payee"]] == lines for t in parts),
        "unexpected payee identities",
    )
    screen = events["account screen"]
    text = screen["rows"].splitlines()
    check(
        screen["balance"] == "70.00"
        and text.count(lines["name"]) == 3
        and all(
            text[text.index(label) - 1] == lines["name"] for label in (NOTE, "Food", "General")
        ),
        "unexpected screen",
    )
    return {
        "parent": intended["name"],
        "lines": lines["name"],
        "screen": text[text.index(NOTE) - 1],
    }


def replay():
    results = {}
    jobs = set()
    for run, commit in COMMITS.items():
        folder = ARCHIVE / run
        anchors = json.loads((folder / "anchors.json").read_bytes())
        native = "native" if run == BEFORE else "manual"
        expected = {
            f"{arm}-{order}-base"
            for arm in ("legacy", native, "ordinary", "dataforge")
            for order in ("first", "last")
        } | {"dataforge-last-opfs"}
        check(anchors.keys() == expected, "incomplete matrix")
        results[run] = {}
        for name, record in anchors.items():
            trace = json.loads((folder / (name + ".json")).read_bytes())
            arm, order, mode = name.split("-")
            check(record["job"] not in jobs, "reused job")
            jobs.add(record["job"])
            check(
                trace["run"] == run
                and trace["candidate"] == commit
                and trace["attempt"] == "1"
                and trace["revision"] == (BASE if mode == "base" else DECEMBER)
                and trace["storage"] == ("default" if mode == "base" else "opfs")
                and (trace["arm"], trace["order"]) == (arm, order),
                "unexpected provenance",
            )
            failed = run == BEFORE and arm != "legacy"
            check(record["conclusion"] == ("failure" if failed else "success"), "job status")
            observation = observe(trace, record["head"])
            if run == AFTER:
                grade = verify(trace, record["head"])
                check(grade["payee_preserved"] == (arm != "legacy"), "payee outcome")
            results[run][name] = {"job": record["job"], **observation}
    return results


def javascript(results):
    return "const payeeResults = " + json.dumps(results, indent=2) + ";\n"


def december_default():
    """Replay the missing storage cell from the later, paced run."""
    run = "48999388728"
    folder = ARCHIVE / run
    record = json.loads((folder / "results.json").read_bytes())["dataforge-last-default"]
    trace = json.loads((folder / "dataforge-last-default.json").read_bytes())
    check(
        trace["run"] == run
        and trace["attempt"] == "1"
        and trace["candidate"] == "64b2951206ec47da4c6bd9591d969646c033a595"
        and trace["revision"] == DECEMBER
        and trace["storage"] == "default"
        and trace["order"] == "last"
        and trace["arm"] == "dataforge",
        "wrong storage trial",
    )
    grade = verify(trace, record["head"])
    check(grade == record["grade"] and grade["payee_preserved"], "December default drift")
    return grade


if __name__ == "__main__":
    print("December default", december_default())
    results = replay()
    check(OUTPUT.read_text(encoding="utf-8") == javascript(results), "stale browser results")
    for run, cases in results.items():
        for name, record in cases.items():
            print(run, name, record["parent"], "→", record["screen"])
