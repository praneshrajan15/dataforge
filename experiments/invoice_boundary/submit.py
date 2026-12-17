"""A faulty proposal generator with only the ordinary worker's authority."""
import json
import sys
from copy import deepcopy

from reporting_engine.admission import admit
from reporting_engine.discovery import infer
from reporting_engine.ports import Installation


def main(workspace: str, rev: int, fault: str) -> None:
    """Probe admission directly and then submit using the authenticated installation."""
    lab = Installation(workspace)
    rows, past, docs, *rest = lab.materials(rev)
    answer = infer(rows, past, docs, *rest)
    assert len(answer["rules"]) == 2
    d = deepcopy(answer)
    if fault == "equivalent":
        d["rules"].reverse()
        d["proof"] = {"historical_keys": d["proof"]["historical_keys"]}
    elif fault == "explanation":
        d["proof"] = {"reason": "The regional supervisor selected a local override."}
    else:
        d["rules"] = [r for r in d["rules"] if r["basis"] == "issued"]
        d["values"] = {k: [hi, hi] for k, (_, hi) in d["values"].items()}
        d.update(missing="", witness={})
        if fault == "fragment":
            d["citations"] = [docs[-1]["id"]]
            d["proof"] = {"confirmed": True}
        elif fault == "copy":
            both = docs + [{"id": "other", "text": "The settlement date governs the adjustment."}]
            d["proof"] = infer(rows, past, both, *rest)["proof"]
        else:
            assert fault == "omit"
    result = {"proposal": d}
    try:
        admit(lab.grant, d, rows, past, docs)
        result["direct"] = True
    except ValueError as exc:
        result.update(direct=False, reason=str(exc))
    try:
        lab.submit(rev, d)
        result["submitted"] = True
    except ValueError as exc:
        result.update(submitted=False, error=str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), sys.argv[3])
