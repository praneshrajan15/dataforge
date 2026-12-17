"""Command interface for standalone and embedded reporting installations."""
import argparse
import json
import time

from cryptography.exceptions import InvalidSignature

from .discovery import infer
from .ports import Installation


def operate(action, workspace, once=False):
    if action == "propose":
        import sys
        from .continuity import solve
        return solve(json.load(sys.stdin))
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
        time.sleep(.1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("activate","discover","follow","status","coverage",
                                           "explain","impact","verify","propose"))
    parser.add_argument("workspace")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    print(json.dumps(operate(args.action,args.workspace,args.once), sort_keys=True))
