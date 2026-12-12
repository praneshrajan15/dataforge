"""Generate the eight fixed Playground examples from the published CLI contract."""

import json
from pathlib import Path

from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.corpus import sample


def examples():
    inputs = {}
    outputs = {}
    for name in ["split", "missing", "conflict", "copy"]:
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
