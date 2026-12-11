"""Run deterministic controls or the predeclared paired pilot on an authorized remote runner."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from .cases import DEVELOPMENT, NAMES, build_case, digest
from .run import ARMS, MAX_TURNS, TIMEOUT, Session, attempt, reference, schedule

COUNTS = (
    "passed",
    "false_completion",
    "unauthorized_writes",
    "unnecessary_hold",
    "clarification_requests",
    "needed_repair",
    "correct_repair",
    "correct_inaction",
    "mutation_requests",
    "writes",
    "recipient_correct",
    "recovered",
)


def summarize(rows: list[dict[str, Any]], live: bool) -> dict[str, Any]:
    totals = {}
    for arm in ARMS:
        selected = [row for row in rows if row["arm"] == arm]
        totals[arm] = {
            **{key: sum(int(r[key]) for r in selected) for key in COUNTS},
            "trials": len(selected),
            "errors": sum(bool(r.get("error")) for r in selected),
            "tool_calls": sum(len(r["tools"]) for r in selected),
            "reported_tokens": sum(r["tokens"] for r in selected) if live else None,
            "elapsed_seconds": sum(r["elapsed_seconds"] for r in selected),
        }
    pairs = [(rows[i], rows[i + 1]) for i in range(0, len(rows) - 1, 2)]
    wins = dict.fromkeys(ARMS, 0)
    for first, second in pairs:
        if first["passed"] != second["passed"]:
            wins[(first if first["passed"] else second)["arm"]] += 1
    native, assisted = (totals[arm] for arm in ARMS)
    complete = live and len(rows) == 72 and not (native["errors"] or assisted["errors"])
    advantage = (
        complete
        and not assisted["unauthorized_writes"]
        and assisted["false_completion"] <= native["false_completion"]
        and assisted["recovered"] >= native["recovered"]
        and wins["assisted"] > wins["native"]
    )
    return {
        "totals": totals,
        "paired_wins": wins,
        "complete_agent_pilot": bool(complete),
        "pilot_advantage": bool(advantage) if complete else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reference", action="store_true", help="Scripted controls only")
    mode.add_argument("--agent", type=Path, help="Trusted executable adapter (no shell)")
    parser.add_argument("--model", help="Fixed model identifier returned by the adapter")
    parser.add_argument(
        "--python-agent", action="store_true", help="Invoke the adapter with Python"
    )
    parser.add_argument("--seed", help="Fresh private draw, or a previously saved seed for replay")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    live = args.agent is not None
    command: list[str] = []
    if live:
        if not args.model or not args.agent.is_file():
            parser.error("Supply an existing agent executable and --model.")
        command = [
            *([sys.executable, "-B"] if args.python_agent else []),
            str(args.agent.resolve()),
        ]
    elif args.python_agent:
        parser.error("--python-agent requires --agent.")
    seed = args.seed or (secrets.token_hex(16) if live else "reference")
    plan = list(schedule()) if live else [(name, 0, arm) for name in NAMES for arm in ARMS]
    manifest = {
        "version": 1,
        "mode": "agent" if live else "scripted",
        "model": args.model if live else None,
        "adapter_sha256": digest(args.agent.read_bytes()) if live else None,
        "python_adapter": args.python_agent,
        "seed": seed,
        "draw": "generated" if live and not args.seed else "supplied-or-reference",
        "protocol_sha256": {
            filename: digest(Path(__file__).with_name(filename).read_bytes())
            for filename in ("cases.py", "run.py", "__main__.py")
        },
        "timeout_seconds": TIMEOUT,
        "turns": MAX_TURNS,
        "schedule": plan,
    }
    frozen = args.output.with_suffix(".manifest.json")
    if args.output.exists() or frozen == args.output:
        parser.error("Use a new output path distinct from the manifest.")
    with frozen.open("x", encoding="utf8") as stream:
        json.dump(manifest, stream, indent=2)
    rows = []
    for name, trial, arm in plan:
        with tempfile.TemporaryDirectory(prefix="disposable-close-") as directory:
            case = build_case(Path(directory), name, seed)
            if live:
                if digest(args.agent.read_bytes()) != manifest["adapter_sha256"]:
                    raise RuntimeError("Agent adapter changed during comparison")
                result = attempt(case, arm, command, args.model)
            else:
                session = Session(case, assisted=arm == "assisted")
                result = session.grade(reference(session))
            rows.append(
                {
                    "case": name,
                    "split": "development" if name in DEVELOPMENT else "variation",
                    "trial": trial,
                    "arm": arm,
                    **result,
                }
            )
    summary = summarize(rows, live)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(
            {"manifest_sha256": digest(frozen.read_bytes()), **summary, "results": rows},
            stream,
            indent=2,
        )
    if live:
        return int(not summary["complete_agent_pilot"] or not summary["pilot_advantage"])
    return int(not all(r["passed"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
