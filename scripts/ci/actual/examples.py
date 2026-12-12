"""Generate fixed Playground examples from the checkout's CLI contract."""

import json
from pathlib import Path

from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.corpus import sample

PAYEE_CASES = ("payee", "payee_conflict", "payee_rename", "payee_unconfirmed", "payee_line")


def examples():
    inputs = {}
    outputs = {}
    for name in ("split", "missing", "conflict", "copy", *PAYEE_CASES):
        inputs[name] = {}
        outputs[name] = {}
        for order in ["first", "last"]:
            s = sample("split-note", name != "missing")
            split, plain = s["rows"]
            for part, category in zip(split["splits"], ["Food", "General"], strict=True):
                part["category"] = category
            if name == "conflict":
                split["notes"] = "For Sam"
            if name == "copy":
                s["origins"].pop()
            if order == "last":
                split["id"], plain["id"] = "b", "a"
                s["rows"].reverse()
            if name in PAYEE_CASES:
                s["version"] = "actual_pair_v2"
                for origin in s["origins"]:
                    origin["initial_payee"] = {
                        "id": "import-" + origin["row"],
                        "name": "Corner Store",
                    }
                split["local_payee"] = {"id": "import-" + split["id"], "name": "Corner Store"}
                split["inherited_payees"] = {
                    c["id"]: split["local_payee"].copy() for c in split["splits"]
                }
                plain["local_payee"] = {"id": "orchard", "name": "Orchard Market"}
                # Supply synthetic editor events separately from the synchronized rows.
                if name in ("payee", "payee_conflict", "payee_line"):
                    plain["payee_choice"] = {"id": "orchard", "name": "Orchard Market"}
                if name == "payee_line":
                    del split["inherited_payees"][split["splits"][1]["id"]]
                if name == "payee_conflict":
                    split["local_payee"] = {"id": "grocer", "name": "Green Grocer"}
                    split["payee_choice"] = {"id": "grocer", "name": "Green Grocer"}
                if name == "payee_rename":
                    plain["local_payee"]["id"] = "import-" + plain["id"]
            inputs[name][order] = s
            outputs[name][order] = {"input": s, "result": decide(parse(json.dumps(s).encode()))}
    return inputs, outputs


if __name__ == "__main__":
    inputs, outputs = examples()
    Path("playground/api/samples/duplicate_import.json").write_text(
        json.dumps(inputs, indent=2) + "\n", encoding="utf-8"
    )
    Path("playground/web/public/recovery/examples.js").write_text(
        "const examples = " + json.dumps(outputs) + ";\n", encoding="utf-8"
    )
