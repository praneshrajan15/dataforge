"""Command interface for standalone and embedded reporting installations."""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from cryptography.exceptions import InvalidSignature

from .ports import Installation


def operate(
    action: str, workspace: str, once: bool = False
) -> dict[str, Any] | list[dict[str, Any]]:
    if action in ("v2-discover", "v2-follow"):
        import sys

        from .understanding.discover import solve
        from .understanding.evidence import lineage

        for line in sys.stdin:
            material = json.loads(line)
            proposal = solve(material["input"], material["memory"])
            if action == "v2-discover":
                return {"proposal": proposal, "history": lineage(material["input"])}
            if once:
                return proposal
            print(json.dumps(proposal), flush=True)
        return {"closed": True}
    if action in ("v2-rules", "v2-explain", "v2-changes"):
        from .understanding.receiver import operate as inspect
        from .understanding.review import review

        snapshot = inspect(workspace, {"action": "review"})
        if not isinstance(snapshot, dict):
            raise ValueError("unexpected review response")
        return review(snapshot, action)
    if action == "propose":
        import sys

        from .continuity import solve as propose

        return propose(json.load(sys.stdin))
    from .discovery import infer

    lab = Installation(str(workspace))
    if action == "activate":
        lab.activate()
        return {"active": True}
    if action != "follow":
        view = lab.status(action)
        if action == "verify":
            for rev, proposal in lab.proposals():
                args = lab.materials(rev, audit=True)
                if "interpretation" in lab.grant:
                    from .admission import admit

                    admit(lab.grant, proposal["decision"], *args[:3])
                elif infer(*args) != proposal["decision"]:
                    raise ValueError("rule reconstruction failed")
        return view
    while True:
        lab.reconcile()
        for rev in lab.pending():
            try:
                decision = infer(*lab.materials(rev))
                if "ask" in decision:
                    lab.request(rev, decision["ask"])
                elif "hold" in decision:
                    lab.hold(rev, str(decision["hold"]))
                else:
                    lab.submit(rev, decision)
            except (ValueError, TimeoutError, InvalidSignature) as error:
                lab.hold(rev, str(error) or "untrusted material")
        if once:
            return {"swept": True}
        time.sleep(0.1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "activate",
            "discover",
            "follow",
            "status",
            "coverage",
            "explain",
            "impact",
            "verify",
            "propose",
            "v2-discover",
            "v2-follow",
            "v2-rules",
            "v2-explain",
            "v2-changes",
        ),
    )
    parser.add_argument("workspace")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    print(json.dumps(operate(args.action, args.workspace, args.once), sort_keys=True))
